"""Two calls about the same thing, run one after the other: a double press, or the app sending the
same request again, finds what the first one saved. In this process only, which serves every request.
"""
from __future__ import annotations

import threading

# Shared by hash, so there is no list that grows: hold one at a time, never one inside another.
_LOCKS = tuple(threading.RLock() for _ in range(128))


def one_at_a_time(*about: str) -> threading.RLock:
    """The lock of what ``about`` names (the user, the kind of thing, its name or id)."""
    return _LOCKS[hash(about) % len(_LOCKS)]
