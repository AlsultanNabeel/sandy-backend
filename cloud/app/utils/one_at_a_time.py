"""Two calls about the same thing, run one after the other: a double press, or the app sending the
same request again, finds what the first one saved. In this process only, which serves every request.
"""
from __future__ import annotations

import functools
import threading
from typing import Any, Callable, TypeVar

from app.utils.user_profiles import current_user_id

_F = TypeVar("_F", bound=Callable[..., Any])

# Shared by hash, so there is no list that grows: hold one at a time, never one inside another.
_LOCKS = tuple(threading.RLock() for _ in range(128))


def one_at_a_time(*about: str) -> threading.RLock:
    """The lock of what ``about`` names (the user, the kind of thing, its name or id)."""
    return _LOCKS[hash(about) % len(_LOCKS)]


def in_turn(kind: str) -> Callable[[_F], _F]:
    """A function that looks and then saves, run for one user one call at a time."""
    def wrap(fn: _F) -> _F:
        @functools.wraps(fn)
        def turn(*args: Any, **kwargs: Any) -> Any:
            with one_at_a_time(current_user_id() or "", kind):
                return fn(*args, **kwargs)
        return turn  # type: ignore[return-value]
    return wrap
