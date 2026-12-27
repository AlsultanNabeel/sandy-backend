"""A robot changing hands: pairing, release, a new key and a kept erase of one board run one
after the other (`turn`), so each finds what the one before it left, and what was open for
the one who had it closes (`changed`). In this process only, which holds every robot's link.
"""
from __future__ import annotations

import functools
import threading
from typing import Any, Callable, TypeVar

_F = TypeVar("_F", bound=Callable[..., Any])

# Shared by hash, so there is no list that grows. Held while a board answers (seconds), so
# apart from `one_at_a_time`'s, which may be taken inside one of these, never around it.
_LOCKS = tuple(threading.RLock() for _ in range(64))


def turn(node_id: str) -> threading.RLock:
    """The lock of what is changing about this board."""
    return _LOCKS[hash((node_id or "").strip()) % len(_LOCKS)]


def in_turn(named: Callable[[str], str] = str) -> Callable[[_F], _F]:
    """A function whose first argument says the board (``named`` makes its id from it), run
    one call at a time for that board."""
    def wrap(fn: _F) -> _F:
        @functools.wraps(fn)
        def run(which: str, *args: Any, **kwargs: Any) -> Any:
            with turn(named(which)):
                return fn(which, *args, **kwargs)
        return run  # type: ignore[return-value]
    return wrap


def changed(node_id: str) -> None:
    """It has a new owner, or none: its link opens again as whose it is now, and a call, a
    radio socket and her waiting words of before end."""
    from app.api.voice_ws import calls, radio_relay
    from app.features import robot_voice
    from app.integrations.robot_link import get_robot_link

    get_robot_link().renew(node_id)
    calls.end_on(node_id)
    radio_relay.end_on(node_id)
    robot_voice.forget(node_id)
