"""On Python 3.11 `asyncio.wait_for` swallows a stop that comes in the moment its work finished. What
was stopped went on, and the call that waited for it to end kept its thread for good (`utils/timed`)."""
from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

import pytest

from app.api.voice_ws import calls, session
from app.utils import timed

APP = Path(__file__).resolve().parents[1] / "cloud/app"


def test_a_stop_as_the_work_finishes_still_stops():
    async def main():
        work, went_on = asyncio.get_running_loop().create_future(), []

        async def side():
            await timed.wait_for(work, 5)
            went_on.append(True)
        task = asyncio.ensure_future(side())
        await asyncio.sleep(0)
        work.set_result("done")
        task.cancel()
        await asyncio.wait({task}, timeout=1)
        assert task.cancelled() and not went_on
    asyncio.run(main())


def test_it_gives_the_result_and_keeps_the_limit():
    async def main():
        assert await timed.wait_for(asyncio.sleep(0, "done"), 5) == "done"
        with pytest.raises(asyncio.TimeoutError):
            await timed.wait_for(asyncio.sleep(5), 0.01)
    asyncio.run(main())


def test_the_calls_claim_stops_with_the_call(monkeypatch):
    """The call ended in the moment its session's handle was kept: the claim's side missed the stop,
    renewed the ended call's claim for ever, and the call's thread waited for it."""
    monkeypatch.setattr(calls, "HEARTBEAT_S", 0.0)
    monkeypatch.setattr(calls, "still_ours", lambda *a: True)

    async def main():
        loop, kept = asyncio.get_running_loop(), asyncio.Event()
        real, keeping = loop.run_in_executor, []

        def run(pool, fn, *args):
            if fn is not session.resume.keep:
                return real(pool, fn, *args)
            keeping.append(loop.create_future())
            kept.set()
            return keeping[-1]
        monkeypatch.setattr(loop, "run_in_executor", run)
        side = asyncio.ensure_future(session._keep_call_claim(
            "userA", "t", "d", {"resume": "h1", "model": "m"}, "userA"))
        await asyncio.wait_for(kept.wait(), 5)
        await asyncio.sleep(0)
        keeping[0].set_result(None)
        side.cancel()                       # the call's end, once
        await asyncio.wait({side}, timeout=1)
        ended = side.cancelled()
        side.cancel()
        assert ended, "the claim's side went on after the call's end"
    began = time.monotonic()
    asyncio.run(main())
    assert time.monotonic() - began < 5


def test_no_code_of_ours_uses_the_one_that_misses_it():
    using = [str(p.relative_to(APP)) for p in APP.rglob("*.py")
             if re.search(r"asyncio\.wait_for\(", p.read_text(encoding="utf-8"))]
    assert using == []
