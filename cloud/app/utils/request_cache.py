"""What one request has read, kept for the rest of it, so the same row is read once.

`require_auth` opens a scope around every signed-in request (`scope`); a store reads
through `read` and forgets what was kept whenever it writes (`forget`). Outside a scope
(the voice path, the schedulers) every read goes to the database as before. The scope
lives in a context variable: the turn's threads, which run in a copy of the request's
context, share it, and a background job (`thread_pool.submit_background`) drops it,
since it may run long after the request and must read afresh.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import threading
from typing import Any, Callable, Dict, Hashable, Iterator, Optional


class _Kept:
    __slots__ = ("rows", "lock")

    def __init__(self) -> None:
        self.rows: Dict[Hashable, Any] = {}
        self.lock = threading.Lock()


_KEPT: contextvars.ContextVar[Optional[_Kept]] = contextvars.ContextVar("request_kept", default=None)


@contextlib.contextmanager
def scope() -> Iterator[None]:
    token = _KEPT.set(_Kept())
    try:
        yield
    finally:
        _KEPT.reset(token)


def detach() -> None:
    """For work that outlives the request: from here on, this context reads afresh."""
    _KEPT.set(None)


def read(key: Hashable, load: Callable[[], Any]) -> Any:
    """``load()``, once per scope for ``key``; a copy each time, so no caller changes another's.
    Threads of one turn asking at once wait for the one read."""
    kept = _KEPT.get()
    if kept is None:
        return load()
    with kept.lock:
        if key not in kept.rows:
            kept.rows[key] = load()
        return copy.deepcopy(kept.rows[key])


def forget() -> None:
    """A row was written: every read after it in this scope goes to the database."""
    kept = _KEPT.get()
    if kept is not None:
        with kept.lock:
            kept.rows.clear()
