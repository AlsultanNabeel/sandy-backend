"""A fill keeps one true state: what he pressed at the same moment stands (B5-10), its loops read
little (B5-11), his yes is for the form (B5-12) on every page (B5-13), and a session no one could
write down is closed (B5-15)."""
from __future__ import annotations

import asyncio

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from test_browser_fill import _fill, _level, world  # noqa: F401

from app.brain import browser_gate as G
from app.features import browser_ask, browser_job, browser_store
from app.integrations import steel_client
from app.utils.user_profiles import active_user_profile_context

URL = "https://forms.example.com/apply"


def _gate():
    gate = G.Gate("forms.example.com")
    gate.wrote = True
    gate.watch("Nabeel")
    gate.approve("s1", "f1")
    return gate


def _go(gate, method, kind, url=URL):
    return gate.decide(method, url, kind, session="s1", frame="f1", request="r1")


def test_a_scripts_check_before_the_form_does_not_take_his_yes():
    gate = _gate()
    assert _go(gate, "GET", "XHR", URL + "/check") == G.GO
    assert _go(gate, "POST", "Document") == G.GO
    assert _go(gate, "POST", "Document") != G.GO          # still one send only
    gate.shut()
    assert gate.sent == [("POST", URL)]


def test_a_form_a_script_sends_by_a_read_is_still_his_send():
    gate = _gate()
    assert _go(gate, "GET", "XHR", URL + "?name=Nabeel") == G.GO and len(gate.sent) == 1
    assert _go(gate, "POST", "Document") != G.GO
    gate = _gate()
    assert _go(gate, "GET", "Fetch", URL + "/go") == G.GO
    gate.shut()
    assert gate.sent == [("GET", URL + "/go")]            # may have been it: never «nothing went»


def test_the_second_page_of_an_order_asks_again():
    held = []
    gate = _gate()
    gate.on_hold = held.append
    gate.shut()
    for again in (gate.next_page, getattr(gate, "go_on", None)):
        gate.acted("keys")
        assert _go(gate, "POST", "Document") == G.HOLD
        gate.acted("keys")
        assert _go(gate, "POST", "Document") == G.BLOCK   # one question a page
        again()
    assert len(held) == 2


@pytest.fixture
def row(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        browser_store._coll().insert_one({"_id": "j1", "status": browser_store.RUNNING, "site": "forms.example.com",
                                        "shot": "x" * 1000})
        yield brain_db[browser_store.COLLECTION]


@pytest.mark.parametrize("level", ["submit", "fill"])
@pytest.mark.parametrize("pressed", [browser_store.STOPPED, browser_store.HANDED])
def test_what_he_pressed_as_her_question_came_stands(row, level, pressed):
    _level(level)
    row.update_one({"_id": "j1"}, {"$set": {"status": pressed, "his": True}})
    gate = G.Gate("forms.example.com")
    out = asyncio.run(browser_ask._hold({"_id": "j1", "site": "forms.example.com"}, gate, None, "s1",
                                        {"filled": [], "session": "s1"}, asyncio.Event(), "userA"))
    assert out["status"] == pressed
    now = row.find_one({"_id": "j1"})
    assert now["status"] == pressed and "summary" not in now


def test_the_loops_never_read_its_picture(row, monkeypatch):
    def whole(job_id):
        raise AssertionError("the whole row was read")
    for reads in (browser_store, browser_job, browser_ask):
        monkeypatch.setattr(reads, "get", whole)
    row.update_one({"_id": "j1"}, {"$set": {"status": browser_store.STOPPED}})

    async def loops():
        stopped = asyncio.Event()
        await browser_job._watching("j1", "userA", stopped)
        return stopped.is_set(), await browser_ask._answered("j1", "userA")
    assert asyncio.run(loops()) == (True, browser_store.STOPPED)


def test_a_session_that_could_not_be_written_down_is_closed(world, brain_db, monkeypatch):  # noqa: F811
    from pymongo.errors import PyMongoError
    _level("submit")
    real = type(browser_job_coll := brain_db[browser_store.COLLECTION]).update_one

    def broken(self, query, change, *a, **kw):
        if "steel_id" in (change.get("$set") or {}):
            raise PyMongoError("down")
        return real(self, query, change, *a, **kw)
    monkeypatch.setattr(type(browser_job_coll), "update_one", broken)
    out = _fill("en")
    assert not out["ok"] and not out.get("needs_confirmation")
    assert world.released == ["st1"] and browser_job_coll.count_documents({}) == 0
    with active_user_profile_context(A):                   # and its place is free
        for _ in range(8):
            with pytest.raises(steel_client.SteelError):
                browser_job.start({"url": URL, "goal": "x"}, user_id="userA", thread_id="t", language="en")
