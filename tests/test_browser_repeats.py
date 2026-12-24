"""The same element clicked again and again with nothing changed (his shop, 11 Dec 2026: the agent
clicked InstaPay's «نسخ» for minutes): refused from the third, the fill stopped at the fifth."""
from __future__ import annotations

from app.brain import lang
from app.features import browser_agent, browser_store
from app.features import browser_told


def test_twice_is_let_through_then_refused_then_stopped():
    seen = browser_agent.Repeats()
    page = [{"field": "qty", "value": "1"}]
    said = [seen.click(7, page) for _ in range(browser_agent.REPEAT_STOP)]
    assert said == ["ok", "ok", "refuse", "refuse", "stop"]


def test_a_click_that_changes_the_page_is_never_a_repeat():
    seen = browser_agent.Repeats()
    said = [seen.click(7, [{"field": "qty", "value": str(n)}]) for n in range(8)]
    assert set(said) == {"ok"}


def test_another_element_counts_on_its_own():
    seen = browser_agent.Repeats()
    for _ in range(2):
        seen.click(7, [])
    assert seen.click(8, []) == "ok"


def test_the_stop_is_told_in_both_languages():
    row = {"status": browser_store.FAILED, "reason": "loop", "site": "shop.example"}
    for language in (lang.AR, lang.EN):
        with lang.using(language):
            line = browser_told.told(row)
            assert "shop.example" in line and line != lang.say("fill_failed", site="shop.example", reason="loop")
