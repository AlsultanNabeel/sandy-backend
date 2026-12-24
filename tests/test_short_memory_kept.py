"""What was just said stays: a full thread still shows the other channels' turns, a summary that
failed is tried again, and two writers at once lose nothing (`brain/stm.py`)."""
from __future__ import annotations

import threading
import time
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.brain import background, context, stm
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def memory(brain_db, monkeypatch):  # noqa: F811
    """The background runs at once; `model["down"]` breaks the summary."""
    model = {"down": False, "read": []}

    def call(what, messages, **kw):
        if model["down"]:
            raise RuntimeError("down")
        model["read"].append(messages[1]["content"])
        return NS(choices=[NS(message=NS(content="ملخص"))])
    monkeypatch.setattr(background, "call", call)
    monkeypatch.setattr(stm, "submit_background", lambda fn, *a, _label: fn(*a))
    with active_user_profile_context(A):
        yield NS(db=brain_db, model=model)


def _row(memory):
    return memory.db.sandy_stm.find_one({"key": "c:userA"})


def _fill(n, at=0):
    for i in range(at, at + n):
        stm.save("c", "userA", f"سؤال {i}", f"جواب {i}")


def test_a_full_thread_still_shows_what_he_said_on_the_call(memory):
    _fill(stm.MAX_STM_MESSAGES // 2)
    stm.save("userA", "userA", "موعدي مع الدكتور الأحد", "تمام", via="call", source="voice")
    own, shown = stm.history("c", "userA")
    assert len(own) == stm.MAX_STM_MESSAGES
    seen = [m["content"] for m in context.history_messages(shown)]
    assert "موعدي مع الدكتور الأحد" in seen and "سؤال 0" in seen


def test_a_summary_that_failed_is_made_later_with_nothing_lost(memory, monkeypatch):
    memory.model["down"] = True
    _fill(stm.MAX_STM_MESSAGES // 2 + 1)
    assert "سؤال 0" in [m["content"] for m in _row(memory)["waiting"]]
    memory.model["down"] = False
    _fill(1, 50)
    assert memory.model["read"] == []            # not again at once
    monkeypatch.setattr(stm, "SUMMARY_AGAIN", timedelta(0))
    _fill(1, 60)
    assert len(memory.model["read"]) == 1 and "سؤال 0" in memory.model["read"][0]
    assert _row(memory)["waiting"] == []
    assert memory.db.sandy_entries.count_documents({"kind": "summary"}) == 1
    _fill(1, 70)
    assert len(memory.model["read"]) == 1


def test_a_restart_between_the_trim_and_the_summary_loses_nothing(memory, monkeypatch):
    monkeypatch.setattr(stm, "submit_background", lambda *a, **k: None)      # the process died
    _fill(stm.MAX_STM_MESSAGES // 2 + 1)
    assert memory.model["read"] == []
    monkeypatch.setattr(stm, "submit_background", lambda fn, *a, _label: fn(*a))
    monkeypatch.setattr(stm, "SUMMARY_AGAIN", timedelta(0))
    _fill(1, 50)
    assert "سؤال 0" in memory.model["read"][0]


def test_turns_no_try_can_summarise_do_not_hold_back_the_rest_for_good(memory, monkeypatch):
    monkeypatch.setattr(stm, "SUMMARY_AGAIN", timedelta(0))
    memory.model["down"] = True
    _fill(stm.MAX_STM_MESSAGES // 2 + stm.SUMMARY_TRIES)
    memory.model["down"] = False
    _fill(1, 90)
    _fill(stm.MAX_STM_MESSAGES, 100)
    assert memory.model["read"] and "سؤال 0" not in "".join(memory.model["read"])
    assert len(_row(memory)["waiting"]) <= stm.MAX_WAITING


def test_two_writers_at_once_both_stay(memory, monkeypatch):
    stm.save("c", "userA", "أول", "ماشي")
    real = memory.db.sandy_stm

    class Slow:
        def __getattr__(self, name):
            return getattr(real, name)

        def find_one(self, *a, **k):
            out = real.find_one(*a, **k)
            time.sleep(0.05)
            return out
    monkeypatch.setattr(stm, "_stm_collection", lambda: Slow())
    threads = [threading.Thread(target=stm.save, args=("c", "userA", f"رسالة {i}", "")) for i in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert {f"رسالة {i}" for i in range(3)} <= {m["content"] for m in _row(memory)["history"]}
