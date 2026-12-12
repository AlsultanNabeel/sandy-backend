"""Thread pools; every job carries the caller's context (tenant).

Two pools, never one for both (CONVENTIONS C3b): the shared background pool for
fire-and-forget work, and the fan-out pool for the reads a request waits on.
"""

import contextvars
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, List

from app.utils import request_cache

logger = logging.getLogger(__name__)

_WORKER_PREFIX = "SandyWorker"
sandy_executor = ThreadPoolExecutor(max_workers=10, thread_name_prefix=_WORKER_PREFIX)

# The request path's own: a turn's independent reads at once. Sized past gunicorn's
# sixteen threads a worker, so turns do not wait on each other for long.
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
    label = _label or getattr(fn, "__name__", "task")

    def _runner():
        request_cache.detach()
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.exception("[background] %s failed", label)

    return sandy_executor.submit(contextvars.copy_context().run, _runner)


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
