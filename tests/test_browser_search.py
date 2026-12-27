"""A search on a site (`features/browser_job` BROWSE): the fill's agent, session and gate, asked to
find what he wants there and read it back. It types the words of his request, never a value of
his; it clicks and searches without his yes, but never what would book, pay or sign him in; it
never uses his sign-in to the site; and it ends with what it read, told as the site's words."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from cdp_fake import FakeCDP
from test_browser_fill import world  # noqa: F401

from app.brain import browser_gate, lang
from app.features import browser_agent, browser_ask, browser_job, browser_page, browser_store
from app.features import browser_told
from app.integrations import browser_cdp, steel_client
from app.utils.user_profiles import active_user_profile_context

SITE = "www.booking.com"
GOAL = "a hotel in Madrid, 10 to 13 Feb, 2 adults, rating 8+, under 120 EUR a night, cheapest 3"


def _agent(monkeypatch, result="", commits=False, sends="send"):
    """The agent of a search as `_agent` builds it, browser-use itself recorded: what it was asked
    (``built``), what it really did (``done``), and a way to run one of its actions."""
    import browser_use
    from browser_use.tools.service import Tools
    built, done = {}, []

    class Session:
        def __init__(self, **kw):
            self.event_bus = NS(on=lambda kind, fn: None)

        async def stop(self):
            pass

    class Agent:
        def __init__(self, **kw):
            built.update(kw)

        async def run(self, max_steps):
            return NS(final_result=lambda: result)

    async def act(self, action, browser_session, *a, **kw):
        done.append(action.model_dump(exclude_unset=True))
        return "done by browser-use"
    monkeypatch.setattr(browser_use, "Agent", Agent)
    monkeypatch.setattr(browser_use, "BrowserSession", Session)
    monkeypatch.setattr(Tools, "act", act)
    monkeypatch.setattr(steel_client.config, "STEEL_API_KEY", "k")

    def called(params, session):
        js = params["functionDeclaration"]
        if js == browser_page._FIELD_JS:
            return {"result": {"value": {"label": "Where are you going?", "type": "text", "tag": "input"}}}
        if js in (browser_page._COMMITS_JS, getattr(browser_page, "_KEY_COMMITS_JS", None)):
            return {"result": {"value": commits}}
        return {"result": {"value": sends}}
    client = FakeCDP({"DOM.resolveNode": {"object": {"objectId": "o7"}}, "Runtime.callFunctionOn": called,
                      "DOM.describeNode": {"node": {"backendNodeId": 8, "nodeName": "BUTTON", "attributes": []}},
                      "Runtime.evaluate": {"result": {"objectId": "o8", "value": json.dumps(
                          {"fields": [], "frames": [], "marks": []})}}})
    gate = browser_gate.Gate(SITE)
    gate.browsing = True
    gate.sessions["t1"] = "s1"
    asked = {}
    row = {"_id": "j1", "site": SITE, "steel_id": "st1", "goal": GOAL, "args": {}, "values": "[]",
           "mode": browser_store.BROWSE, "lang": "ar"}
    out = asyncio.run(browser_agent._agent(row, gate, client, "s1", "userA", asked))
    page = NS(agent_focus_target_id="t1")

    async def element(index):
        return NS(target_id="t1", backend_node_id=7, attributes={"name": "go"}, tag_name="button")
    page.get_element_by_index = element

    def run(**action):
        return asyncio.run(built["tools"].act(NS(model_dump=lambda exclude_unset: action), page))
    return NS(out=out, built=built, done=done, asked=asked, run=run)


def test_a_search_is_asked_to_find_not_to_fill_and_in_his_language(monkeypatch):
    a = _agent(monkeypatch, result="Hotel A, 95 EUR")
    assert a.built["task"].startswith("Find this for the user on this site: " + GOAL)
    assert "Never book, reserve, buy, pay" in a.built["task"] and "in spoken Palestinian Arabic" in a.built["task"]
    assert "Fill the form" not in a.built["task"]


def test_a_search_keeps_the_sites_currency_and_closes_its_pickers():
    # 16 Dec 2026, Booking: the agent opened the currency picker, clicked USD twice and the
    # search ended there with no hotel. Prices are read in the currency the page shows.
    task = browser_agent._task({"mode": browser_store.BROWSE, "goal": GOAL, "lang": "ar"})
    assert "Keep the site's currency, language and country as they are unless the request names one" in task
    assert "picker that opens: close it and go on" in task


def test_a_search_answers_one_item_a_line_and_reads_what_the_list_hides():
    # 16 Dec 2026, Booking: each hotel came back as a number with points under it, which his
    # phone numbered 1 every time, and some details read «not clearly shown in the visible part».
    task = browser_agent._task({"mode": browser_store.BROWSE, "goal": GOAL, "lang": "en"})
    assert "a numbered list, one item a line, its name then its details" in task
    assert "Never put points under an item" in task
    assert "open that item's page on this site, or scroll and read the whole page" in task
    assert "Leave out a detail you still could not read" in task


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_search_adds_no_line_after_a_right_answer_and_never_calls_him_names(language):
    # 27 Dec 2026: «ما لقيت تفاصيل ناقصة، كل الأسعار واضحة وما في أسعار خاصة للأعضاء» under a
    # right answer, and «يا زلمة» at the head of a failure with «جرب من جهاز تاني».
    task = browser_agent._task({"mode": browser_store.BROWSE, "goal": GOAL, "lang": language})
    assert "otherwise nothing after the answer" in task and "one plain sentence" in task
    assert "success false" in task and "no way of addressing him, no advice" in task


def test_a_search_ends_with_what_it_read_and_no_link(monkeypatch):
    a = _agent(monkeypatch, result="1. Hotel Sol, 95 EUR, 8.6 https://www.booking.com/hotel/x.html\n"
                                   "2. [Hostal Centro](https://evil.example/x), 99 EUR, 8.2")
    assert a.out == {"status": browser_store.DONE,
                     "result": "1. Hotel Sol, 95 EUR, 8.6 \n2. Hostal Centro, 99 EUR, 8.2"}


def test_a_search_that_read_nothing_ends_unfinished(monkeypatch):
    assert _agent(monkeypatch, result="").out == {"status": browser_store.FAILED, "reason": "unfinished"}


def test_a_search_clicks_its_search_button_without_asking_him(monkeypatch):
    a = _agent(monkeypatch, sends="send")
    out = a.run(click={"index": 3})
    assert out == "done by browser-use" and a.done == [{"click": {"index": 3}}] and a.asked == {}


def test_a_search_never_clicks_what_would_commit_him(monkeypatch):
    a = _agent(monkeypatch, commits=True)
    out = a.run(click={"index": 3})
    assert out.error == browser_agent.COMMIT_ERROR and a.done == [] and a.asked == {}


def test_a_click_a_search_never_makes_sends_it_on_without_it_not_to_its_end():
    # Jumia, live on 20 Dec 2026: the only button of its cookie banner is «Accept cookies», and a
    # newsletter pop-up asks to «Subscribe». Told to finish at that click, a search ended with
    # nothing read, though the results stood under the banner.
    assert "Finish with what you have read so far" not in browser_agent.COMMIT_ERROR
    assert "close it or leave it and go on" in browser_agent.COMMIT_ERROR
    task = browser_agent._task({"mode": browser_store.BROWSE, "goal": GOAL, "lang": "en"})
    assert "A banner or pop-up with no such choice: leave it and go on" in task


@pytest.mark.parametrize("text", ["Madrid", "Puerta del Sol", "2026-02-10", "10/02/2026"])
def test_a_search_types_the_words_of_his_request(monkeypatch, text):
    a = _agent(monkeypatch, sends="")
    assert a.run(input={"index": 2, "text": text}) == "done by browser-use"


@pytest.mark.parametrize("text", ["n@example.com", "+20 100 123 4567", "4111 1111 1111 1111"])
def test_a_search_never_types_what_looks_like_his(monkeypatch, text):
    a = _agent(monkeypatch, sends="")
    out = a.run(input={"index": 2, "text": text})
    assert out.error == browser_agent.TYPE_ERROR and a.done == []


def test_on_a_search_the_sites_own_requests_go_and_nothing_is_held():
    gate = browser_gate.Gate(SITE)
    gate.browsing = True
    held = []
    gate.on_hold = held.append
    gate.acted("type", "Madrid", target="t1", node=3)
    gate.acted("click", target="t1", node=7)
    assert gate.decide("GET", "https://www.booking.com/searchresults.html?ss=Madrid", "Document") == browser_gate.GO
    assert gate.decide("POST", "https://www.booking.com/dml/graphql", "Fetch") == browser_gate.GO
    # Another site: what sends is still failed, and what it typed is not his to leak.
    assert gate.decide("POST", "https://tracker.example/c?q=Madrid", "XHR") == browser_gate.BLOCK
    assert held == [] and gate.breach is None and gate.typed == set()


def test_a_fill_still_holds_what_a_click_sends():
    gate = browser_gate.Gate(SITE)
    gate.acted("type", "Nabeel", target="t1", node=3)
    gate.acted("click", target="t1", node=7)
    assert gate.decide("GET", "https://www.booking.com/next?name=Nabeel", "Document", request="r1") == browser_gate.HOLD


_RUN_COMMITS = """
const f = eval("(" + %s + ")");
const cases = %s;
console.log(JSON.stringify(cases.map((c) => f.call({nodeType: 1, innerText: c.text || "", value: "",
  getAttribute: (k) => (c.attrs || {})[k] || null, closest() { return this; }}))));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="no node to run the page's script")
def test_what_would_commit_him_is_known_by_its_words_or_where_it_leads():
    cases = [
        ({"text": "I'll reserve"}, True), ({"text": "Reserve"}, True), ({"text": "Book now"}, True),
        ({"text": "Sign in"}, True), ({"text": "احجز الآن"}, True), ({"text": "ادفع"}, True),
        ({"text": "Accept"}, True), ({"text": "", "attrs": {"href": "https://account.booking.com/sign-in"}}, True),
        ({"text": "Search"}, False), ({"text": "Booking.com"}, False), ({"text": "Check-out date"}, False),
        ({"text": "See availability"}, False), ({"text": "Price (lowest first)"}, False),
        ({"text": "Decline"}, False), ({"text": "ابحث"}, False),
        # Booking in Arabic names its dates «تسجيل الوصول» and «تسجيل المغادرة» (check-in, check-out):
        # a date, never a sign-up, while «تسجيل الدخول» (sign in) stays one.
        ({"text": "تاريخ تسجيل الوصول"}, False), ({"text": "تسجيل المغادرة"}, False),
        ({"text": "الجمعة، 8 يناير 2027، تاريخ تسجيل الوصول"}, False),
        ({"text": "تسجيل الدخول"}, True), ({"text": "تسجيل"}, True),
        # A whole card, its words long: judged by where it leads alone.
        ({"text": "Hotel Sol Madrid Centro 8.6 Very good 0.3 km from Puerta del Sol Pay at the property "
                  "No prepayment needed EUR 285", "attrs": {"href": "/hotel/es/sol.html"}}, False),
    ]
    out = subprocess.run(["node", "-e", _RUN_COMMITS % (json.dumps(browser_page._COMMITS_JS),
                                                        json.dumps([c for c, _ in cases]))],
                         capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [want for _, want in cases]


@pytest.mark.parametrize("language, words", [("ar", "هاد اللي لقيته على"), ("en", "Here's what I found on")])
def test_what_a_search_read_is_told_as_the_sites_words(language, words):
    row = {"status": browser_store.DONE, "site": SITE, "mode": browser_store.BROWSE, "result": "Hotel Sol, 95 EUR"}
    with lang.using(language):
        said = browser_told.told(row)
    assert words in said and said.endswith("Hotel Sol, 95 EUR")


def test_a_search_that_found_nothing_is_said_as_a_search():
    # Its other ends, each with its exact reason: test_browser_stop_reason.
    row = {"status": browser_store.FAILED, "reason": "unfinished", "site": SITE, "mode": browser_store.BROWSE}
    with lang.using("en"):
        assert browser_told.told(row) == lang.say("browse_none", site=SITE)


def _wait(job, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with active_user_profile_context(A):
            row = browser_store.get(job)
        if row and row.get("status") not in browser_store.OPEN:
            return row
        time.sleep(0.1)
    raise AssertionError("the search did not end")


def test_a_search_runs_under_the_gate_without_his_sign_in_or_his_values(world, monkeypatch):  # noqa: F811
    seen, states = {}, []

    async def agent(row, gate, client, tab, user_id, asked):
        seen.update(browsing=gate.browsing, mode=row.get("mode"), values=row.get("values"))
        return {"status": browser_store.DONE, "result": "Hotel Sol, 95 EUR"}

    async def apply_state(client, tab, state):
        states.append(state)
    monkeypatch.setattr(browser_job, "AGENT", agent)
    monkeypatch.setattr(browser_job, "FAST", lambda *a: (_ for _ in ()).throw(AssertionError("no fast fill")))
    monkeypatch.setattr(browser_cdp, "apply_state", apply_state)
    with active_user_profile_context(A):
        job = browser_job.start({"url": "https://forms.example.com/", "goal": GOAL}, user_id="userA",
                                thread_id="t1", language="en", said=["my email is n@example.com"],
                                name="Nabeel", mode=browser_store.BROWSE)
    row = _wait(job)
    assert seen == {"browsing": True, "mode": browser_store.BROWSE, "values": "[]"} and states == []
    assert row["status"] == browser_store.DONE and row["result"] == "Hotel Sol, 95 EUR"
    assert world.released


@pytest.mark.parametrize("reason", ["socket", "uncovered", "leak"])
def test_a_search_the_gate_stopped_says_why_names_the_host_and_offers_another_try(reason):
    # Jumia, 16 Dec 2026: «it wanted to send your details to another site», with no site named,
    # left him asking who and saying yes to nothing.
    row = {"status": browser_store.FAILED, "reason": reason, "host": "chat.other.net", "site": SITE,
           "mode": browser_store.BROWSE}
    with lang.using("en"):
        said = browser_told.told(row)
    assert "chat.other.net" in said and "Nothing of yours went" in said and said.endswith("?")
    assert "tried to send your details" not in said
    with lang.using("ar"):
        assert "chat.other.net" in browser_told.told(row)


def test_a_search_the_gate_stopped_with_no_host_still_reads_whole():
    row = {"status": browser_store.FAILED, "reason": "socket", "site": SITE, "mode": browser_store.BROWSE}
    with lang.using("en"):
        said = browser_told.told(row)
    assert "another site" in said and "{" not in said


@pytest.mark.parametrize("reason, words", [("leak", "something you'd given me"), ("socket", "connection"),
                                           ("uncovered", "part of the page")])
def test_a_fill_the_gate_stopped_names_the_host_and_its_own_reason(reason, words):
    row = {"status": browser_store.FAILED, "reason": reason, "host": "ads.other.net", "site": SITE}
    with lang.using("en"):
        said = browser_told.told(row)
    assert "ads.other.net" in said and words in said


def test_the_gates_stop_keeps_its_host_on_the_job():
    from app.brain import browser_gate
    gate = browser_gate.Gate(SITE)
    gate.stop("socket", "chat.other.net")
    assert browser_ask._breach(gate) == {"status": browser_store.FAILED, "reason": "socket", "host": "chat.other.net"}
    gate = browser_gate.Gate(SITE)
    gate.stop("uncovered")
    assert browser_ask._breach(gate) == {"status": browser_store.FAILED, "reason": "uncovered"}


@pytest.mark.parametrize("keys", ["Enter", "Return", "Space", "Control+Enter"])
def test_a_key_on_a_button_that_would_commit_him_is_not_pressed(monkeypatch, keys):
    a = _agent(monkeypatch, commits=True)
    assert a.run(send_keys={"keys": keys}).error == browser_agent.COMMIT_ERROR and a.done == []
    a = _agent(monkeypatch, commits=False)
    assert a.run(send_keys={"keys": keys}) == "done by browser-use" and len(a.done) == 1


@pytest.mark.parametrize("keys, pressed", [
    ("Tab", True), ("Escape", True), ("PageDown", True), ("Control+a", True), ("F5", True), ("shift+Tab", True),
    ("secret street 12", False), ("a", False), ("Shift+a", False), ("مرحبا", False), ("x+y", False), ("", False)])
def test_keys_never_type_words(monkeypatch, keys, pressed):
    a = _agent(monkeypatch)
    out = a.run(send_keys={"keys": keys})
    assert (a.done != []) is pressed and (pressed or out.error == browser_agent.KEYS_ERROR)


_RUN_KEY = """
const f = eval("(" + %s + ")");
const el = (c, form) => ({nodeType: 1, innerText: c.text || "", value: c.value || "", form,
  getAttribute: () => null, closest() { return this; }, matches: () => !!c.field});
const cases = %s;
console.log(JSON.stringify(cases.map((c) => f.call(el(c, c.send && {querySelector: () => el({text: c.send})})))));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="no node to run the page's script")
def test_enter_in_a_field_is_judged_by_its_forms_own_button_and_not_by_his_words():
    cases = [({"field": True, "value": "book a hotel", "send": "Search"}, False),
             ({"field": True, "value": "Madrid", "send": "Subscribe"}, True),
             ({"field": True, "value": "book"}, False), ({"text": "Book now"}, True), ({"text": "Search"}, False)]
    out = subprocess.run(["node", "-e", _RUN_KEY % (json.dumps(browser_page._KEY_COMMITS_JS),
                                                    json.dumps([c for c, _ in cases]))],
                         capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [want for _, want in cases]
