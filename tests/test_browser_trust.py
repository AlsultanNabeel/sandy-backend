"""A site whose backend is on another address (`browser_gate.Gate(trusted=)`, `browser_sites.trust`,
`browser_job._trusting`): the gate blocks the scripts' calls to it, so a fill there cannot get
through; once it ends so, he is asked once, in his language, through the confirm flow, whether she
may talk to those hosts for that site alone. His yes keeps them and starts the same fill again,
whose calls to them then go; his no is kept too, so a host is asked about once per site until
he forgets his answer in the app. A host a value of his was stopped on is never
asked about, and another account never sees or uses his. The agent itself a stand-in."""
from __future__ import annotations

import ast
import asyncio
import time
from pathlib import Path

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401
from test_browser_fill import ARGS, URL, _fill, _job, _level, world  # noqa: F401

from app.brain import lang, loop, tools
from app.brain.ctx import TurnCtx
from app.features import browser_job, browser_sites, browser_store
from app.utils.user_profiles import active_user_profile_context

STORE = "https://firestore.googleapis.com/google.firestore.v1.Firestore"
DOCS = STORE + "/documents/products?pageSize=50"
LISTEN = STORE + "/Listen/channel?VER=8&RID=1&CVER=22"
SITE = "forms.example.com"


@pytest.fixture
def shop(world, monkeypatch):  # noqa: F811
    """The page's scripts call the store first: without it the agent gets nowhere."""
    world.calls = []

    async def agent(row, gate, client, tab, user_id, asked):
        for rid, method, url in (("x1", "GET", DOCS), ("x2", "POST", LISTEN)):
            client.handlers["Fetch.requestPaused"]({"requestId": rid, "resourceType": "XHR", "frameId": "f1",
                                                    "request": {"method": method, "url": url}}, "s1")
        for _ in range(5):
            await asyncio.sleep(0)
        went = {p["requestId"] for p in client.of("Fetch.continueRequest")}
        world.calls.append({"x1", "x2"} <= went)
        if not world.calls[-1]:
            return {"status": browser_store.DONE}            # no prices, no order: it stops short
        gate.acted("type", "Nabeel")
        asked.update(kind="click", target="t1", node=7, label="send")
        return {"status": browser_store.DONE}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    return world


def _trusted(who=A):
    with active_user_profile_context(who):
        return browser_sites.trusted(SITE)


@pytest.mark.parametrize("language, words", [
    ("ar", ("بيحكي مع firestore.googleapis.com", "تسمحلي أتعامل مع firestore.googleapis.com على forms.example.com بس")),
    ("en", ("talks to firestore.googleapis.com", "let me work with firestore.googleapis.com for forms.example.com only"))])
def test_a_site_whose_backend_is_blocked_asks_once_and_his_yes_keeps_it_and_fills_again(shop, language, words):
    _level("submit")
    asked = _fill(language)
    assert asked["needs_confirmation"] and all(w in asked["summary"] for w in words)
    [held] = asked["ids"]
    first = held.removeprefix(browser_job.TRUST_ID)
    assert held.startswith(browser_job.TRUST_ID) and _job(first)["reason"] == browser_job.TRUST
    # Nothing is kept before his yes, and the page it could not use is closed.
    assert _trusted() == [] and shop.calls == [False] and shop.released == ["st1"]
    again = _fill(language, confirmed_job=held)
    assert again["ok"] and again["verbatim"] and "firestore.googleapis.com" in again["reply"]
    assert _trusted() == ["firestore.googleapis.com"]
    with active_user_profile_context(A):
        row = browser_store.wait(again["job"], 5)
    # The same fill, begun again: the store's calls go, and it reaches the question to send.
    assert row["status"] == browser_store.HELD and row["args"] == ARGS and shop.calls == [False, True]


@pytest.mark.parametrize("language, said, no, told", [
    ("ar", "عبّيلي هالنموذج " + URL, "لأ", "قلتلي لأ"),
    ("en", "fill this form " + URL, "no", "you told me no")])
def test_in_a_turn_his_no_is_kept_for_the_site_and_never_asked_again_till_he_forgets_it(shop, language, said, no, told):
    _level("submit")
    model = ScriptedModel(tools_reply(call("page_fill", **ARGS)), text_reply("..."))
    with active_user_profile_context(A):
        first = loop.run_turn(said, user_id="userA", chat_id="userA", complete=model)
        assert first["pending_state"] and "firestore.googleapis.com" in first["final_response"]
        loop.run_turn(no, user_id="userA", chat_id="userA",
                      pending_state=first["pending_state"], complete=ScriptedModel(text_reply("ok")))
        assert browser_sites.refused(SITE) == ["firestore.googleapis.com"]
    assert _trusted() == [] and shop.opened == [1]
    with active_user_profile_context(A):
        again = loop.run_turn(said, user_id="userA", chat_id="userA",
                              complete=ScriptedModel(tools_reply(call("page_fill", **ARGS)), text_reply("...")))
    # Not asked again: told why, with where he can change his mind.
    assert not again["pending_state"] and told in again["final_response"]
    assert "sandy://browser/site?site=forms.example.com" in again["final_response"] and len(shop.opened) == 2
    with active_user_profile_context(A):
        browser_sites.forget(SITE, "firestore.googleapis.com")
        third = loop.run_turn(said, user_id="userA", chat_id="userA",
                              complete=ScriptedModel(tools_reply(call("page_fill", **ARGS)), text_reply("...")))
        assert third["pending_state"] and "firestore.googleapis.com" in third["final_response"]
        yes = "اه" if language == "ar" else "yes"
        loop.run_turn(yes, user_id="userA", chat_id="userA",
                      pending_state=third["pending_state"], complete=ScriptedModel(text_reply("ok")))
    assert _trusted() == ["firestore.googleapis.com"] and len(shop.opened) == 4


def test_a_new_request_instead_of_an_answer_keeps_no_answer(shop):
    _level("submit")
    with active_user_profile_context(A):
        first = loop.run_turn("fill this form " + URL, user_id="userA", chat_id="userA",
                              complete=ScriptedModel(tools_reply(call("page_fill", **ARGS)), text_reply("...")))
        loop.run_turn("what's the weather tomorrow?", user_id="userA", chat_id="userA",
                      pending_state=first["pending_state"], complete=ScriptedModel(text_reply("sunny")))
        assert browser_sites.refused(SITE) == [] and browser_sites.trusted(SITE) == []


def test_a_fill_past_its_time_on_such_a_site_asks_too(shop, monkeypatch):
    _level("submit")
    monkeypatch.setattr(browser_job, "AGENT_RUN_S", 0.5)

    async def agent(row, gate, client, tab, user_id, asked):
        client.handlers["Fetch.requestPaused"]({"requestId": "x1", "resourceType": "Fetch", "frameId": "f1",
                                                "request": {"method": "GET", "url": DOCS}}, "s1")
        await asyncio.sleep(5)
    monkeypatch.setattr(browser_job, "AGENT", agent)
    began = time.monotonic()
    asked = _fill("en")
    assert asked["needs_confirmation"] and "firestore.googleapis.com" in asked["summary"]
    assert time.monotonic() - began < 5 and shop.released == ["st1"]


def test_a_host_a_value_of_his_was_stopped_on_is_never_asked_about(shop, monkeypatch):
    _level("submit")

    async def agent(row, gate, client, tab, user_id, asked):
        gate.decide("POST", LISTEN, "XHR")
        gate.acted("type", "n@example.com")
        gate.decide("POST", STORE + "/Write/channel", "XHR", body="email=n@example.com")
        await asyncio.sleep(5)
    monkeypatch.setattr(browser_job, "AGENT", agent)
    out = _fill("en")
    assert out["ok"] is False and not out.get("needs_confirmation") and "firestore.googleapis.com" in out["reply"]


def test_another_account_never_sees_or_uses_the_hosts_he_trusted(shop, monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"browser": ["userA", "userB"]}')
    brain_db["sandy_users"].insert_one({"_id": "userB"})
    with active_user_profile_context(A):
        browser_sites.trust(SITE, ["firestore.googleapis.com"])
    with active_user_profile_context(B):
        browser_sites.set_level(SITE, "submit", hand=browser_sites.Hand({"role": "user", "user_id": B["chat_id"]}))
        with lang.using("en"):
            out = tools.execute("page_fill", dict(ARGS), TurnCtx(user_id="userB", thread_id="t1"))
        assert browser_sites.sites()[0]["trusted"] == []
    # His fill's calls to the store were blocked, and he is asked for himself.
    assert out["needs_confirmation"] and shop.calls == [False] and _trusted(B) == []
    assert _trusted() == ["firestore.googleapis.com"]


def test_a_yes_to_another_question_on_that_fill_never_trusts_a_host(shop):
    _level("submit")
    [held] = _fill("en")["ids"]
    out = _fill("en", confirmed_job=held.removeprefix(browser_job.TRUST_ID))
    assert out["ok"] is False and "isn't waiting" in out["reply"] and _trusted() == [] and shop.opened == [1]


def test_only_his_yes_to_the_question_keeps_a_host():
    """Read from the code: `trust` is reached from the yes of the fill's question alone."""
    app = Path(__file__).resolve().parent.parent / "cloud" / "app"
    reach = set()
    for path in app.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and node.attr == "trust":
                reach.add(path.relative_to(app).as_posix())
    assert reach == {"brain/tools_browser.py"}


# ── A script, a style or a font from a new site, blocked once she wrote ──

PICKER = "js.datepicker.net"


def _late_load(world, monkeypatch, kind="Script", url=f"https://{PICKER}/picker.js"):  # noqa: F811
    """The form's date picker loads from a site the page had not used, only once she has typed;
    the store it reads its prices from is a host he already trusts. Without the picker the agent
    gets nowhere."""
    world.calls = []

    async def agent(row, gate, client, tab, user_id, asked):
        client.handlers["Fetch.requestPaused"]({"requestId": "x1", "resourceType": "XHR", "frameId": "f1",
                                                "request": {"method": "GET", "url": DOCS}}, "s1")
        gate.acted("type", "Nabeel Alsultan")
        client.handlers["Fetch.requestPaused"]({"requestId": "x2", "resourceType": kind, "frameId": "f1",
                                                "request": {"method": "GET", "url": url}}, "s1")
        for _ in range(5):
            await asyncio.sleep(0)
        went = {p["requestId"] for p in client.of("Fetch.continueRequest")}
        world.calls.append(("x1" in went, "x2" in went))
        if "x2" not in went:
            return {"status": browser_store.DONE}
        asked.update(kind="click", target="t1", node=7, label="send")
        return {"status": browser_store.DONE}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    with active_user_profile_context(A):
        browser_sites.trust(SITE, ["firestore.googleapis.com"])


@pytest.mark.parametrize("language, words", [
    ("ar", ("بيحكي مع " + PICKER, f"تسمحلي أتعامل مع {PICKER} على forms.example.com بس")),
    ("en", ("talks to " + PICKER, f"let me work with {PICKER} for forms.example.com only"))])
def test_a_script_blocked_from_a_new_site_after_she_wrote_is_asked_about_and_his_yes_fills_again(
        world, monkeypatch, language, words):  # noqa: F811
    _late_load(world, monkeypatch)
    _level("submit")
    asked = _fill(language)
    assert asked["needs_confirmation"] and all(w in asked["summary"] for w in words)
    assert "firestore.googleapis.com" not in asked["summary"]
    # The trusted store went all along; only the picker was blocked.
    assert world.calls and all(call == (True, False) for call in world.calls)
    [held] = asked["ids"]
    again = _fill(language, confirmed_job=held)
    assert again["ok"]
    # Kept for that page's site alone, beside the store he trusted before.
    assert _trusted() == ["firestore.googleapis.com", PICKER]
    with active_user_profile_context(A):
        assert browser_sites.trusted("other-shop.example.net") == []
        row = browser_store.wait(again["job"], 5)
    assert row["status"] == browser_store.HELD and world.calls[-1] == (True, True)


@pytest.mark.parametrize("kind", ["Stylesheet", "Font"])
def test_a_style_or_a_font_blocked_from_a_new_site_after_she_wrote_is_asked_about_too(world, monkeypatch, kind):  # noqa: F811
    _late_load(world, monkeypatch, kind, f"https://{PICKER}/picker.{kind.lower()}")
    _level("submit")
    asked = _fill("en")
    assert asked["needs_confirmation"] and PICKER in asked["summary"]


@pytest.mark.parametrize("kind, url", [
    ("Image", f"https://{PICKER}/p.gif"),                       # an image is never asked about
    ("Media", f"https://{PICKER}/v.mp4"),
    ("Script", f"https://{PICKER}/picker.js?n=Nabeel+Alsultan")])  # his value in its address: a leak
def test_an_image_or_a_value_in_the_address_is_never_asked_about(world, monkeypatch, kind, url):  # noqa: F811
    _late_load(world, monkeypatch, kind, url)
    _level("submit")
    out = _fill("en")
    assert out["ok"] is False and not out.get("needs_confirmation") and PICKER not in _trusted()


def test_a_new_site_he_said_no_to_is_not_asked_about_again(world, monkeypatch):  # noqa: F811
    _late_load(world, monkeypatch)
    _level("submit")
    with active_user_profile_context(A):
        browser_sites.refuse(SITE, [PICKER])
    out = _fill("en")
    assert out["ok"] is False and not out.get("needs_confirmation") and PICKER in out["reply"]


@pytest.mark.parametrize("language, said, yes", [("ar", "عبّيلي هالنموذج " + URL, "اه"), ("en", "fill this form " + URL, "yes")])
def test_in_a_turn_a_new_site_blocked_after_she_wrote_is_asked_and_his_yes_keeps_it(world, monkeypatch, language, said, yes):  # noqa: F811
    _late_load(world, monkeypatch)
    _level("submit")
    with active_user_profile_context(A):
        first = loop.run_turn(said, user_id="userA", chat_id="userA",
                              complete=ScriptedModel(tools_reply(call("page_fill", **ARGS)), text_reply("...")))
        assert first["pending_state"] and PICKER in first["final_response"]
        loop.run_turn(yes, user_id="userA", chat_id="userA",
                      pending_state=first["pending_state"], complete=ScriptedModel(text_reply("ok")))
    assert _trusted() == ["firestore.googleapis.com", PICKER]
