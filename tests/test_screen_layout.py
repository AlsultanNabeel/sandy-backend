"""How he arranges the app's screens (`features/screen_layout.py`), from the app's editor
(`/api/layout/<screen>`) and from talk (`brain/tools_layout.py`), on the chat, the app's call and
the robot's call alike.

His words, 20 Dec 2026: any device or any feature wherever he wants, the main screen first, and
every feature from every place. Before it «اليوم» and Home control were fixed in code.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, B, brain_db, on_node  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import device_store, screen_layout as SL
from app.utils.user_profiles import active_user_profile_context

TODAY = [f"section:{s}" for s in SL.SECTIONS["today"]]


@pytest.fixture()
def home(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    brain_db["sandy_users"].insert_many([{"_id": "userA"}, {"_id": "userB"}])
    with active_user_profile_context(A):
        device_store.add_device("fan", "المروحة", "ir", on_node("fan"), room="الصالة")
        device_store.add_device("lamp", "ضو الصالة", "dimmer", on_node("lamp"), room="الصالة")
    return brain_db


def _run(user=A, **args):
    with active_user_profile_context(user):
        return tools.execute("screen_layout", args, TurnCtx(user_id=user["chat_id"], message="x"))


def _get(user=A, screen="today"):
    with active_user_profile_context(user):
        return SL.get(user["chat_id"], screen)


# ── The store ───────────────────────────────────────────────────────────────

def test_an_untouched_screen_is_its_own_order(home):
    layout = _get()
    assert layout["items"] == TODAY and layout["hidden"] == [] and layout["arranged"] is False
    assert _get(screen="home")["items"] == [f"section:{s}" for s in SL.SECTIONS["home"]]


def test_a_device_and_a_feature_go_where_he_puts_them(home):
    with active_user_profile_context(A):
        SL.add("userA", "today", "device:fan", index=0)
        SL.add("userA", "today", "feature:focus", after="device:fan")
    assert _get()["items"][:3] == ["device:fan", "feature:focus", "section:sandy_line"]


def test_a_section_taken_off_stays_off_and_one_never_placed_still_shows(home):
    with active_user_profile_context(A):
        SL.save("userA", "today", ["section:habits", "feature:weather"])
        layout = SL.get("userA", "today")
    assert layout["items"] == ["section:habits", "feature:weather"]
    assert "section:up_next" in layout["hidden"]
    # A section a newer app adds shows until he takes it off.
    home["sandy_users"].update_one({"_id": "userA"}, {"$pull": {"layouts.today.hidden": "section:spent"}})
    assert _get()["items"][-1] == "section:spent"


def test_a_device_he_deleted_and_an_unknown_item_leave_the_screen(home):
    with active_user_profile_context(A):
        SL.save("userA", "today", ["device:fan", "feature:nope", "device:ghost", "section:nope", "device:fan"])
        assert SL.get("userA", "today")["items"][0] == "device:fan"
        device_store.delete_device("fan")
        assert "device:fan" not in SL.get("userA", "today")["items"]


def test_an_item_the_screen_cannot_show_is_refused(home):
    with active_user_profile_context(A), pytest.raises(ValueError):
        SL.add("userA", "home", "section:habits")


def test_the_phone_is_told_the_screen_changed(home, monkeypatch):
    told = []
    monkeypatch.setattr("app.services.schedule_sync.changed", told.append)
    with active_user_profile_context(A):
        SL.add("userA", "today", "feature:robot")
        SL.reset("userA", "today")
    assert told == ["layout", "layout"]


# ── From talk ───────────────────────────────────────────────────────────────

def test_offered_in_the_chat_and_on_the_call():
    assert "screen_layout" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "screen_layout" in {d["name"] for d in tools.declarations("u1")}


def test_put_the_fan_on_top_of_the_main_screen_by_its_name(home):
    r = _run(action="add", device="المروحة", place="top")
    assert r["ok"] and r["changed"] == "device:fan" and r["items"][0] == "device:fan"


def test_move_a_feature_before_a_section_and_take_a_section_off(home):
    _run(action="add", feature="weather")
    r = _run(action="move", feature="weather", before="habits")
    assert r["items"].index("feature:weather") == r["items"].index("section:habits") - 1
    r = _run(action="remove", section="habits")
    assert "section:habits" not in r["items"] and "section:habits" in r["can_add"]


def test_home_screen_and_reset(home):
    r = _run(action="add", screen="home", feature="focus", position=1)
    assert r["items"][0] == "feature:focus"
    r = _run(action="reset", screen="home")
    assert r["items"] == [f"section:{s}" for s in SL.SECTIONS["home"]] and r["reply"]


def test_what_is_not_there_is_refused_with_her_words(home):
    r = _run(action="add", device="الغسالة")
    assert not r["ok"] and r["error"] == "not_found" and r["reply"]
    r = _run(action="remove", feature="photos")
    assert not r["ok"] and r["error"] == "not_on_screen" and r["reply"]
    r = _run(action="add")
    assert not r["ok"] and r["error"] == "nothing_named"


def test_one_account_never_changes_anothers(home):
    _run(A, action="remove", section="habits")
    assert "section:habits" in _get(B)["items"]
    # B has no fan: A's device is not B's to place.
    assert _run(B, action="add", device="fan")["error"] == "not_found"


# ── The app's editor ────────────────────────────────────────────────────────

def _h(uid="userA"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


@pytest.fixture()
def c(home):
    from app.api.server import create_app
    return create_app(mongo_db=home).test_client()


def test_the_editor_saves_reads_and_resets_the_screen(c):
    assert c.get("/api/layout/today", headers=_h()).get_json()["items"] == TODAY
    r = c.post("/api/layout/today", json={"items": ["device:fan", "section:up_next"]}, headers=_h())
    assert r.status_code == 200 and r.get_json()["items"] == ["device:fan", "section:up_next"]
    assert c.get("/api/layout/today", headers=_h()).get_json()["arranged"] is True
    assert c.delete("/api/layout/today", headers=_h()).get_json()["items"] == TODAY


def test_the_editor_refuses_a_bad_body_and_an_unknown_screen(c):
    assert c.post("/api/layout/today", json={"items": "x"}, headers=_h()).status_code == 400
    assert c.get("/api/layout/settings", headers=_h()).status_code == 404


def test_another_accounts_device_never_lands_on_his_screen(c):
    r = c.post("/api/layout/today", json={"items": ["device:fan"]}, headers=_h("userB"))
    assert "device:fan" not in r.get_json()["items"]
