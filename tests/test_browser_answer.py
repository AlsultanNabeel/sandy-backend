"""A search's answer as he reads it: a members' price named with the normal one beside it, an
item exactly at «above 8» never given as past it, no raw marks, no step called «button», and the
closing line in her own dialect."""
from types import SimpleNamespace as NS

from app.brain import lang
from app.features import browser_agent, browser_page, browser_store, browser_told, browser_view


def _row(result, goal="", lang_="ar"):
    return {"mode": browser_store.BROWSE, "status": browser_store.DONE, "site": "example.com",
            "result": result, "goal": goal, "lang": lang_}


def test_no_bold_marks_reach_the_screen():
    with lang.using(lang.AR):
        told = browser_told.told(_row("1. **فندق الريم**: ٩٥ يورو · *جديد*"))
    assert "*" not in told and "فندق الريم" in told and "جديد" in told


def test_an_item_exactly_at_above_8_is_said_to_be_at_it():
    body = "1. Hotel A: 8.0 rating · 95 EUR\n2. Hotel B: 8.6 rating · 120 EUR"
    with lang.using(lang.EN):
        told = browser_told.told(_row(body, goal="hotels rated above 8", lang_="en"))
        assert told.endswith(lang.say("browse_at_bound", n="1", bound="8")), told


def test_in_arabic_with_its_own_digits():
    with lang.using(lang.AR):
        told = browser_told.answer(_row("1. فندق: تقييم ٨ · ٩٥ يورو", goal="فنادق تقييمها فوق ٨"))
    assert "بالزبط" in told and "٨" in told.splitlines()[-1]


def test_nothing_is_added_when_every_item_is_past_the_bound():
    body = "1. A: 8.5 rating\n8. B: 9.1 rating"   # an item's own number is not a value
    assert browser_told.answer(_row(body, goal="rated more than 8")) == body


def test_nothing_is_added_without_a_bound():
    assert browser_told.answer(_row("1. A: 8.0 rating", goal="hotels in Rome")) == "1. A: 8.0 rating"


def test_the_search_asks_for_the_members_price_with_the_normal_one_and_no_marks():
    task = browser_agent._task(_row("", goal="cheap flights"))
    assert "members' price and give the normal price" in task
    assert "exactly at it is not past it" in task
    assert "**" not in task and "no bold" in task


def test_the_closing_line_is_in_her_dialect_not_formal_arabic():
    assert "spoken Palestinian Arabic, never formal Arabic" in browser_agent._task(_row("", goal="x"))
    assert "English" in browser_agent._task(_row("", goal="x", lang_="en"))


def test_a_step_is_never_called_by_its_tag():
    with lang.using(lang.AR):
        assert browser_view._did({"act": "click", "what": "button"}) == lang.say("log_click_bare")
        assert browser_view._did({"act": "click", "what": "احجز"}) == lang.say("log_click", what="احجز")
    assert browser_page._label(NS(attributes={}, tag_name="button")) == ""
    assert browser_page._label(NS(attributes={"aria-label": "Search"}, tag_name="button")) == "Search"


def test_a_price_in_thousands_is_not_the_bound_of_a_rating():
    """«8,000 EGP» was read as 8.0, so every hotel at that price was said to be rated exactly 8."""
    body = "1. A: rated 9.1, 8,000 EGP"
    assert browser_told.answer(_row(body, goal="hotels rated above 8")) == body
    with lang.using(lang.EN):
        at = browser_told.answer(_row("1. B: 1,500 EGP", goal="hotels over 1,500 EGP", lang_="en"))
        assert at.endswith(lang.say("browse_at_bound", n="1", bound="1,500"))
    date = "1. C: from 12.5.2027"
    assert browser_told.answer(_row(date, goal="above 12.5")) == date
