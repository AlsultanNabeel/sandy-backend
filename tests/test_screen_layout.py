"""How he arranges the app (`features/screen_layout.py`): his pages and every component on them,
from the app's editor (`/api/layout`) and from talk (`brain/tools_layout.py`) on the chat, the
app's call and the robot's call alike.

His words, 20 Dec 2026: any feature, device or shortcut on any page, pages of his own, every
component its own size, moved, duplicated, hidden, undone and redone; and the old per-screen lists
migrated, not kept beside the new model.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, B, brain_db, on_node  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import device_store, screen_layout as SL
from app.utils.user_profiles import active_user_profile_context
from accounts import agreed


@pytest.fixture()
def home(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    brain_db["sandy_users"].insert_many([agreed(_id="userA"), agreed(_id="userB")])
    with active_user_profile_context(A):
        device_store.add_device("fan", "المروحة", "ir", on_node("fan"), room="الصالة")
        device_store.add_device("lamp", "ضو الصالة", "dimmer", on_node("lamp"), room="الصالة")
    return brain_db


def _run(user=A, **args):
    with active_user_profile_context(user):
        return tools.execute("screen_layout", args, TurnCtx(user_id=user["chat_id"], message="x"))


def _get(user=A):
    with active_user_profile_context(user):
        return SL.get(user["chat_id"])


def _change(op, user=A):
    with active_user_profile_context(user):
        return SL.change(user["chat_id"], op)


def _what(page):
    return [f"{c['kind']}:{c['ref']}" for c in page["components"]]


def _page(doc, pid="today"):
    return SL.page_of(doc, pid)


# ── The model, pure ─────────────────────────────────────────────────────────

def test_an_untouched_account_has_the_built_in_pages_as_they_start():
    doc = SL.complete(SL.clean(SL.default_doc()))
    assert [p["id"] for p in doc["pages"]] == list(SL.BUILTIN)
    assert _what(_page(doc)) == ([f"section:{s}" for s in SL.SECTIONS["today"]]
                                 + [f"feature:{f}" for f in SL.STARTER["today"]])
    assert _what(_page(doc, "home")) == [f"section:{s}" for s in SL.SECTIONS["home"]]


def test_the_old_lists_migrate_with_places_as_three_shortcuts_and_dismissed_parts_kept_off():
    row = {"layouts": {"today": {"items": ["device:fan", "section:places", "feature:weather", "section:habits"],
                                 "hidden": ["section:up_next", "section:waiting"]}}}
    doc = SL.complete(SL.clean(SL.migrate(row)))
    what = _what(_page(doc))
    assert what[:6] == ["device:fan", "feature:focus", "feature:home", "feature:robot", "feature:weather",
                        "section:habits"]
    assert "section:up_next" not in what and "section:waiting" not in what
    # The same old item gives the same id on every read, so an edit to it lands before a write.
    again = SL.clean(SL.migrate(row))
    assert [c["id"] for c in _page(again)["components"]] == [c["id"] for c in _page(SL.clean(SL.migrate(row)))["components"]]


def test_the_same_thing_twice_each_with_its_own_size():
    doc = SL.clean(SL.default_doc())
    fan = SL.component("device", "fan", span=6)
    doc = SL.add(doc, "today", fan, index=0)
    doc, twin = SL.duplicate(doc, fan["id"])
    doc = SL.resize(doc, twin, span=12, height="large", config={"controls": "main"})
    first, second = (SL.find(doc, fan["id"])[1], SL.find(doc, twin)[1])
    assert (first["span"], first["height"], first["config"]) == (6, "regular", {})
    assert (second["span"], second["height"], second["config"]) == (12, "large", {"controls": "main"})
    assert twin != fan["id"] and _what(_page(doc))[:2] == ["device:fan", "device:fan"]


def test_resizing_one_component_leaves_every_other_as_it_was():
    doc = SL.clean(SL.default_doc())
    before = [dict(c) for c in _page(doc)["components"]]
    target = before[-1]["id"]
    after = SL.resize(doc, target, span=3, height="large", icon_size="large")
    for old, new in zip(before, _page(after)["components"]):
        assert new == old or new["id"] == target


def test_sizes_outside_a_kinds_range_are_clamped_and_bad_values_fall_back():
    comp = SL.fix({"kind": "feature", "span": 99, "height": "huge", "style": 3, "icon_size": None,
                   "config": {"label": "x" * 90, "controls": "main", "evil": "y"}})
    assert (comp["span"], comp["height"], comp["style"], comp["icon_size"]) == (12, "regular", "tile", "medium")
    assert comp["config"] == {"label": "x" * SL.MAX_TITLE}   # controls are a device's only
    assert SL.fix({"kind": "section", "span": 1})["span"] == 6
    assert SL.fix({"kind": "device", "span": 0})["span"] == 0   # its own width


def test_moving_between_pages_and_a_part_of_one_page_on_another():
    doc = SL.clean(SL.default_doc())
    habits = next(c for c in _page(doc)["components"] if c["ref"] == "habits")
    doc = SL.move(doc, habits["id"], "home", index=0)
    assert _what(_page(doc, "home"))[0] == "section:habits"
    assert "section:habits" not in _what(_page(doc))
    # Placed on another page, it is not added back to its own.
    assert "section:habits" not in _what(_page(SL.complete(doc)))


def test_a_part_taken_off_stays_off_and_a_part_a_newer_app_adds_appears():
    doc = SL.clean(SL.default_doc())
    spent = next(c for c in _page(doc)["components"] if c["ref"] == "spent")
    doc = SL.remove(doc, spent["id"])
    assert "section:spent" in _page(doc)["dismissed"]
    assert "section:spent" not in _what(_page(SL.complete(doc)))
    # A part he never placed and never took off (one a newer app adds) is drawn.
    _page(doc)["components"] = [c for c in _page(doc)["components"] if c["ref"] != "anytime"]
    assert _what(_page(SL.complete(doc)))[-1] == "section:anytime"


def test_hidden_stays_on_the_page_and_comes_back():
    doc = SL.clean(SL.default_doc())
    cid = _page(doc)["components"][0]["id"]
    hidden = SL.set_hidden(doc, cid, True)
    assert SL.find(hidden, cid)[1]["hidden"] is True
    assert SL.find(SL.set_hidden(hidden, cid, False), cid)[1]["hidden"] is False


def test_his_pages_made_renamed_moved_and_deleted_with_every_link_to_them():
    doc = SL.clean(SL.default_doc())
    doc, kitchen = SL.page_create(doc, "المطبخ")
    doc, desk = SL.page_create(doc, "المكتب")
    doc = SL.add(doc, "today", SL.component("page", kitchen))
    doc = SL.page_rename(doc, kitchen, "مطبخي")
    doc = SL.page_move(doc, desk, 0)
    assert [p["id"] for p in doc["pages"]] == [*SL.BUILTIN, desk, kitchen]
    assert SL.page_by_name(doc, "مطبخي") == kitchen
    doc = SL.page_delete(doc, kitchen)
    assert SL.page_of(doc, kitchen) is None and "page:" + kitchen not in _what(_page(doc))
    with pytest.raises(LookupError):
        SL.page_delete(doc, "today")
    with pytest.raises(ValueError):
        SL.add(doc, desk, SL.component("page", desk))


def test_an_empty_page_and_reset_of_one_page_or_all():
    doc = SL.clean(SL.default_doc())
    doc, mine = SL.page_create(doc, "فاضية")
    assert _page(doc, mine)["components"] == []
    doc = SL.add(doc, mine, SL.component("feature", "weather"))
    habits = next(c for c in _page(doc)["components"] if c["ref"] == "habits")
    doc = SL.move(doc, habits["id"], mine)
    doc = SL.reset(doc, "today")
    assert "section:habits" in _what(_page(doc)) and "section:habits" not in _what(_page(doc, mine))
    assert [p["id"] for p in SL.reset(doc)["pages"]] == list(SL.BUILTIN)


def test_an_invalid_document_is_cleaned_not_crashed():
    doc = SL.clean({"pages": [
        "nonsense", {"id": "today", "components": [{"kind": "rocket"}, {"kind": "feature", "ref": "nope"},
                                                   {"kind": "feature", "ref": "focus", "id": "c_same"},
                                                   {"kind": "feature", "ref": "focus", "id": "c_same"},
                                                   {"kind": "page", "ref": "p_gone0000000"}, 7]},
        {"id": "../etc", "components": []}, {"id": "p_mine000001", "title": ""},
        {"id": "today", "components": []}], "rev": "x"})
    today = _page(doc)
    assert _what(today) == ["feature:focus", "feature:focus"]
    assert len({c["id"] for c in today["components"]}) == 2
    assert [p["id"] for p in doc["pages"]] == [*SL.BUILTIN, "p_mine000001"] and doc["rev"] == 0
    assert _page(doc, "p_mine000001")["title"]


def test_a_large_layout_is_capped():
    doc = SL.default_doc()
    doc["pages"][0]["components"] = [SL.component("feature", "focus") for _ in range(1000)]
    doc["pages"] += [{"id": f"p_{i:010d}", "kind": "custom", "title": str(i),
                      "components": [SL.component("feature", "weather") for _ in range(200)]}
                     for i in range(40)]
    out = SL.clean(doc)
    assert len(out["pages"]) == SL.MAX_PAGES
    assert len(_page(out)["components"]) == SL.MAX_PER_PAGE
    assert sum(len(p["components"]) for p in out["pages"]) <= SL.MAX_TOTAL


# ── The store ───────────────────────────────────────────────────────────────

def test_a_change_is_kept_undone_and_redone(home):
    layout, _ = _change(lambda d: SL.add(d, "today", SL.component("device", "fan"), index=0))
    assert _what(_page(layout))[0] == "device:fan" and layout["can_undo"] and not layout["can_redo"]
    with active_user_profile_context(A):
        back = SL.step("userA", "back")
        assert "device:fan" not in _what(_page(back)) and back["can_redo"]
        again = SL.step("userA", "forward")
        assert _what(_page(again))[0] == "device:fan"
        # A new change after an undo empties redo.
        SL.step("userA", "back")
    layout, _ = _change(lambda d: SL.add(d, "today", SL.component("feature", "weather")))
    assert not layout["can_redo"]


def test_the_first_write_drops_the_old_lists(home):
    home["sandy_users"].update_one({"_id": "userA"}, {"$set": {"layouts": {"today": {"items": ["device:fan"]}}}})
    assert _what(_page(_get()))[0] == "device:fan"
    _change(lambda d: SL.add(d, "today", SL.component("feature", "weather")))
    row = home["sandy_users"].find_one({"_id": "userA"})
    assert "layouts" not in row and row["ui_layout"]["rev"] == 1


def test_a_save_from_an_older_revision_is_refused_with_the_current(home):
    with active_user_profile_context(A):
        doc = SL.get("userA")
        SL.save("userA", doc, 0)
        with pytest.raises(SL.Stale) as stale:
            SL.save("userA", doc, 0)
    assert stale.value.current["rev"] == 1


def test_a_device_he_deleted_leaves_every_page(home):
    _change(lambda d: SL.add(d, "home", SL.component("device", "fan"), index=0))
    with active_user_profile_context(A):
        device_store.delete_device("fan")
    assert "device:fan" not in _what(_page(_get(), "home"))


def test_the_phone_is_told_on_every_write(home, monkeypatch):
    told = []
    monkeypatch.setattr("app.services.schedule_sync.changed", told.append)
    _change(lambda d: SL.add(d, "today", SL.component("feature", "robot")))
    with active_user_profile_context(A):
        SL.step("userA", "back")
    assert told == ["layout", "layout"]


# ── From talk ───────────────────────────────────────────────────────────────

def test_offered_in_the_chat_and_on_the_call():
    assert "screen_layout" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "screen_layout" in {d["name"] for d in tools.declarations("u1")}


def test_put_the_fan_on_top_of_the_main_page_by_its_name(home):
    r = _run(action="add", device="المروحة", place="top")
    assert r["ok"] and r["items"][0]["what"] == "device:fan" and r["changed"] == r["items"][0]["id"]


def test_move_resize_duplicate_hide_and_remove_by_talk(home):
    _run(action="add", feature="weather")
    r = _run(action="move", feature="weather", before="habits")
    what = [i["what"] for i in r["items"]]
    assert what.index("feature:weather") == what.index("section:habits") - 1
    r = _run(action="resize", feature="weather", size="full", style="card")
    item = next(i for i in r["items"] if i["what"] == "feature:weather")
    assert (item["span"], item["style"]) == (12, "card")
    r = _run(action="duplicate", feature="weather")
    assert [i["what"] for i in r["items"]].count("feature:weather") == 2
    r = _run(action="hide", item=r["changed"])
    assert sum(1 for i in r["items"] if i["what"] == "feature:weather" and i.get("hidden")) == 1
    r = _run(action="remove", section="habits")
    assert "section:habits" not in [i["what"] for i in r["items"]]


def test_his_own_page_by_talk_and_a_device_moved_to_it(home):
    r = _run(action="page_create", title="المطبخ")
    assert r["ok"] and any(p["title"] == "المطبخ" for p in r["pages"])
    _run(action="add", device="المروحة")
    r = _run(action="move", device="المروحة", to_page="المطبخ")
    assert r["items"][0]["what"] == "device:fan"
    r = _run(action="add", link="المطبخ", page="home", place="top")
    assert r["items"][0]["what"].startswith("page:p_")
    r = _run(action="page_rename", page="المطبخ", title="مطبخي")
    assert any(p["title"] == "مطبخي" for p in r["pages"])
    r = _run(action="page_delete", page="مطبخي")
    assert all(p["title"] != "مطبخي" for p in r["pages"])
    assert _run(action="page_delete", page="today")["error"] == "not_his_page"


def test_undo_redo_and_reset_by_talk(home):
    _run(action="remove", section="habits")
    r = _run(action="undo")
    assert r["ok"] and r["reply"] and "section:habits" in [i["what"] for i in r["items"]]
    assert _run(action="redo")["ok"]
    r = _run(action="reset", page="today")
    assert "section:habits" in [i["what"] for i in r["items"]] and r["reply"]
    while _run(action="undo")["ok"]:
        pass
    assert _run(action="undo")["error"] == "nothing_to_undo"


def test_what_is_not_there_is_refused_with_her_words(home):
    r = _run(action="add", device="الغسالة")
    assert not r["ok"] and r["error"] == "not_found" and r["reply"]
    r = _run(action="remove", feature="photos")
    assert not r["ok"] and r["error"] == "not_on_page" and r["reply"]
    assert _run(action="add")["error"] == "nothing_named"
    assert _run(action="show", page="nowhere")["error"] == "no_such_page"
    assert _run(action="resize", section="habits")["error"] == "no_size"


def test_one_account_never_changes_anothers(home):
    _run(A, action="remove", section="habits")
    assert "section:habits" in _what(_page(_get(B)))
    # B has no fan: A's device is not B's to place.
    assert _run(B, action="add", device="fan")["error"] == "not_found"


# ── The app's editor ────────────────────────────────────────────────────────

def _h(uid="userA", role="user"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token(role, user_id=uid)}"}


@pytest.fixture()
def c(home):
    from app.api.server import create_app
    return create_app(mongo_db=home).test_client()


def test_the_editor_reads_and_saves_against_a_revision(c):
    doc = c.get("/api/layout", headers=_h()).get_json()
    assert doc["rev"] == 0 and [p["id"] for p in doc["pages"]] == list(SL.BUILTIN)
    doc["pages"][0]["components"].insert(0, {"id": "c_mine123456", "kind": "device", "ref": "fan", "span": 12})
    r = c.put("/api/layout", json={"doc": doc, "base_rev": 0}, headers=_h())
    assert r.status_code == 200 and r.get_json()["pages"][0]["components"][0]["id"] == "c_mine123456"
    assert r.get_json()["rev"] == 1 and r.get_json()["can_undo"]
    # The same save again began from an older revision.
    stale = c.put("/api/layout", json={"doc": doc, "base_rev": 0}, headers=_h())
    assert stale.status_code == 409 and stale.get_json()["doc"]["rev"] == 1


def test_the_editor_refuses_a_bad_body(c):
    for body in ({"doc": "x", "base_rev": 0}, {"doc": {"pages": []}}, {"doc": {"pages": []}, "base_rev": True}):
        assert c.put("/api/layout", json=body, headers=_h()).status_code == 400


def test_another_accounts_device_never_lands_on_his_pages(c):
    doc = c.get("/api/layout", headers=_h("userB")).get_json()
    doc["pages"][0]["components"].insert(0, {"kind": "device", "ref": "fan"})
    r = c.put("/api/layout", json={"doc": doc, "base_rev": 0}, headers=_h("userB"))
    assert "device:fan" not in _what(r.get_json()["pages"][0])


@pytest.mark.parametrize("bad", [
    {"before": "خرابيط"}, {"after": "خرابيط"}, {"place": "يمين"}, {"position": "كتير"}, {"size": "عملاق"},
    {"height": "high"}, {"style": "neon"}, {"newline": "يمكن"}])
def test_a_word_she_does_not_know_changes_nothing(home, bad):
    before = _what(_page(_get()))
    action = "resize" if {"size", "height", "style", "newline"} & set(bad) else "move"
    r = _run(action=action, section="habits", **bad)
    assert not r["ok"] and _what(_page(_get())) == before
    assert not _run(action="add", feature="خرابيط")["ok"]


def test_beside_a_pages_own_button_and_no_as_a_word(home):
    _run(action="page_create", title="المطبخ")
    r = _run(action="move", section="habits", before="المطبخ")
    order = [i["what"] for i in r["items"]]
    assert order[order.index("section:habits") + 1].startswith("page:p_")
    _run(action="resize", section="habits", newline="لأ")
    assert not next(c for c in _page(_get())["components"] if c["ref"] == "habits")["newline"]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_page_made_by_talk_has_its_button_and_a_name_of_its_own(home, language):
    r = _run(action="page_create", title="المطبخ")
    assert "page:" + r["changed"] in _what(_page(_get())) and r["link_added_on"] == "today"
    from app.brain import lang
    with lang.using(language):
        for title, error in (("المطبخ", "title_taken"), ("م" * 60, "title_too_long")):
            no = _run(action="page_create", title=title)
            assert no["error"] == error and no["reply"]
    assert _run(action="undo")["ok"] and len(_get()["pages"]) == len(SL.BUILTIN)
