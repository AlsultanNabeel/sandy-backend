"""The worker is stopping: one event every long-lived socket watches.

A deploy or a daily restart sends SIGTERM, and Heroku kills what is still open 30 seconds later.
The radio and control sockets see `STOPPING` within a second, tell the robot ``restart`` and
close, so it opens a new one at once instead of finding out by silence. A call ends the same way
(`voice_ws/session`).

A chat turn goes on in its own thread after its reply is out (its memory, its trace, its ledger
row): `in_a_turn` starts it, and the worker waits for those still going before it exits
(`finish_turns`, called by `gunicorn.conf.py`).
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from typing import Any, Callable, List, Set

logger = logging.getLogger(__name__)

STOPPING = threading.Event()
# From the stop signal, how long the turns may take: under gunicorn's `--graceful-timeout` (25 s,
# `Procfile`), which kills what is left.
TURNS_WAIT_S = 21.0
_stopping_at = 0.0
_turns: Set[threading.Thread] = set()
_at_end: List[Callable[[], None]] = []


def in_a_turn(fn: Callable[..., Any], *args: Any) -> None:
    """``fn`` in a thread the worker's end waits for."""
    def run():
        try:
            fn(*args)
        finally:
            _turns.discard(thread)
    thread = threading.Thread(target=run, daemon=True, name="SandyTurn")
    _turns.add(thread)
    thread.start()


def when_ending(stop: Callable[[], None]) -> None:
    """``stop`` runs as the worker ends, before the turns are waited for: what starts work by
    itself (the schedulers) starts none that would be cut."""
    if stop not in _at_end:
        _at_end.append(stop)


def finish_turns() -> int:
    """What starts work by itself stops first (`when_ending`). Then wait for the turns still going, until `TURNS_WAIT_S` past the stop signal; how many were
    left. Before the interpreter's own exit, after which no pool takes work."""
    until = (_stopping_at or time.monotonic()) + TURNS_WAIT_S
    for stop in _at_end:
        try:
            stop()
        except Exception:  # noqa: BLE001 - the worker ends either way
            logger.exception("[stopping] %s did not stop", getattr(stop, "__module__", stop))
    for thread in list(_turns):
        thread.join(max(0.0, until - time.monotonic()))
    return len(_turns)


def watch_signals() -> None:
    """The worker's stop signals set `STOPPING` first, then do what they did. On the main
    thread only, where signals are handled."""
    if threading.current_thread() is not threading.main_thread():
        return
    STOPPING.clear()

    def ending(before):
        def handler(signum, frame):
            global _stopping_at
            _stopping_at = _stopping_at or time.monotonic()
            STOPPING.set()
            if callable(before):
                before(signum, frame)
            elif before == signal.SIG_DFL:
                signal.signal(signum, signal.SIG_DFL)
                os.kill(os.getpid(), signum)
        return handler
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
        signal.signal(sig, ending(signal.getsignal(sig)))
