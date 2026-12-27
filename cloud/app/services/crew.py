"""The accounts' due work side by side: each tick hands every account to a few workers, so one
whose push, robot or task is slow keeps no other's waiting.

One account has at most one round of one crew at a time, and a tick goes on after `wait_s` while the
slow ones finish: the next tick passes over those still at it. The claims on the rows
(`schedule_runner._claim`) are what keep a row from firing twice, here as between two servers."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Callable, Dict, Iterable, Optional

logger = logging.getLogger(__name__)


class Crew:
    def __init__(self, name: str, workers: int, wait_s: float) -> None:
        self.name, self._workers, self._wait_s = name, workers, wait_s
        self._lock = threading.Lock()
        self._pool: Optional[ThreadPoolExecutor] = None
        self._open: Dict[str, Future] = {}
        self._waiting: Dict[str, float] = {}     # handed over and not begun, since when

    def round(self, accounts: Iterable[str], work: Callable[[str], int]) -> int:
        """``work`` for each account not still at its last one; the sum of what was done in time."""
        def begun(uid: str) -> int:
            with self._lock:
                self._waiting.pop(uid, None)
            try:
                return work(uid)
            except Exception as exc:  # noqa: BLE001 — one account never stops the others
                logger.warning("[schedules] %s: %s failed: %s", self.name, uid, exc)
                return 0

        def over(uid: str, future: Future) -> None:
            with self._lock:
                if self._open.get(uid) is future:
                    self._open.pop(uid)
                    self._waiting.pop(uid, None)
        given = {}
        with self._lock:
            for uid in accounts:
                if uid in self._open:
                    continue
                if self._pool is None:
                    self._pool = ThreadPoolExecutor(self._workers, thread_name_prefix=f"Sandy-{self.name}")
                self._waiting[uid] = time.monotonic()
                given[uid] = self._open[uid] = self._pool.submit(begun, uid)
        for uid, future in given.items():
            future.add_done_callback(lambda f, uid=uid: over(uid, f))
        done, late = wait(given.values(), timeout=self._wait_s)
        if late:
            logger.info("[schedules] %s: %d account(s) still at it", self.name, len(late))
        return sum(f.result() for f in done if not f.cancelled())

    def longest_wait_s(self) -> float:
        """How long the oldest account handed over has waited for a worker; 0 when none waits."""
        with self._lock:
            return time.monotonic() - min(self._waiting.values()) if self._waiting else 0.0

    def stop(self) -> None:
        """Nothing new begins; what runs ends by itself, and a later start has new workers."""
        with self._lock:
            pool, self._pool = self._pool, None
            self._waiting.clear()
            self._open.clear()
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
