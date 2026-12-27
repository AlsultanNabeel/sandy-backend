"""This month's allowance (`features/allowance`): every paid call lands on the user's month, the
limit is his own or the default, and past it she keeps talking with what matters."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app import config
from app.brain import background, essentials, lang, model, router
from app.features import allowance, trace_store, users_store
from app.utils.user_profiles import active_user_profile_context

ME = "userA"


@pytest.fixture(autouse=True)
def limits(monkeypatch):
    monkeypatch.setattr(config, "SANDY_MONTHLY_LIMIT_USD", 5.0)
    monkeypatch.setattr(config, "SANDY_OWNER_ACCOUNTS", "owner1")


def _month(db, uid=ME):
    return db[allowance.COLLECTION].find_one({"_id": allowance._key(uid)}) or {}


def _spend(usd, uid=ME):
    allowance.add(uid, {"chat": usd})


# ── what is counted ───────────────────────────────────────────────────────────

def test_a_finished_turn_is_on_his_month_by_kind(brain_db):  # noqa: F811
    trace = trace_store.Trace(ME, "chat")
    trace.add_model_call("azure", "gpt-4.1", tokens_in=1_000_000)
    trace.add_fee("flux_image", 0.03)
    trace.add_fee("exa_search", 0.007)
    trace.finish(routed_by="brain")
    row = _month(brain_db)
    assert row["by"] == pytest.approx({"chat": 2.0, "images": 0.03, "search": 0.007})
    assert row["usd"] == pytest.approx(2.037) and row["user_id"] == ME


def test_a_call_that_ends_after_its_turn_is_counted_on_both(brain_db):  # noqa: F811
    trace = trace_store.Trace(ME, "chat")
    trace.add_model_call("azure", "gpt-4.1", tokens_in=1_000_000)
    trace.finish(routed_by="brain")
    with trace_store.using(trace):       # the summary its memory asked for, a moment later
        trace_store.note_model_call("azure", "gpt-4.1", tokens_in=500_000, tokens_out=10)
    row = brain_db[trace_store.COLLECTION].find_one({"_id": trace.id})
    assert len(row["model_calls"]) == 2 and row["tokens_in"] == 1_500_000
    assert row["cost_usd"] == pytest.approx(3.00008) and _month(brain_db)["usd"] == pytest.approx(3.00008)


def test_a_call_counted_while_the_row_is_written_is_not_lost(brain_db, monkeypatch):  # noqa: F811
    trace = trace_store.Trace(ME, "chat")
    row = trace._row

    def while_written(*args):
        made = row(*args)
        trace.add_fee("steel_tool", 0.005)
        return made
    monkeypatch.setattr(trace, "_row", while_written)
    trace.finish(routed_by="brain")
    kept = brain_db[trace_store.COLLECTION].find_one({"_id": trace.id})
    assert kept["cost_usd"] == pytest.approx(0.005) and _month(brain_db)["by"] == pytest.approx({"browser": 0.005})


def test_work_that_broke_still_cost_what_it_cost(brain_db):  # noqa: F811
    with pytest.raises(ValueError), trace_store.background(ME, "job"):
        trace_store.note_fee("steel_tool")
        raise ValueError
    assert _month(brain_db)["usd"] == pytest.approx(0.005)


def test_a_paid_call_outside_any_trace_is_on_his_month(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        trace_store.note_model_call("embeddings", "text-embedding-3-small", tokens_in=1_000_000)
        trace_store.note_fee("exa_search")
    assert _month(brain_db)["usd"] == pytest.approx(0.027)
    trace_store.note_fee("exa_search")   # nobody's: nowhere to put it, and nothing breaks
    assert brain_db[allowance.COLLECTION].count_documents({}) == 1


def test_a_calls_thinking_is_billed_as_its_answer(brain_db):  # noqa: F811
    trace = trace_store.Trace(ME, "voice")
    for _ in range(2):
        trace_store.note_live_usage(trace, "gemini-3.8-live", NS(
            prompt_token_count=10, response_token_count=100, thoughts_token_count=40))
    [one] = trace.model_calls
    assert one["tokens_out"] == 280 and one["tokens_reasoning"] == 80


def test_a_web_search_has_its_fee(brain_db, monkeypatch):  # noqa: F811
    from app.integrations import exa_client
    monkeypatch.setattr(exa_client.http_read, "call", lambda *a, **k: NS(
        raise_for_status=lambda: None, json=lambda: {"results": []}))
    with trace_store.background(ME, "web_summary"):
        exa_client.search_exa("x", "key")
    assert _month(brain_db)["by"] == pytest.approx({"search": 0.007})


def test_the_apps_summary_is_counted(brain_db, monkeypatch):  # noqa: F811
    from app.brain import summary

    def answered(*_a, **_k):
        trace_store.note_model_call("azure", "gpt-4.1", tokens_in=1000)
        return model.Reply(text="ملخص")
    monkeypatch.setattr(model, "complete", answered)
    monkeypatch.setattr("app.brain.tools_recall.summarize", lambda a, c: {
        "ok": True, "rows": [1], "count": 1, "instruction": "", "period": "today", "from": "", "to": ""})
    with active_user_profile_context(A):
        assert summary.summarize_text(ME, "today")["ok"]
    assert _month(brain_db)["usd"] == pytest.approx(0.002)


# ── the limit ─────────────────────────────────────────────────────────────────

def test_the_limit_is_his_own_else_the_default_and_the_owner_has_none(brain_db):  # noqa: F811
    users = brain_db["sandy_users"]
    users.update_one({"_id": ME}, {"$set": {"name": "A"}}, upsert=True)
    assert allowance.limit_for(ME) == 5.0 and allowance.limit_for("owner1") == 0.0
    assert allowance.set_limit(ME, 12) and allowance.limit_for(ME) == 12.0
    assert allowance.set_limit(ME, 0) and allowance.limit_for(ME) == 0.0
    assert allowance.set_limit(ME, None) and allowance.limit_for(ME) == 5.0
    assert not allowance.set_limit("nobody", 3)


@pytest.mark.parametrize("usd,state", [(3.9, "ok"), (4.0, "near"), (4.99, "near"), (5.0, "over")])
def test_the_state_follows_what_he_used(brain_db, usd, state):  # noqa: F811
    _spend(usd)
    assert allowance.month(ME)["state"] == state and allowance.over(ME) is (state == "over")


def test_the_owner_is_never_over(brain_db):  # noqa: F811
    _spend(900, "owner1")
    assert allowance.month("owner1")["state"] == "unlimited" and not allowance.over("owner1")


def test_a_new_month_starts_again(brain_db, monkeypatch):  # noqa: F811
    _spend(9)
    monkeypatch.setattr(allowance, "_now", lambda: datetime(2027, 12, 31, 12, tzinfo=timezone.utc))
    assert not allowance.over(ME) and allowance.renews_on() == "2028-01-01"


def test_a_read_that_fails_limits_no_one(brain_db, monkeypatch):  # noqa: F811
    from pymongo.errors import PyMongoError

    def down(_uid):
        raise PyMongoError("down")
    _spend(9)
    monkeypatch.setattr(allowance, "_row", down)
    assert allowance.over(ME) is False and allowance.notice(ME, "chat") is None


def test_he_is_told_once_near_the_end_and_once_at_it(brain_db):  # noqa: F811
    assert allowance.notice(ME, "chat") is None
    _spend(4.2)
    assert allowance.notice(ME, "chat") == {"state": "near", "text": lang.say("allowance_near")}
    assert allowance.notice(ME, "chat") is None
    assert allowance.notice(ME, "voice")["state"] == "near"      # who only calls hears it too
    _spend(1)
    assert allowance.notice(ME, "chat")["state"] == "over" and allowance.notice(ME, "chat") is None


def test_a_raised_limit_warns_anew(brain_db):  # noqa: F811
    brain_db["sandy_users"].update_one({"_id": ME}, {"$set": {"name": "A"}}, upsert=True)
    _spend(4.2)
    assert allowance.notice(ME, "chat")
    allowance.set_limit(ME, 5.1)
    assert allowance.notice(ME, "chat")["state"] == "near"


# ── past it ───────────────────────────────────────────────────────────────────

def _specs(*names):
    return [{"type": "function", "function": {"name": n}} for n in names]


def test_past_it_the_light_model_answers_with_the_few_tools(brain_db, monkeypatch):  # noqa: F811
    _spend(6)
    asked = []

    def light(messages, tools, on_text=None, *, model_hint=None, **_k):
        asked.append((messages, [t["function"]["name"] for t in tools], model_hint))
        return model.Reply(text="هلا")
    monkeypatch.setattr(model, "primary", light)
    monkeypatch.setattr(config, "SANDY_LIGHT_DEPLOYMENT", "light")
    step = router.for_user(ME, "ضيفي خبز")
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    assert step(messages, _specs("web_search", "device_control", "image", "schedule")).text == "هلا"
    [(sent, names, hint)] = asked
    assert names == ["device_control", "schedule"] and hint == "light"
    assert [m["content"] for m in sent] == ["s", essentials.NOTE, "u"]
    step(messages, [])       # a rewrite of her words: as it was
    assert asked[1][0] == messages


def test_the_light_model_failing_is_not_silence(brain_db, monkeypatch):  # noqa: F811
    _spend(6)

    def down(*_a, **_k):
        raise RuntimeError("down")
    monkeypatch.setattr(model, "primary", down)
    monkeypatch.setattr(model, "complete", lambda m, t, on_text=None: model.Reply(text="معك"))
    assert router.for_user(ME)([{"role": "user", "content": "x"}], []).text == "معك"


def test_within_it_the_turn_is_routed_as_always(brain_db):  # noqa: F811
    _spend(4.9)
    assert not isinstance(router.for_user(ME, "مرحبا"), essentials.Step)


def test_every_essential_tool_exists_and_none_is_a_paid_one():
    from app.brain import tools
    assert allowance.ESSENTIAL <= set(tools.HANDLERS)
    assert not allowance.ESSENTIAL & {"web_search", "image", "page_read", "page_browse", "page_fill",
                                      "work_later", "task_create", "photo_look", "listen_save",
                                      "service_read", "service_act", "receipt_save"}


def test_a_call_opens_with_the_few_tools_and_is_told_why(brain_db):  # noqa: F811
    from app.api.voice_ws import memory
    from app.brain import voice
    _spend(6)
    live: dict = {}
    text = memory.session_context_for(ME, "app", "A", [], live)
    assert essentials.NOTE in text and lang.say("allowance_over") in text and live["few_tools"]
    names = {d["name"] for d in voice.declarations(user_id=ME, few=True)}
    assert {"confirm", "end_call", "device_control", "schedule"} <= names and "web_search" not in names


def test_a_call_within_it_is_as_it_was(brain_db):  # noqa: F811
    from app.api.voice_ws import memory
    live: dict = {}
    assert essentials.NOTE not in memory.session_context_for(ME, "app", "A", [], live)
    assert live["few_tools"] is False


def test_new_paid_work_waits_and_says_so(brain_db, monkeypatch):  # noqa: F811
    from app.features import browser_job, jobs, robot_voice
    _spend(6)
    with active_user_profile_context(A):
        with pytest.raises(jobs.Busy) as job:
            jobs.start("x", "x", user_id=ME, thread_id="t", source="chat", language="ar")
        monkeypatch.setattr(browser_job, "_proven", lambda: True)
        monkeypatch.setattr("app.features.web_page.check_url", lambda url, session=False: url)
        with pytest.raises(browser_job.Busy) as fill:
            browser_job.start({"url": "https://a.test"}, user_id=ME, thread_id="t", language="ar")
    assert lang.say(f"job_{job.value.code}") and lang.say(f"fill_{fill.value.code}")
    monkeypatch.setattr(users_store, "reply_on_robot", lambda uid: True)
    monkeypatch.setattr(robot_voice, "_wanted", {})
    monkeypatch.setattr(robot_voice, "robot", lambda uid: ("n1", ""))
    assert robot_voice.reply(ME, "هلا") == {"spoken": False, "why": "allowance"}


def test_a_scheduled_task_waits_without_failing(brain_db, monkeypatch):  # noqa: F811
    from app.brain import task_runner
    _spend(6)
    monkeypatch.setattr("app.utils.flags.on", lambda *a: True)
    monkeypatch.setattr(task_runner, "_probe", lambda *a: pytest.fail("it ran"))
    with active_user_profile_context(A):
        assert task_runner.run({"_id": "t1", "payload": {}}, ME) is None


def test_the_niceties_fall_back_and_her_memory_does_not(brain_db, monkeypatch):  # noqa: F811
    _spend(6)
    monkeypatch.setattr(model, "answer", lambda *a, **k: "asked")
    for what in allowance.PAUSED:
        with pytest.raises(allowance.AllowanceUsed):
            background.call(what, [], priority=background.BACKGROUND, user_id=ME)
    assert background.call("stm_summary", [], priority=background.BACKGROUND, user_id=ME) == "asked"


# ── the routes ────────────────────────────────────────────────────────────────

@pytest.fixture()
def client(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    brain_db["sandy_users"].insert_one({"_id": "u1", "name": "Lina", "ai_consent": {"version": 1}})
    return create_app(mongo_db=brain_db).test_client()


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_his_page_shows_shares_and_no_dollars(client):
    allowance.add("u1", {"voice": 3.0, "chat": 1.0})
    got = client.get("/api/usage", headers=_h("u1")).get_json()
    assert got == {"state": "near", "share": 0.8, "renews_on": allowance.renews_on(),
                   "by": [{"kind": "voice", "share": 0.75}, {"kind": "chat", "share": 0.25}]}
    assert client.get("/api/usage").status_code == 401


def test_the_owner_sees_everyone_and_changes_a_limit(client):
    allowance.add("u1", {"chat": 2.0})
    path = "/api/owner/allowances"
    assert client.get(path, headers=_h("u1")).status_code == 404
    assert client.post(path, json={"user": "u1", "usd": 0}, headers=_h("u1")).status_code == 404
    got = client.get(path, headers=_h("owner1")).get_json()
    assert got == {"default_usd": 5.0, "users": [
        {"user_id": "u1", "label": "Lina", "used_usd": 2.0, "limit_usd": 5.0, "own_limit": False, "state": "ok"}]}
    [row] = client.post(path, json={"user": "u1", "usd": 2}, headers=_h("owner1")).get_json()["users"]
    assert row["limit_usd"] == 2.0 and row["own_limit"] and row["state"] == "over"
    [row] = client.post(path, json={"user": "u1", "usd": None}, headers=_h("owner1")).get_json()["users"]
    assert not row["own_limit"] and row["state"] == "ok"
    for bad in ({"user": "u1"}, {"user": "u1", "usd": -1}, {"user": "u1", "usd": "5"}, {"user": "u1", "usd": True}, []):
        assert client.post(path, json=bad, headers=_h("owner1")).status_code == 400, bad
    assert client.post(path, json={"user": "zz", "usd": 1}, headers=_h("owner1")).status_code == 404


@pytest.mark.parametrize("path,body", [("/api/image", {"prompt": "قطة"}),
                                       ("/api/summary", {"period": "today"}),
                                       ("/api/voice/tts", {"text": "مرحبا"})])
def test_what_waits_is_refused_kindly(client, path, body):
    allowance.add("u1", {"chat": 9.0})
    got = client.post(path, json=body, headers=_h("u1"))
    assert got.status_code == 429 and got.get_json()["error"] == "allowance"
    assert "رصيدك" in got.get_json()["message"]


def test_the_chat_is_answered_and_the_app_told_once(client, monkeypatch):
    allowance.add("u1", {"chat": 9.0})
    monkeypatch.setattr(model, "primary", lambda *a, **k: model.Reply(text="أنا معك"))
    said = [client.post("/api/agent", json={"message": "مضايق شوي"}, headers=_h("u1")) for _ in range(2)]
    assert [r.status_code for r in said] == [200, 200]
    first, second = (r.get_json() for r in said)
    assert first["reply"] == "أنا معك" and first["allowance"]["state"] == "over"
    assert "allowance" not in second


def test_a_device_still_runs_past_it(brain_db, monkeypatch):  # noqa: F811
    from app.brain import loop, tools
    _spend(9)
    ran = []
    monkeypatch.setitem(tools.HANDLERS, "device_control", lambda a, c: ran.append(a) or {"ok": True, "reply": "طفّيت الضو"})
    scripted = ScriptedModel(tools_reply(call("device_control", device="الضو", action="off")), text_reply("طفّيته"))
    monkeypatch.setattr(model, "primary", lambda m, t, on_text=None, **_k: scripted(m, t, on_text=on_text))
    with active_user_profile_context(A):
        state = loop.run_turn("لو سمحتي الضو كتير قوي وبدي أنام", user_id=ME, chat_id=ME, complete=None)
    assert ran and state["final_response"]
