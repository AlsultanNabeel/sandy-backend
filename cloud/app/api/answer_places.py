"""Places for the answers that keep a server thread for long: a chat reply (streamed or whole), a
resend waiting for its first send's reply, a picture, a summary.

The server has `SERVER_MAX` of them at once and one account `ACCOUNT_MAX`, so the rest of the
app always finds a free thread (`Procfile`: 48, of which sockets hold 26 at most). One account's app
and web both answering, each with a dropped line and its resend, fit. Past a limit he is told in a
sentence, before the answer is paid for or counted.
"""
from __future__ import annotations

import contextvars
import logging
import threading
from collections import Counter
from functools import wraps
from typing import Any, Callable, Dict, Hashable, Optional, Tuple

from flask import current_app, jsonify

from app.brain import lang
from app.utils.stopping import in_a_turn

logger = logging.getLogger(__name__)

SERVER_MAX = 14
ACCOUNT_MAX = 6
# Of an account's, how many of one kind. Past the route budget a plain turn goes on in its
# thread; another question meanwhile is a new paid turn (an older app's retry too, which has no
# client_msg_id).
KIND_MAX = {"plain": 2, "stream": 4, "made": 3}


class Place:
    """One place, given back once every part that holds it is over (a stream's turn and its line)."""

    def __init__(self, given_back: Callable[[], None], parts: Tuple[str, ...]) -> None:
        self._given_back = given_back
        self._open = set(parts)
        self._lock = threading.Lock()

    def over(self, part: str) -> None:
        with self._lock:
            if part not in self._open:
                return
            self._open.discard(part)
            last = not self._open
        if last:
            self._given_back()

    def unless(self, refusal: Callable[[], Any]) -> Any:
        """What ``refusal`` says; the place goes back at once when it says something, or fails."""
        said: Any = True
        try:
            said = refusal()
            return said
        finally:
            if said:
                for part in tuple(self._open):
                    self.over(part)


class Places:
    """The places taken in this process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._taken: Counter = Counter()      # (account, kind)
        self._newest: Dict[Hashable, object] = {}

    def take(self, user_id: str, kind: str, parts: Tuple[str, ...] = ("turn",)) -> Tuple[Optional[Place], str]:
        """(a place, "") or (None, the phrase that says why not)."""
        key = (user_id, kind)
        with self._lock:
            if self._taken[key] >= KIND_MAX.get(kind, ACCOUNT_MAX) or \
                    sum(n for (who, _), n in self._taken.items() if who == user_id) >= ACCOUNT_MAX:
                return None, "answering_several"
            if self._taken.total() >= SERVER_MAX:
                return None, "server_full"
            self._taken[key] += 1

        def back() -> None:
            with self._lock:
                self._taken[key] -= 1
                if self._taken[key] <= 0:
                    del self._taken[key]
        return Place(back, parts), ""

    def newest(self, key: Hashable) -> Callable[[], bool]:
        """Whether this wait is still the last one begun for ``key``: a line sent again over a
        dropped one takes over from it, and the older ends at once."""
        me = object()
        with self._lock:
            self._newest[key] = me
        return lambda: self._newest.get(key) is me

    def waited(self, key: Hashable, mine: Callable[[], bool]) -> None:
        with self._lock:
            if mine():
                self._newest.pop(key, None)


def refused(phrase: str) -> Tuple[Any, int, Dict[str, str]]:
    """No place now, in a sentence of hers; the app keeps the line and its «send again»."""
    return jsonify({"error": "busy", "message": lang.say(phrase)}), 429, {"Retry-After": "10"}


def begun(place: Place, work: Callable[[], None]) -> Any:
    """``work`` in a turn's own thread, with the caller's context; what he is told when the machine
    has no thread left, the place given back."""
    try:
        return place.unless(lambda: in_a_turn(contextvars.copy_context().run, work))
    except RuntimeError:
        logger.exception("[answers] no thread for a turn")
        return refused("server_full")


def in_app(app) -> Places:
    return app.extensions.setdefault("answer_places", Places())


def made(view: Callable[..., Any]) -> Callable[..., Any]:
    """A signed-in route whose one answer is made for long (a picture, a summary): in a place."""
    @wraps(view)
    def placed(claims, *args, **kwargs):
        place, why = in_app(current_app).take(str(claims.get("user_id") or ""), "made")
        if place is None:
            return refused(why)
        try:
            return view(claims, *args, **kwargs)
        finally:
            place.over("turn")
    return placed
