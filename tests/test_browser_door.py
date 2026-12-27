"""A site that did not open for her browser (`features/browser_door.py`): a refusal, a robot check
and an empty page are each said plainly, in both languages, and nothing is tried to get around it.

27 Dec 2026: mostaql.com answered 403 and amazon.eg a robot check, with our gate and without it, and
he was told «هاد اللي لقيته… زي ما مكتوب عالموقع» above a page that was empty."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from test_browser_fill import _fill, _job, _last_job, _level, world  # noqa: F401

from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.features import browser_door as door
from app.features import browser_job, browser_store, browser_told

PAGE = {"status": 200, "words": 4000, "drawn": 80, "robot": False}


@pytest.mark.parametrize("look, why", [
    (PAGE, None),
    ({"status": 403, "words": 40, "drawn": 0, "robot": False}, door.REFUSED),
    ({"status": 403, "words": 5000, "drawn": 90, "robot": False}, None),          # a page all the same
    ({"status": 202, "words": 0, "drawn": 0, "robot": True}, door.ROBOT),
    ({"status": 403, "words": 80, "drawn": 1, "robot": True}, door.ROBOT),
    ({**PAGE, "robot": True}, None),                                             # a shop that carries its script
    ({"status": 200, "words": 0, "drawn": 0, "robot": False}, door.BLANK),
    ({"status": 200, "words": 0, "drawn": 3, "robot": False}, None),              # pictures alone
    ({"status": 0, "words": 300, "drawn": 5, "robot": False}, None),
    (True, None), (None, None)])
def test_what_a_page_shows_says_whether_it_opened(look, why):
    assert door.shut(look) == why


def _looks(world, *looks):  # noqa: F811
    """The pages' looks, one a time asked, the last from then on."""
    from app.integrations import browser_cdp
    left, connect = list(looks), browser_cdp.connect

    async def connected(url):
        client = await connect(url)
        base = client.answers["Runtime.evaluate"]
        client.answers["Runtime.evaluate"] = lambda p, s: (
            {"result": {"value": left.pop(0) if len(left) > 1 else left[0]}} if p["expression"] == door.LOOK_JS else base(p, s))
        return client
    browser_cdp.connect = connected


@pytest.fixture
def looks(world, monkeypatch):  # noqa: F811
    from app.integrations import browser_cdp
    monkeypatch.setattr(browser_cdp, "connect", browser_cdp.connect)      # put back after
    monkeypatch.setattr(door, "DRAW_S", 0.6)
    return lambda *pages: _looks(world, *pages)


@pytest.mark.parametrize("language, words", [("ar", "رفض يفتح لمتصفحي"), ("en", "refused to open for my browser")])
def test_a_fill_on_a_site_that_refuses_ends_saying_so(world, looks, language, words):  # noqa: F811
    _level("submit")
    looks({"status": 403, "words": 9, "drawn": 0, "robot": False})
    out = _fill(language)
    assert out["ok"] is False and words in out["reply"] and not out.get("needs_confirmation")
    assert _job(_last_job())["reason"] == door.REFUSED and world.released == ["st1"]


def test_a_page_still_being_drawn_is_waited_for(world, looks):  # noqa: F811
    _level("submit")
    looks({"status": 200, "words": 0, "drawn": 0, "robot": False}, PAGE)
    assert _fill("en").get("needs_confirmation")


def _browse(language):
    from app.utils.user_profiles import active_user_profile_context
    with active_user_profile_context(A), lang.using(language):
        ctx = TurnCtx(user_id="userA", thread_id="t1", message="https://shop.example.com cheapest lamp")
        return tools.execute("page_browse", {"url": "https://shop.example.com", "goal": "cheapest lamp"}, ctx)


@pytest.mark.parametrize("language, words", [("ar", "ما لقيت اللي طلبته على"), ("en", "I didn't find what you asked for")])
def test_a_search_that_found_nothing_is_never_told_as_what_it_found(world, looks, monkeypatch, language, words):  # noqa: F811
    async def agent(row, *args):
        return {"status": browser_store.FAILED, "reason": "not_found", "why": "the shop has no lamps"}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    looks(PAGE)
    out = _browse(language)
    assert out["ok"] is False and words in out["reply"] and "the shop has no lamps" in out["reply"]
    assert "هاد اللي لقيته" not in out["reply"] and "Here's what I found" not in out["reply"]


def test_a_search_that_ends_on_a_refusal_says_the_refusal(world, looks, monkeypatch):  # noqa: F811
    async def agent(row, *args):
        return {"status": browser_store.FAILED, "reason": "not_found", "why": "nothing there"}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    looks(PAGE, {"status": 202, "words": 0, "drawn": 0, "robot": True})
    out = _browse("en")
    assert out["ok"] is False and "isn't a robot" in out["reply"]


@pytest.mark.parametrize("reason", door.WHY)
@pytest.mark.parametrize("mode", [browser_store.BROWSE, browser_store.FILL])
def test_each_end_is_said_in_two_short_sentences_at_most_and_offers_one_thing(reason, mode):
    for language in ("ar", "en"):
        with lang.using(language):
            said = browser_told.told({"status": browser_store.FAILED, "reason": reason, "site": "x.example", "mode": mode})
        assert "x.example" in said and reason not in said and len(said) < 190, said
