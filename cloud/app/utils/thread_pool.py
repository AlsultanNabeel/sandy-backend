"""Thread pools; every job carries the caller's context (tenant).

Never one pool for both (CONVENTIONS C3b): the shared background pool for fire-and-forget work,
a small one for what someone waits for (`submit_soon`), and the fan-out pool for the reads a
request waits on.
"""

import contextvars
import heapq
import itertools
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, Hashable, List

from app.utils import request_cache

logger = logging.getLogger(__name__)

_WORKER_PREFIX = "SandyWorker"
sandy_executor = ThreadPoolExecutor(max_workers=10, thread_name_prefix=_WORKER_PREFIX)
# What someone is waiting for right now (a sign-in code, her voice on the robot): few and quick,
# so a burst on the shared pool (an album of photos to describe) never stands before it.
_soon = ThreadPoolExecutor(max_workers=10, thread_name_prefix="SandySoon")

# The request path's own: a turn's independent reads at once, two or three for each answer that
# may run (`api/answer_places.SERVER_MAX`), so turns do not wait on each other for long.
_fanout = ThreadPoolExecutor(max_workers=32, thread_name_prefix="SandyFanout")
# For one of those jobs that has its own independent reads (the call's day brief): a pool of
# its own, so a job never waits on the pool it runs on. Its jobs never fan out again.
_inner = ThreadPoolExecutor(max_workers=8, thread_name_prefix="SandyFanoutInner")


def submit_background(fn, *args, _label: str | None = None, **kwargs):
    """Run fire-and-forget work on the shared pool (C3), logging any exception.

    The job runs in a copy of the caller's context, so tenant-scoped stores still
    see the tenant (a bare worker would silently read and write nothing). What the
    request kept of its reads is not carried: the job may run long after it.
    """
    return sandy_executor.submit(contextvars.copy_context().run, _logged(fn, args, kwargs, _label))


def submit_soon(fn, *args, _label: str | None = None, **kwargs):
    """`submit_background` for the little that someone is waiting for (`_soon`)."""
    return _soon.submit(contextvars.copy_context().run, _logged(fn, args, kwargs, _label))


def _logged(fn, args, kwargs, label: str | None) -> Callable[[], Any]:
    label = label or getattr(fn, "__name__", "task")

    def _runner():
        request_cache.detach()
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.exception("[background] %s failed", label)
    return _runner


# Work asked for later (a burst of writes to settle first): one waiting thread holds it all, so no
# worker of the pool ever sleeps on a wait (24 Dec 2026: two debounces slept two seconds each on
# one, and ten accounts' changes at once left none for anything else).
_later: list = []
_later_order = itertools.count()
_later_wake = threading.Condition()
_later_thread: threading.Thread | None = None


def submit_later(delay: float, fn, *args, _label: str | None = None, **kwargs) -> None:
    """`submit_background` in ``delay`` seconds, in the caller's context as it is now."""
    global _later_thread
    ctx = contextvars.copy_context()
    due = time.monotonic() + max(0.0, delay)
    with _later_wake:
        heapq.heappush(_later, (due, next(_later_order), ctx, fn, args, kwargs, _label))
        if _later_thread is None:
            # A long-lived singleton: it only waits, and hands each job to the pool when due.
            _later_thread = threading.Thread(target=_hand_over, name="SandyLater", daemon=True)
            _later_thread.start()
        _later_wake.notify()


def _hand_over() -> None:
    while True:
        with _later_wake:
            while not _later or _later[0][0] > time.monotonic():
                _later_wake.wait(None if not _later else _later[0][0] - time.monotonic())
            _, _, ctx, fn, args, kwargs, label = heapq.heappop(_later)
        try:
            ctx.run(submit_background, fn, *args, _label=label, **kwargs)
        except RuntimeError:      # the process is ending and its pool takes nothing more
            return


_latest: Dict[Hashable, bool] = {}     # what runs now, and whether it was asked for again
_latest_lock = threading.Lock()


def submit_latest(key: Hashable, fn: Callable[[], Any], _label: str) -> None:
    """`submit_background` for work that shows how things are now (her face): one at a time for
    ``key``, and asked again while it runs it runs once more after, so what is shown last is
    never the older state."""
    with _latest_lock:
        running = key in _latest
        _latest[key] = running
    if running:
        return

    def _until_settled() -> None:
        while True:
            try:
                fn()
            except Exception:
                logger.exception("[background] %s failed", _label)
            with _latest_lock:
                if not _latest[key]:
                    del _latest[key]
                    return
                _latest[key] = False
    try:
        submit_background(_until_settled, _label=_label)
    except RuntimeError:      # the process is ending and its pool takes nothing more
        _until_settled()


def at_once(*jobs: Callable[[], Any]) -> List[Future]:
    """Run a request's independent jobs side by side, each in a copy of the caller's context
    (tenant, turn, language); their futures, in order. A job that raises keeps its error on
    its future. Never from inside one of these jobs: one waiting on the pool it runs on could
    wait forever (`build_system` calls `state_block`, which fans out, on the turn's thread)."""
    return [_fanout.submit(contextvars.copy_context().run, job) for job in jobs]


def at_once_inner(*jobs: Callable[[], Any]) -> List[Future]:
    """`at_once` for a job that is itself on the fan-out pool (or on a request's thread), each in
    a copy of the caller's context. Never from inside one of these jobs."""
    return [_inner.submit(contextvars.copy_context().run, job) for job in jobs]
