"""The parts under a chat reply (`brain/parts.py`, the `chat_parts` switch): made only from what
the turn's tools read, each held to a strict shape, one account's never in another's, and with
the switch off nothing changes for the app."""
from __future__ import annotations

import json
from functools import partial

import mongomock
import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import entries
from app.brain import confirm, currency, lang, loop, parts
from app.brain.ctx import TurnCtx
from app.features import users_store
from app.utils.user_profiles import active_user_profile_context

PROFILES = {"userA": A, "userB": B}


def _turn(uid, model, message):
    with active_user_profile_context(PROFILES[uid]):
        return loop.run_turn(message, user_id=uid, chat_id=uid, complete=model)


def _spend(uid, *rows):
    with active_user_profile_context(PROFILES[uid]):
        for text, amount, cat in rows:
            entries.add("expense", text, {"amount": amount, "category": cat})


def _asks_spending(reply):
    return ScriptedModel(tools_reply(call("recall", kind="expense", period="month")), text_reply(reply))


def _charts(state):
    return [p for p in state["parts"] if p["type"] == "chart"]


def test_switch_off_no_parts(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    _spend("userA", ("lunch", 20, "food"), ("taxi", 8, "transport"))
    state = _turn("userA", _asks_spending("You spent 28, see https://example.com/x"), "how much did I spend this month?")
    assert state["parts"] == []


def test_switch_for_another_account_only_no_parts(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userB"]}))
    _spend("userA", ("lunch", 20, "food"), ("taxi", 8, "transport"))
    assert _turn("userA", _asks_spending("28 in all."), "how much did I spend this month?")["parts"] == []


def test_the_chart_is_his_own_spending_and_never_another_accounts(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA", "userB"]}))
    _spend("userA", ("lunch", 20, "food"), ("taxi", 8, "transport"), ("dinner", 12, "food"))
    _spend("userB", ("rent", 900, "bills"), ("cinema", 30, "fun"))

    a = _charts(_turn("userA", _asks_spending("You spent 40."), "how much did I spend this month?"))
    b = _charts(_turn("userB", _asks_spending("You spent 930."), "how much did I spend this month?"))

    assert a == [{"type": "chart", "kind": "bar", "title": "Spending by category",
                  "points": [{"label": "Food", "value": 32}, {"label": "Transport", "value": 8}]}]
    assert [p["label"] for p in b[0]["points"]] == ["Bills", "Fun"]
    assert {p["value"] for p in a[0]["points"]}.isdisjoint({900, 30})


def test_the_chart_is_in_the_turns_language(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    _spend("userA", ("غدا", 20, "food"), ("تكسي", 8, "transport"))
    chart = _charts(_turn("userA", _asks_spending("صرفت ٢٨."), "قديش صرفت هالشهر؟"))[0]
    assert chart["title"] == lang.PHRASES["part_spending_title"]["ar"]
    assert [p["label"] for p in chart["points"]] == ["أكل", "مواصلات"]


def test_one_category_is_no_chart_and_nothing_read_is_none(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    _spend("userA", ("lunch", 20, "food"))
    assert _charts(_turn("userA", _asks_spending("20."), "how much did I spend this month?")) == []
    # A reply with no tool at all: the model's numbers never become a chart.
    assert _turn("userA", ScriptedModel(text_reply("About 40 on food, 8 on taxis.")), "guess my spending")["parts"] == []


def test_links_in_the_reply_https_only(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    reply = ("Read [the guide](https://www.example.com/guide). Also https://news.example.org/a?b=1, "
             "not http://plain.example.com or javascript:alert(1).")
    links = [p for p in _turn("userA", ScriptedModel(text_reply(reply)), "any links?")["parts"] if p["type"] == "link"]
    assert links == [
        {"type": "link", "url": "https://www.example.com/guide", "title": "the guide", "site": "example.com"},
        {"type": "link", "url": "https://news.example.org/a?b=1", "site": "news.example.org"}]


@pytest.mark.parametrize("language,yes,no", [("ar", "اه", "لا"), ("en", "Yes", "No")])
def test_a_held_question_gets_yes_and_no_that_the_confirm_reader_takes(language, yes, no):
    held = {"action": "run", "summary": "x"}
    with lang.using(language):
        acts = parts.build(TurnCtx(user_id="u"), "", pending=held)
    assert [(a["do"], a["text"]) for a in acts] == [("send", yes), ("send", no)]
    assert [confirm.answer(a["text"]) for a in acts] == ["yes", "no"]


def test_a_pick_gets_no_buttons_and_undo_mirrors_the_offer():
    pick = {"action": confirm.CHOOSE, "candidates": [{"id": "1", "text": "a"}]}
    with lang.using("en"):
        acts = parts.build(TurnCtx(user_id="u"), "", pending=pick, undo={"turn": "abcdef0123456789", "label": "x"})
    assert acts == [{"type": "action", "do": "undo", "label": "Undo", "turn": "abcdef0123456789"}]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_budget_warning_from_the_numbers_remember_read(language):
    ctx = TurnCtx(user_id="u")
    ctx.artifacts["budget"] = {"spent": 95.0, "limit": 100.0}
    with lang.using(language):
        near = parts.build(ctx, "")
        ctx.artifacts["budget"] = {"spent": 120.0, "limit": 100.0}
        over = parts.build(ctx, "")
        said = partial(currency.said, code=users_store.get_currency("u") or "")
        assert near[0]["text"] == lang.say("part_budget_near", spent=said(95), limit=said(100))
        assert over[0]["text"] == lang.say("part_budget_over", spent=said(120), limit=said(100))
    assert near[0]["tone"] == over[0]["tone"] == "warn"
    ctx.artifacts["budget"] = {"spent": 10.0, "limit": 100.0}
    assert parts.build(ctx, "") == []


def test_a_grouped_table_query_is_a_chart_and_a_partial_one_is_none():
    ctx = TurnCtx(user_id="u")
    ctx.results.append(("table_query", {"ok": True, "name": "Gym", "op": "sum", "field": "Minutes", "by": "Day",
                                        "groups": [{"key": "Mon", "value": 30, "count": 1},
                                                   {"key": "Tue", "value": 45, "count": 2}]}))
    with lang.using("en"):
        assert parts.build(ctx, "") == [{"type": "chart", "kind": "bar", "title": "Gym by Day",
                                         "points": [{"label": "Mon", "value": 30}, {"label": "Tue", "value": 45}]}]
    ctx.results.append(("table_query", {"ok": True, "name": "Gym", "op": "sum", "by": "Day",
                                        "groups": [{"key": None, "value": 3}, {"key": "Tue", "value": 4}]}))
    assert parts.build(ctx, "") == []


def test_clean_drops_what_is_not_its_shape_and_caps_the_rest():
    pt = [{"label": "a", "value": 1}, {"label": "b", "value": 2}]
    got = parts.clean([
        {"type": "callout", "tone": "info", "text": "x" * 999, "extra": "dropped"},
        {"type": "callout", "tone": "loud", "text": "bad tone"},
        {"type": "chart", "kind": "pie", "title": "t", "points": pt},
        {"type": "chart", "kind": "line", "title": "t", "points": pt[:1]},
        {"type": "chart", "kind": "line", "title": "t", "points": pt + [{"label": "c", "value": float("nan")}]},
        {"type": "chart", "kind": "line", "title": "t", "points": [{"label": str(i), "value": i} for i in range(13)]},
        {"type": "chart", "kind": "bar", "title": "t", "unit": "JOD", "points": pt},
        {"type": "link", "url": "http://a.com"},
        {"type": "link", "url": "javascript:alert(1)"},
        {"type": "link", "url": "https://bank.com@evil.io/"},
        {"type": "link", "url": "https://localhost/"},
        {"type": "link", "url": "https://a.com/" + "x" * 3000},
        {"type": "action", "do": "pay", "label": "Pay"},
        {"type": "action", "do": "send", "label": "Go", "text": "delete everything"},
        {"type": "action", "do": "undo", "label": "Undo", "turn": "../../x"},
        {"type": "script", "src": "x"}, "not a dict", None,
    ])
    assert got == [{"type": "callout", "tone": "info", "text": "x" * parts.TEXT_MAX},
                   {"type": "chart", "kind": "bar", "title": "t", "unit": "JOD", "points": pt}]
    many = parts.clean([{"type": "link", "url": f"https://a{i}.com"} for i in range(9)])
    assert len(many) == parts.MAX_OF["link"]
    assert parts.clean("nope") == []


# ── the route: absent with nothing, carried on /api/agent and the stream's last event ──

@pytest.fixture()
def app(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=mongomock.MongoClient().db).test_client()


def _h(uid="u1"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _last_event(client):
    lines = client.post("/api/agent/stream", json={"message": "hi"}, headers=_h()).get_data(as_text=True)
    return [json.loads(x[6:]) for x in lines.splitlines() if x.startswith("data: ")][-1]


def test_the_route_leaves_parts_out_when_there_are_none(app, monkeypatch):
    monkeypatch.setattr(loop, "run_turn", lambda message, **kw: {"final_response": "ok", "parts": []})
    assert "parts" not in app.post("/api/agent", json={"message": "hi"}, headers=_h()).get_json()
    assert "parts" not in _last_event(app)


def test_the_route_carries_the_parts_on_the_last_event(app, monkeypatch):
    made = [{"type": "callout", "tone": "done", "text": "ok"}]
    monkeypatch.setattr(loop, "run_turn", lambda message, **kw: {"final_response": "ok", "parts": made})
    assert app.post("/api/agent", json={"message": "hi"}, headers=_h()).get_json()["parts"] == made
    last = _last_event(app)
    assert last["done"] and last["parts"] == made and last["reply"] == "ok"


# 13 Dec 2026: a reply's chart and links were gone when the chat was read again from its history.
def test_a_kept_reply_keeps_its_parts_but_never_its_buttons(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    c = create_app(mongo_db=brain_db).test_client()
    h = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    cid = "conv-12345678"
    sent = [{"type": "callout", "tone": "warn", "text": "قربت", "extra": 1},
            {"type": "chart", "kind": "bar", "title": "t", "points": [{"label": "a", "value": 1}]},
            {"type": "link", "url": "http://x.com"},
            {"type": "link", "url": "https://x.com/a", "site": "x.com"},
            {"type": "action", "do": "undo", "label": "تراجع", "turn": "t" * 16},
            {"type": "action", "do": "send", "label": "اه", "text": "اه"}]
    c.post(f"/api/conversations/{cid}/messages", json={"role": "sandy", "text": "t", "parts": sent}, headers=h)
    c.post(f"/api/conversations/{cid}/messages", json={"role": "user", "text": "u", "parts": sent}, headers=h)
    c.post(f"/api/conversations/{cid}/messages", json={"role": "sandy", "text": "t", "parts": "x"}, headers=h)
    kept = c.get(f"/api/conversations/{cid}", headers=h).get_json()["messages"]
    assert kept[0]["parts"] == [{"type": "callout", "tone": "warn", "text": "قربت"},
                                {"type": "link", "url": "https://x.com/a", "site": "x.com"}]
    assert "parts" not in kept[1] and "parts" not in kept[2]
    other = {"Authorization": f"Bearer {make_token('user', user_id='userB')}"}
    assert c.get(f"/api/conversations/{cid}", headers=other).status_code == 404
