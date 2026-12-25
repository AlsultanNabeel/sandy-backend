"""What he can see of a browser job after it ends, behind «خليني أشوف»: why it ended, its steps
(what it did and on which page, never what it typed) and its last look at the page, never of a
password or card page (15 Dec 2026: a fill stopped and nothing showed what it had done)."""
from __future__ import annotations

import base64
from types import SimpleNamespace as NS

import pytest
from test_browser_fill import _fill, _h, _job, _last_job, _level, client, world  # noqa: F401
from brain_fakes import A, brain_db  # noqa: F401

from app.brain import browser_guard, lang
from app.brain.ctx import TurnCtx
from driver import agent as driven

from app.features import browser_job, browser_store, browser_view
from app.integrations import browser_cdp
from app.utils.user_profiles import active_user_profile_context

PICTURE = base64.b64encode(b"\xff\xd8 the page \xff\xd9").decode()


@pytest.fixture
def seen(world, monkeypatch):  # noqa: F811
    """The page can be photographed; and an agent that does a few steps and stops short."""
    connect, shots = browser_cdp.connect, []

    async def photographed(url):
        cdp = await connect(url)

        def take(params, session):
            shots.append(params)
            return {"data": PICTURE}
        cdp.answers["Page.captureScreenshot"] = take
        return cdp
    monkeypatch.setattr(browser_cdp, "connect", photographed)

    async def agent(row, gate, client, tab, user_id, asked):  # noqa: F811
        browser_view._logged(row["_id"], "click", "Add to cart", "https://forms.example.com/shop?sid=9")
        browser_view._logged(row["_id"], "type", "Quantity", "https://forms.example.com/shop")
        return {"status": browser_store.FAILED, "reason": "steps"}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    world.shots = shots
    return world


def _view(job):
    with active_user_profile_context(A):
        return browser_view.view(job)


@pytest.mark.parametrize("language, words, did", [("en", "25 steps", "Pressed «Add to cart»"),
                                                  ("ar", "٢٥", "كبست «Add to cart»")])
def test_an_ended_fill_shows_why_its_steps_and_its_last_look(seen, language, words, did):
    _level("submit")
    _fill(language)
    job = _last_job()
    shown = _view(job)
    assert shown["open"] is False and words in shown["ended"]
    with lang.using(language):
        opened = lang.say("log_open")
    assert [s["did"] for s in shown["steps"]][:2] == [opened, did]
    # Pages by host and path, never their query.
    assert [s["page"] for s in shown["steps"]][1:] == ["forms.example.com/shop", "forms.example.com/shop"]
    assert shown["shot"] is True and seen.shots[-1]["format"] == "jpeg"
    with active_user_profile_context(A):
        assert browser_view.shot(job) == base64.b64decode(PICTURE)


def test_the_last_look_comes_from_its_route_his_alone(seen, client, monkeypatch):  # noqa: F811
    _level("submit")
    _fill("en")
    job = _last_job()
    got = client.get(f"/api/browser/jobs/{job}/shot", headers=_h())
    assert got.status_code == 200 and got.mimetype == "image/jpeg" and got.data == base64.b64decode(PICTURE)
    assert "no-store" in got.headers["Cache-Control"]
    shown = client.get(f"/api/browser/jobs/{job}", headers=_h()).get_json()
    assert shown["shot"] and shown["ended"] and shown["steps"]
    monkeypatch.setenv("SANDY_FLAGS", '{"browser": ["userA", "userB"]}')
    assert client.get(f"/api/browser/jobs/{job}/shot", headers=_h("userB")).status_code == 404


def test_a_page_with_a_password_or_card_is_never_kept(seen, monkeypatch):
    _level("submit")
    monkeypatch.setattr(browser_guard, "forbidden", lambda snapshot: browser_guard.CARD)
    _fill("en")
    shown = _view(_last_job())
    assert shown["shot"] is False and seen.shots == []


def test_a_step_is_logged_by_what_it_did_never_what_it_typed():
    class Node(NS):
        def get_all_children_text(self, max_depth=2):
            return self.words

    class Act:
        def __init__(self, **kw):
            self.kw = kw

        def model_dump(self, exclude_unset=True):
            return self.kw
    state = NS(url="https://shop.example/checkout?card=1",
               dom_state=NS(selector_map={3: Node(words="Place order", attributes={}, tag_name="button"),
                                          4: Node(words="", attributes={"name": "email"}, tag_name="input")}))
    output = NS(action=[Act(click={"index": 3}), Act(input={"index": 4, "text": "n@example.com"}),
                        Act(navigate={"url": "https://shop.example/cart?x=1"}), Act(scroll={"down": True})])
    acts = driven.acts_of(state, output)
    assert acts == [("click", "Place order"), ("type", "email"), ("go", "shop.example/cart"), ("scroll", "")]
    assert "n@example.com" not in repr(acts)


def test_only_the_last_steps_are_kept(world, monkeypatch):  # noqa: F811
    from app.utils import ltm_crypto
    sealed = ltm_crypto.encrypt_field, ltm_crypto.decrypt_field
    monkeypatch.setattr(ltm_crypto, "encrypt_field", lambda v: "sealed:" + v[::-1])
    monkeypatch.setattr(ltm_crypto, "decrypt_field",
                        lambda v: v[len("sealed:"):][::-1] if str(v).startswith("sealed:") else sealed[1](v))
    with active_user_profile_context(A):
        browser_store._coll().insert_one({"_id": "j1", "site": "shop.example", "status": browser_store.FAILED,
                                        "reason": "loop", "thread_id": "t1"})
        for n in range(browser_view.LOG_STEPS + 5):
            browser_view._logged("j1", "click", f"b{n}", "https://shop.example/")
        steps = browser_view.view("j1")["steps"]
    assert len(steps) == browser_view.LOG_STEPS and "b34" in steps[-1]["did"] and "b4" not in steps[0]["did"]
    # Sealed on the row: each step goes through the row's sealing, never kept as plain words.
    with active_user_profile_context(A):
        kept = browser_store._coll().find_one({"_id": "j1"})["log"]
    assert all(k.startswith("sealed:") for k in kept) and "b34" not in repr(kept)


def test_a_failed_fill_still_has_the_button_under_its_reply(seen):
    _level("submit")
    with active_user_profile_context(A), lang.using("en"):
        from app.brain import tools
        ctx = TurnCtx(user_id="userA", thread_id="t1")
        out = tools.execute("page_fill", {"url": "https://forms.example.com/apply", "goal": "apply",
                                          "details": "Name: Nabeel"}, ctx)
    assert out["ok"] is False and ctx.artifacts["live"] == {"job": _last_job()}
