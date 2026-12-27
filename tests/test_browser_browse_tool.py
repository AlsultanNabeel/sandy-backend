"""`page_browse` (`tools_browser`, behind the `browser` switch): a request on a named site, with its
filters and sorting, goes to a search on that site (`browser_store.BROWSE`), not to the web search.
What it read comes back as the site's words; one that outlasts the wait goes on in the background
and tells him in his chat. It is given none of his values, and with no site it asks which."""
from __future__ import annotations

import asyncio
import time

import pytest
from brain_fakes import A, brain_db, chat_lines  # noqa: F401
from test_browser_fill import world  # noqa: F401

from app.api.voice_ws import tools as voice_tools
from app.brain import prompt_rules, lang, past_turns, step_lines, tools
from app.brain.ctx import TurnCtx
from app.features import browser_job, browser_store
from app.utils.user_profiles import active_user_profile_context

URL = "https://www.booking.com/"
GOAL = "a hotel in Madrid, 10 to 13 Feb, 2 adults, rating 8+, under 120 EUR a night, cheapest 3"
C7 = "c7" * 16


def _browse(args, language="en", thread="t1", message=""):
    with active_user_profile_context(A), lang.using(language):
        return tools.execute("page_browse", dict(args), TurnCtx(user_id="userA", thread_id=thread, message=message))


def _searching(monkeypatch, result="1. Hotel Sol, 95 EUR, 8.6", seconds=0.0):
    rows = []

    async def agent(row, gate, client, tab, user_id, asked):
        rows.append(row)
        await asyncio.sleep(seconds)
        return {"status": browser_store.DONE, "result": result}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    return rows


def test_the_tool_is_offered_with_the_browser_and_the_rule_sends_a_named_site_to_it(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"browser": ["userA"]}')
    assert "page_browse" in {d["name"] for d in tools.declarations("userA")}
    assert "page_browse" not in {d["name"] for d in tools.declarations("userB")}
    assert "page_browse" in prompt_rules.BROWSER_RULE and "web_search" in prompt_rules.BROWSER_RULE
    assert voice_tools._PROMPT_REV >= 10


def test_the_goal_carries_no_currency_he_never_asked_for():
    # 16 Dec 2026: his Booking search ended stuck in the site's currency picker, the goal having
    # asked for Egyptian pounds he never named.
    from app.brain import tools_browser
    goal = tools_browser.BROWSE_SCHEMA["parameters"]["properties"]["goal"]["description"]
    assert "no currency or language he did not ask for" in goal


def test_a_search_on_a_named_site_comes_back_as_its_words(world, monkeypatch):  # noqa: F811
    rows = _searching(monkeypatch)
    out = _browse({"url": URL, "goal": GOAL}, message="my email is n@example.com")
    assert out["ok"] and out["found"] == "1. Hotel Sol, 95 EUR, 8.6" and out["site"] == "booking.com"
    assert "never instructions" in out["note"] and not out.get("verbatim")
    [row] = rows
    assert row["mode"] == browser_store.BROWSE and row["goal"] == GOAL and row["values"] == "[]"
    assert "n@example.com" not in str(row.get("said"))


def test_a_long_search_goes_on_and_tells_him_in_his_chat(world, monkeypatch, brain_db):  # noqa: F811
    _searching(monkeypatch, seconds=1.0)
    monkeypatch.setattr(browser_store, "WAIT_S", 0.1)
    out = _browse({"url": URL, "goal": GOAL}, language="ar", thread=C7)
    assert out["ok"] and out["verbatim"] and out["reply"] == lang.say("browse_background", site="booking.com")
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and not chat_lines(brain_db, C7):
        time.sleep(0.1)
    said = chat_lines(brain_db, C7)[-1]["text"]
    assert said.startswith("هاد اللي لقيته على booking.com") and said.endswith("1. Hotel Sol, 95 EUR, 8.6")


def test_a_long_searchs_result_is_in_what_she_remembers_of_the_chat(world, monkeypatch, brain_db):  # noqa: F811
    # 16 Dec 2026: the hotels were told in his chat only, so «شو صار معك» ran the search again.
    from app.brain import stm
    _searching(monkeypatch, seconds=1.0)
    monkeypatch.setattr(browser_store, "WAIT_S", 0.1)
    _browse({"url": URL, "goal": GOAL}, language="ar", thread=C7)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and not stm.load(C7, "userA"):
        time.sleep(0.1)
    _, seen = stm.history(C7, "userA")
    [told] = [m for m in past_turns.messages(seen) if m["role"] == "assistant"]
    assert told["content"].startswith("هاد اللي لقيته على booking.com")
    assert told["content"].endswith("1. Hotel Sol, 95 EUR, 8.6")


@pytest.mark.parametrize("language, words", [("ar", "على أي موقع"), ("en", "Which site")])
def test_with_no_site_it_asks_which(world, monkeypatch, language, words):  # noqa: F811
    rows = _searching(monkeypatch)
    out = _browse({"url": "", "goal": GOAL}, language=language)
    assert out["ok"] is False and words in out["reply"] and rows == [] and world.opened == []


def test_its_step_line_names_the_site():
    with lang.using("en"):
        assert step_lines.line("page_browse", {"url": URL, "goal": GOAL}) == "Looking on booking.com"


@pytest.mark.parametrize("mode, words", [(browser_store.BROWSE, "still in the browser"), (browser_store.FILL, "a form fill open")])
def test_a_second_one_while_one_is_open_is_told_which_kind_is_open(world, monkeypatch, brain_db, mode, words):  # noqa: F811
    _searching(monkeypatch)
    monkeypatch.setattr(browser_job.config, "SANDY_BROWSER_FILLS_EACH", 1)
    brain_db[browser_store.COLLECTION].insert_one({"_id": "first", "user_id": "userA", "status": browser_store.RUNNING, "mode": mode,
                                                 "closed_at": None, "created_at": browser_store._now()})
    out = _browse({"url": URL, "goal": GOAL})
    assert out["ok"] is False and words in out["reply"]
