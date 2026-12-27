"""How long each step of one chat request took, written as one log line per request.

Why it exists: on 15 Dec 2026 a «مرحبا» took about ten seconds from send to `done` while the
model call itself was about three, and roughly four seconds of server work were timed by
nothing. A trace (`features/trace_store`) keeps the model calls and the tools, but not the
reads around them (the wait for the last turn's writes, the held question and the history, the
prompt's blocks, the stop checks, the checks after the reply, the writes after `done`), and it
lives in Mongo, not in `heroku logs`. This module times each of them and logs them together, so
one `heroku logs | grep "\\[timing\\]"` shows where a slow reply spent its time.

The line (every figure in milliseconds since the request arrived or for the step):

    [timing] route=stream turn=<trace id> total=8123 first_step=3900 first_text=4100 done=7900 |
    auth=12 claim=8 meter=5 wait_saves=0 load=40 ... model=3300x2 tools=800 tool.weather=790 ...
    persist=120 trace=30 ledger=15 other=410

* ``total``: arrival to the line, the writes after `done` included.
* ``first_step``, ``first_text``, ``done``: when the app got its first step line, its first
  piece of the reply, and `done` (on /api/agent, the whole reply), since arrival.
* each step: its time summed over the request, ``xN`` when it ran N times. A name with a dot
  (``prompt.memory``, ``tool.weather``) is a part of the step before the dot and is not added
  again.
* ``other``: ``done`` less every top-level step that ended before it, the time nothing here
  timed. Steps after `done` (the writes the next turn reads, the trace, the ledger) are not in
  it: they cost the next message, not this one.

A request with no timer (voice, a background job, a test calling the brain directly) times
nothing: `step` and `mark` do nothing there. The timer is shared by the threads the turn runs
on (`thread_pool.at_once` and the side-by-side tools copy the context, so they hold the same
timer), hence the lock.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)

# The moments the app feels, in the order they come.
MARKS = ("first_step", "first_text", "done")

_current: ContextVar[Optional["Timer"]] = ContextVar("turn_timer", default=None)


class Timer:
    """One request's steps and marks."""

    def __init__(self, route: str, t0: Optional[float] = None) -> None:
        self.route = route
        self.t0 = time.perf_counter() if t0 is None else t0
        self.turn = ""
        self._lock = threading.Lock()
        # name -> [ms, count], in the order each step first ran.
        self._steps: Dict[str, List[float]] = {}
        self._marks: Dict[str, float] = {}
        # The top-level steps that ended before `done`: ``other`` is what is left of it.
        self._before_done = 0.0
        self._emitted = False

    def add(self, name: str, ms: float) -> None:
        with self._lock:
            kept = self._steps.setdefault(name, [0.0, 0])
            kept[0] += ms
            kept[1] += 1
            if "." not in name and "done" not in self._marks:
                self._before_done += ms

    def mark(self, name: str) -> None:
        """The first time ``name`` happened; a later one keeps the first."""
        at = (time.perf_counter() - self.t0) * 1000
        with self._lock:
            self._marks.setdefault(name, at)

    def line(self) -> str:
        total = (time.perf_counter() - self.t0) * 1000
        with self._lock:
            steps = {k: list(v) for k, v in self._steps.items()}
            marks = dict(self._marks)
            before_done = self._before_done
        head = [f"route={self.route}"] + ([f"turn={self.turn}"] if self.turn else [])
        head.append(f"total={total:.0f}")
        head += [f"{m}={marks[m]:.0f}" for m in MARKS if m in marks]
        body = [f"{name}={ms:.0f}" + (f"x{count}" if count > 1 else "")
                for name, (ms, count) in steps.items()]
        body.append(f"other={max(0.0, marks.get('done', total) - before_done):.0f}")
        return "[timing] " + " ".join(head) + " | " + " ".join(body)

    def emit(self) -> None:
        """Log the line, once: a second call (a retry path, a test) logs nothing."""
        with self._lock:
            if self._emitted:
                return
            self._emitted = True
        logger.info("%s", self.line())


def current() -> Optional[Timer]:
    return _current.get()


@contextmanager
def timing(route: str, t0: Optional[float] = None) -> Iterator[Timer]:
    """A timer for this request while the block runs. A thread started inside it with a copy of
    the context (the chat's worker) keeps the timer after the block ends, which is the point:
    the route returns its stream long before the turn is over."""
    timer = Timer(route, t0)
    token = _current.set(timer)
    try:
        yield timer
    finally:
        _current.reset(token)


@contextmanager
def step(name: str) -> Iterator[None]:
    """Time the block as ``name`` on the request's timer, if it has one."""
    timer = _current.get()
    if timer is None:
        yield
        return
    t0 = time.perf_counter()
    try:
        yield
    finally:
        timer.add(name, (time.perf_counter() - t0) * 1000)


def add(name: str, ms: float) -> None:
    """A step timed elsewhere (from the request's arrival to the route, say)."""
    timer = _current.get()
    if timer is not None:
        timer.add(name, ms)


def mark(name: str) -> None:
    timer = _current.get()
    if timer is not None:
        timer.mark(name)


def label(turn: str) -> None:
    """The turn's id on the line, so it can be found in the owner's trace page."""
    timer = _current.get()
    if timer is not None and not timer.turn:
        timer.turn = turn


def emit() -> None:
    """Write the line, if there is one: it never breaks the turn it describes."""
    timer = _current.get()
    if timer is None:
        return
    try:
        timer.emit()
    except (ValueError, TypeError, KeyError):
        logger.warning("[timing] the line could not be written", exc_info=True)
