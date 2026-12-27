"""A database that answers each call one round trip late, to count the trips a chat turn waits
on one after another.

Production's database is a round trip of about a quarter of a second away from the server (15
Dec 2026: Heroku in Europe, the cluster in Hong Kong), so what a turn costs is how many trips
it waits on in a row, not how many it makes. `slow_db` makes every call the app makes to a
collection take ``LATENCY`` seconds and keeps when each one's wait began and ended; the trips in
a row are the longest chain of waits each begun after the one before it ended. Counted from the
waits themselves, not from the block's wall time: on a loaded machine (four test processes, with
coverage) the block's own work between the trips counted as trips too. Only the outermost call is
slowed: mongomock's `find_one` calls its own `find`.
"""
from __future__ import annotations

import contextvars
import threading
import time
from contextlib import contextmanager
from typing import Iterator, List, Tuple

import mongomock

# Long enough that a thread's start-up and the interpreter's switching are far below it: reads
# begun side by side all begin within it. Short enough that a test stays under a second.
LATENCY = 0.12

# Set while a block is measured, and carried by the pools into its jobs (they copy the caller's
# context): a wait counts only when it is the block's own, not work an earlier test left running.
_measured: contextvars.ContextVar = contextvars.ContextVar("round_trips_measured", default=None)

_CALLS = ("find_one", "find", "insert_one", "insert_many", "update_one", "update_many",
          "replace_one", "find_one_and_delete", "find_one_and_update", "find_one_and_replace",
          "delete_one", "delete_many", "count_documents", "aggregate", "bulk_write", "distinct")


class Trips:
    """The calls the block made: (collection, method)."""

    def __init__(self) -> None:
        self.calls: List[Tuple[str, str]] = []
        self.waits: List[Tuple[float, float]] = []
        self.on = False
        self.own = False      # a block is `measured`: only its own calls are kept
        self._lock = threading.Lock()

    def note(self, coll: str, method: str) -> None:
        with self._lock:
            self.calls.append((coll, method))

    def waited(self, began: float, ended: float) -> None:
        with self._lock:
            self.waits.append((began, ended))

    @contextmanager
    def measured(self) -> Iterator[None]:
        """The calls and waits of what runs in here, and of the jobs it hands the pools, are counted."""
        token, self.own = _measured.set(self), True
        try:
            yield
        finally:
            self.own = False
            _measured.reset(token)

    def in_a_row(self, since: float = float("-inf"), until: float = float("inf")) -> int:
        """The longest chain of waits each begun after the one before it ended, among those
        that began and ended between ``since`` and ``until``."""
        waits = sorted(w for w in self.waits if since <= w[0] and w[1] <= until)
        chain: List[int] = []
        for i, (began, _) in enumerate(waits):
            chain.append(1 + max((chain[j] for j in range(i) if waits[j][1] <= began), default=0))
        return max(chain, default=0)


@contextmanager
def slow_db(monkeypatch) -> Iterator[Trips]:
    """Every collection call is a round trip late while the block runs (`timed`)."""
    trips = Trips()
    depth = threading.local()
    cls = mongomock.collection.Collection
    for method in _CALLS:
        real = getattr(cls, method)

        def slowed(self, *args, _real=real, _method=method, **kwargs):
            outer = not getattr(depth, "n", 0)
            mine = _measured.get() is trips
            if outer and trips.on and (mine or not trips.own):
                trips.note(self.name, _method)
                began = time.perf_counter()
                time.sleep(LATENCY)
                if mine:
                    trips.waited(began, time.perf_counter())
            depth.n = getattr(depth, "n", 0) + 1
            try:
                return _real(self, *args, **kwargs)
            finally:
                depth.n -= 1
        monkeypatch.setattr(cls, method, slowed)
    yield trips


def in_a_row(trips: Trips, run) -> int:
    """How many round trips ``run`` waited on one after another."""
    trips.on = True
    since = time.perf_counter()
    try:
        with trips.measured():
            run()
    finally:
        trips.on = False
    return trips.in_a_row(since)
