"""Background work (phase nine, `features/jobs`, `brain/job_runner`, `brain/tools_jobs`): the tool
answers at once and the job goes on by itself, reads only, never his data with a page, is told
once (chat, an open call's inbox, else his phone), is swept after a restart, stops on his word,
and is his own. In both languages."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, system_of, text_reply, tools_reply  # noqa: F401

from app import config
from app.brain import background, context_state, lang, tools
from app.brain.ctx import TurnCtx
from app.features import jobs
from app.utils.user_profiles import active_user_profile_context


def _msg(text="", calls=()):
    tool_calls = [SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
                  for i, (n, a) in enumerate(calls)]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=tool_calls))],
                           usage=SimpleNamespace(total_tokens=100))


class Model:
    """The job's model: each step's answer in order, then the result."""

    def __init__(self, *steps, result="السعر 40 بموقع أ"):
        self.steps, self.result, self.asked, self.offered = list(steps), result, [], []

    def __call__(self, what, messages, **kw):
        self.asked.append(what)
        self.offered.append(sorted(t["function"]["name"] for t in kw.get("tools") or []))
        if what == "job_result":
            return _msg(self.result)
        return self.steps.pop(0) if self.steps else _msg("found: 40")


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"jobs": ["userA", "userB"]}')
    jobs.init_jobs(brain_db)
    for uid in ("userA", "userB"):
        brain_db.sandy_users.insert_one({"_id": uid})
    told = {"push": [], "chat": []}
    monkeypatch.setattr(jobs, "push", lambda uid, body: told["push"].append((uid, body)) or True)
    monkeypatch.setattr("app.api.conversations_api.say_in",
                        lambda db, uid, cid, text, live=None, reply_parts=None: told["chat"].append((uid, cid, text)) or True)
    monkeypatch.setattr("app.api.voice_ws.calls.live", lambda account: False)
    monkeypatch.setitem(tools.HANDLERS, "web_search", lambda a, c: {"ok": True, "results": ["40"]})
    return told


def _wait(job_id, profile=A, s=5.0):
    end = time.monotonic() + s
    with active_user_profile_context(profile):
        while time.monotonic() < end:
            row = jobs.get(job_id)
            if row and row["status"] != jobs.RUNNING and row.get("told_at"):
                return row
            time.sleep(0.02)
        return jobs.get(job_id)


def _start(profile=A, request="قارنيلي أسعار آيفون بتلات مواقع", language="ar"):
    with active_user_profile_context(profile), lang.using(language):
        ctx = TurnCtx(user_id=profile["chat_id"], thread_id="t1")
        return tools.execute("work_later", {"request": request, "title": "المقارنة"}, ctx)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_tool_answers_at_once_and_the_job_ends_by_itself(on, monkeypatch, language):
    model = Model(_msg(calls=[("web_search", {"query": "iphone price"})]))
    monkeypatch.setattr(background, "call", model)
    t0 = time.perf_counter()
    out = _start(language=language)
    assert time.perf_counter() - t0 < 1.0
    with lang.using(language):
        assert out["ok"] and out["reply"] == lang.say("job_started")
    row = _wait(out["job"])
    assert row["status"] == jobs.DONE and row["result"] == "السعر 40 بموقع أ"
    assert jobs.public(row)["told"] is True   # the app fetches the conversation after this
    assert model.asked == ["job_step", "job_step", "job_result"]
    assert on["chat"] and on["chat"][0][1] == "t1" and "السعر 40" in on["chat"][0][2]
    assert on["push"]   # no call open: his phone


def test_it_only_reads_and_a_write_is_refused(on, monkeypatch):
    from app.blocks import tasks
    ran = []
    monkeypatch.setitem(tools.HANDLERS, "list_delete", lambda a, c: ran.append(a) or {"ok": True})
    model = Model(_msg(calls=[("list_delete", {"list": "shopping", "match_text": "حليب"})]))
    monkeypatch.setattr(background, "call", model)
    row = _wait(_start()["job"])
    assert row["status"] == jobs.DONE and ran == []
    assert all(set(o) <= set(tasks.ALLOWED) for o in model.offered)


def test_a_page_read_takes_his_own_data_away(on, monkeypatch):
    from app.brain import job_runner
    monkeypatch.setattr("app.brain.tools_browser.offered", lambda uid: True)
    assert "page_read" in job_runner._tools_now("userA", [])
    after_page = job_runner._tools_now("userA", ["page_read"])
    assert "recall" not in after_page and "table_query" not in after_page
    assert "page_read" not in job_runner._tools_now("userA", ["recall"])


def test_its_end_is_told_once_whoever_comes_first(on):
    with active_user_profile_context(A):
        now = datetime.now(timezone.utc)
        jobs._coll().insert_one({"_id": "j1", "title": "x", "status": jobs.DONE, "result": None,
                                 "told_at": None, "source": "chat", "thread_id": "t1", "lang": "ar",
                                 "created_at": now})
        row = jobs.get("j1")
        jobs.tell(row)
        jobs.tell(row)
    assert len(on["chat"]) == 1


def test_an_open_call_gets_it_in_its_inbox_not_the_phone(on, monkeypatch, brain_db):  # noqa: F811
    from app.api.voice_ws import inbox
    monkeypatch.setattr("app.api.voice_ws.calls.live", lambda account: True)
    monkeypatch.setattr(inbox, "SAY_S", 60.0)
    monkeypatch.setattr(background, "call", Model())
    _wait(_start()["job"])
    assert on["push"] == []
    taken = inbox.take("userA")
    assert taken and "السعر 40" in taken["text"]
    assert inbox.take("userB") is None


def test_unsaid_on_the_call_it_goes_to_his_phone(on, monkeypatch):
    from app.api.voice_ws import inbox
    monkeypatch.setattr("app.api.voice_ws.calls.live", lambda account: True)
    monkeypatch.setattr(inbox, "SAY_S", 0.05)
    monkeypatch.setattr(background, "call", Model())
    _wait(_start()["job"])
    time.sleep(0.3)
    assert on["push"] and inbox.take("userA") is None


def test_a_result_the_call_dropped_in_the_middle_of_goes_to_his_phone(on, monkeypatch):
    from app.api.voice_ws import inbox
    monkeypatch.setattr(inbox, "SAY_S", 60.0)
    assert inbox.put("userA", "j1", "خلصت المقارنة")
    row = inbox.take("userA")
    inbox.unsaid(row["id"])
    inbox.unsaid(row["id"])
    assert on["push"] == [("userA", "خلصت المقارنة")] and inbox.take("userA") is None


def test_what_waited_on_a_call_a_restart_cut_goes_to_his_phone(on, monkeypatch, brain_db):  # noqa: F811
    from app.api.voice_ws import inbox
    from app.services import schedule_runner
    monkeypatch.setattr(inbox, "SAY_S", 60.0)
    inbox.put("userA", "j1", "خلصت")
    schedule_runner._sweep_jobs(None)
    assert on["push"] == []                    # still its call's to say
    brain_db.sandy_call_inbox.update_many({}, {"$set": {"at": datetime.now(timezone.utc) - timedelta(minutes=5)}})
    schedule_runner._sweep_jobs(None)
    schedule_runner._sweep_jobs(None)
    assert on["push"] == [("userA", "خلصت")]


def test_the_sweep_tells_a_job_a_restart_cut_off(on, brain_db):  # noqa: F811
    old = datetime.now(timezone.utc) - timedelta(seconds=jobs.STALE_S + 5)
    brain_db.sandy_jobs.insert_one({"_id": "j9", "user_id": "userA", "title": "المقارنة",
                                    "status": jobs.RUNNING, "beat_at": old, "told_at": None,
                                    "source": "chat", "thread_id": "t1", "lang": "ar", "created_at": old})
    assert jobs.sweep() == 1
    assert brain_db.sandy_jobs.find_one({"_id": "j9"})["reason"] == "restart"
    assert on["chat"][0][2] == lang.PHRASES["job_restart"]["ar"].format(title="المقارنة")


def test_limits_two_open_and_the_day(on, monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, uid: jobs._SLOTS.release())
    assert _start(request="واحد")["ok"] and _start(request="اتنين")["ok"]
    third = _start(request="تلاتة")
    assert not third["ok"] and third["reply"] == lang.PHRASES["job_too_many"]["ar"]
    brain_db.sandy_jobs.update_many({}, {"$set": {"status": jobs.DONE}})
    monkeypatch.setattr(config, "SANDY_JOBS_DAILY", 2)
    capped = _start(request="أربعة")
    assert not capped["ok"] and capped["reply"] == lang.PHRASES["job_daily_cap"]["ar"]


def test_three_begun_in_one_millisecond_keep_their_order(on, monkeypatch):
    """A stored date keeps milliseconds: three jobs begun in one, the last with the smallest id,
    were counted by id, so the third saw nobody before it and began (the limit test's flake)."""
    from app.blocks import _base
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, uid: jobs._SLOTS.release())
    # Today, not a fixed day: a job keeps for KEEP (seven days) under a TTL index, so a fixed
    # date went stale on 16 Dec 2026 and the jobs had gone before the third was counted.
    t0 = datetime.now(timezone.utc).replace(microsecond=500)
    times = iter([t0 + timedelta(microseconds=i) for i in range(3)])
    ids = iter(["c" * 32, "b" * 32, "a" * 32])
    monkeypatch.setattr(jobs, "_now", lambda: next(times))
    monkeypatch.setattr(_base, "new_id", lambda: next(ids))
    assert _start(request="واحد")["ok"] and _start(request="اتنين")["ok"]
    third = _start(request="تلاتة")
    assert not third["ok"] and third["reply"] == lang.PHRASES["job_too_many"]["ar"]


def test_the_same_request_in_the_same_minute_is_one_job(on, monkeypatch):
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, uid: jobs._SLOTS.release())
    assert _start()["job"] == _start()["job"]


def test_his_stop_stops_it_and_nothing_is_told(on, monkeypatch):
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, uid: jobs._SLOTS.release())
    job = _start()["job"]
    with active_user_profile_context(A):
        out = tools.execute("job_stop", {"match_text": "المقارنة"}, TurnCtx(user_id="userA"))
        assert out["ok"] and jobs.get(job)["status"] == jobs.STOPPED
    assert on["chat"] == [] and on["push"] == []


def test_stop_everything_stops_his_jobs(on, monkeypatch):
    from app.features import stop_all
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, uid: jobs._SLOTS.release())
    job = _start()["job"]
    stop_all.stop("userA")
    with active_user_profile_context(A):
        assert jobs.get(job)["status"] == jobs.STOPPED


def test_a_running_job_is_in_her_state_and_his_only(on, monkeypatch):
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, uid: jobs._SLOTS.release())
    _start()
    with active_user_profile_context(A):
        assert "المقارنة" in context_state.state_block()
    with active_user_profile_context(B):
        assert "المقارنة" not in context_state.state_block()


def test_the_api_is_his_own(on, monkeypatch):
    from flask import Flask

    from app.api import jobs_api
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, uid: jobs._SLOTS.release())
    job = _start()["job"]
    app = Flask(__name__)
    monkeypatch.setattr("app.api._common.require_tenant", lambda f: f)
    jobs_api.register_jobs_api(app)
    with app.test_request_context():
        view = app.view_functions["api_job"]
        with active_user_profile_context(A):
            assert view(claims={"user_id": "userA"}, job_id=job)[1] == 200
        with active_user_profile_context(B):
            assert view(claims={"user_id": "userB"}, job_id=job)[1] == 404


def test_off_without_the_switch(on, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert "work_later" not in [t["function"]["name"] for t in tools.openai_tools("userA")]
    assert not _start()["ok"]


def test_the_turn_names_each_job_for_its_card_under_the_reply(on, monkeypatch):
    """The chat's reply carries every job it started (`state["jobs"]`, the stream's `done`), so the
    app can show a card for each and follow or stop it (`GET /api/jobs/<id>`)."""
    from app.brain import loop
    monkeypatch.setattr(background, "call", Model())
    model = ScriptedModel(tools_reply(call("work_later", request="قارنيلي أسعار آيفون", title="المقارنة"),
                                      call("work_later", request="دوّريلي على فنادق", title="الفنادق")),
                          text_reply("بشتغل عليهم وبخبّرك"))
    with active_user_profile_context(A):
        state = loop.run_turn("قارنيلي أسعار آيفون ودوّريلي على فنادق", user_id="userA", chat_id="userA",
                              complete=model)
    assert len(set(state["jobs"])) == 2
    assert state["execution_result"]["reply"] == lang.say("job_started"), "said once, not once for each"
    assert [_wait(job)["title"] for job in state["jobs"]] == ["المقارنة", "الفنادق"]



def _ended(job_id, *, thread="t1", told=True, result="السعر 40 بموقع أ"):
    now = datetime.now(timezone.utc)
    jobs._coll().insert_one({"_id": job_id, "title": "المقارنة", "status": jobs.DONE, "result": result,
                             "told_at": now if told else None, "source": "chat", "thread_id": thread,
                             "lang": "ar", "seen": False, "created_at": now, "ended_at": now})


def _turn(message, thread):
    from app.brain import loop
    model = ScriptedModel(text_reply("ok"))
    loop.run_turn(message, user_id="userA", chat_id="userA", conversation_id=thread,
                  complete=model)
    return system_of(model.seen[0])


@pytest.mark.parametrize("message", ["شو في جديد؟", "what's new?"])
def test_a_new_chat_is_told_how_the_job_ended_once(on, message):
    """A job's end was said only in the chat it came from: a new chat (no greeting) never heard
    of it. Its next turn is given it, and it is seen after."""
    with active_user_profile_context(A):
        _ended("j1")
        assert "السعر 40 بموقع أ" in _turn(message, "t2")
        assert jobs.get("j1")["seen"] is True
        assert "السعر 40 بموقع أ" not in _turn(message, "t3")


def test_the_chat_it_was_said_in_is_not_told_it_again(on):
    with active_user_profile_context(A):
        _ended("j1")
        assert "السعر 40 بموقع أ" not in _turn("تمام", "t1")
        assert jobs.get("j1")["seen"] is True


def test_another_accounts_job_is_never_told(on):
    with active_user_profile_context(B):
        _ended("jb")
    with active_user_profile_context(A):
        assert "السعر 40" not in _turn("شو في جديد؟", "t2")
    with active_user_profile_context(B):
        assert jobs.get("jb")["seen"] is False
