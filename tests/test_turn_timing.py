"""The chat's timing line (`utils/turn_timing`): every step of a request in one log line, its
parts not counted twice, the time nothing timed shown as ``other``, and nothing at all done for
a request that has no timer."""
from __future__ import annotations

import contextvars
import logging
import re
import threading
import time

from app.utils import turn_timing


def _figures(line: str) -> dict:
    return dict(re.findall(r"(\S+?)=(\S+)", line))


def test_steps_add_up_count_and_keep_their_order():
    with turn_timing.timing("stream") as timer:
        turn_timing.label("t1")
        with turn_timing.step("load"):
            time.sleep(0.01)
        for _ in range(2):
            with turn_timing.step("model"):
                time.sleep(0.01)
        turn_timing.mark("done")
        turn_timing.mark("done")  # the first one stays
    line = timer.line()
    assert line.startswith("[timing] route=stream turn=t1 total=")
    figures = _figures(line)
    assert figures["model"].endswith("x2") and int(figures["model"][:-2]) >= 20
    assert int(figures["load"]) >= 10
    assert line.index("load=") < line.index("model=")


def test_a_part_and_the_writes_after_done_are_not_in_other():
    timer = turn_timing.Timer("stream", t0=time.perf_counter() - 1.0)  # arrived a second ago
    timer.add("prompt", 400)
    timer.add("prompt.memory", 300)  # inside the prompt's 400, not added again
    timer.add("model", 500)
    timer.mark("done")
    timer.add("persist", 5000)  # after done: the next message's cost, not this one's
    figures = _figures(timer.line())
    assert 90 <= int(figures["other"]) <= 200  # ~1000 - 400 - 500
    assert int(figures["total"]) >= 1000


def test_no_timer_times_nothing_and_raises_nothing():
    assert turn_timing.current() is None
    with turn_timing.step("model"):
        pass
    turn_timing.mark("done")
    turn_timing.add("auth", 3)
    turn_timing.label("t")
    assert turn_timing.current() is None


def test_threads_with_a_copied_context_add_to_the_same_timer():
    with turn_timing.timing("stream") as timer:
        def work():
            for _ in range(200):
                with turn_timing.step("tool.weather"):
                    pass
        threads = [threading.Thread(target=contextvars.copy_context().run, args=(work,))
                   for _ in range(4)]
        for t in threads:
            t.start()
    # The worker outlives the block that started it: its context still holds the timer.
    for t in threads:
        t.join()
    assert _figures(timer.line())["tool.weather"].endswith("x800")
    assert turn_timing.current() is None


def test_the_line_is_logged_once(caplog):
    timer = turn_timing.Timer("agent")
    with caplog.at_level(logging.INFO, logger="app.utils.turn_timing"):
        timer.emit()
        timer.emit()
    logged = [r.getMessage() for r in caplog.records if "[timing]" in r.getMessage()]
    assert len(logged) == 1 and logged[0].startswith("[timing] route=agent total=")
