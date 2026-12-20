"""What one of his scheduled tasks found, read from the chat and the call (`task_list` with a task).

Until 20 Dec 2026 only the app's Tasks screen opened a task's results; she told new ones once,
in the chat, and «شو لقت مهمة مستقل آخر مرة؟» after that got nothing.
"""
from __future__ import annotations

import time

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from test_brain_tools_tasks import MOSTAQL, _run

from app import notify
from app.blocks import tasks
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["userA"]}')
    monkeypatch.setattr(notify, "CHANNELS", [])
    return brain_db


def test_a_named_task_answers_with_what_it_found_newest_first(on):
    _run("task_create", **MOSTAQL)
    with active_user_profile_context(A):
        tid = tasks.running()[0]["id"]
        notify.deliver(tid, "مشروعين جداد", "تصميم شعار، موقع متجر", "ar")
        time.sleep(0.01)   # the store keeps milliseconds: two results, two moments
        notify.deliver(tid, "مشروع جديد", "تطبيق جوال", "ar")
    r = _run("task_list", match_text="مشاريع مستقل")
    assert r["ok"] and [x["title"] for x in r["results"]] == ["مشروع جديد", "مشروعين جداد"]
    assert r["results"][0]["body"] == "تطبيق جوال"


def test_with_no_task_named_it_lists_the_tasks_as_before(on):
    _run("task_create", **MOSTAQL)
    r = _run("task_list")
    assert r["ok"] and "results" not in r and r["tasks"][0]["title"] == "مشاريع مستقل"
