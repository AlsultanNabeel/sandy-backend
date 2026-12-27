"""His pages in the app (`api/boards_api.py`): behind the `boards` switch, the list, a page with its
data and ETag, the screen's own changes and delete with an undo, the versions and a step back, and
a press, its question and his answer. No route makes a page: that is by talk only."""
from __future__ import annotations

import pytest
from board_fixtures import FLAGS, build
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import board_press, boards
from app.brain import lang
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid="userA", language="ar"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}", "X-Lang": language}


def _stock(name="01_stock"):
    with active_user_profile_context(A):
        return build(name)


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/boards"), ("GET", "/api/boards/x"), ("PATCH", "/api/boards/x"), ("DELETE", "/api/boards/x"),
    ("GET", "/api/boards/x/versions"), ("GET", "/api/boards/x/versions/1"), ("POST", "/api/boards/x/restore"),
    ("POST", "/api/boards/x/press"), ("POST", "/api/boards/x/press/y/yes"),
    ("GET", "/api/boards/deleted"), ("POST", "/api/boards/x/undelete")])
def test_without_the_switch_there_is_no_such_screen(c, monkeypatch, method, path):
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA"]}')
    assert c.open(path, method=method, headers=_h(), json={}).status_code == 404


def test_no_route_makes_a_page(c):
    assert c.post("/api/boards", json={"title": "x", "pieces": []}, headers=_h()).status_code == 405


def test_the_list_and_a_page_with_its_data(c):
    board = _stock()
    listed = c.get("/api/boards", headers=_h()).get_json()["boards"]
    assert listed == [{"id": board["id"], "title": "المخزون", "icon": "shippingbox", "pieces": 4, "version": 1,
                       "updated_at": listed[0]["updated_at"]}]
    r = c.get(f"/api/boards/{board['id']}", headers=_h())
    page = r.get_json()["board"]
    assert r.headers["ETag"] == f'"{page["stamp"]}"'
    assert [p["type"] for p in page["pieces"]] == ["stat", "table", "list", "chart"]
    assert page["pieces"][0]["data"]["value"] == 16 and page["pieces"][1]["source"]["table"] == "المخزون"
    assert c.get("/api/boards/" + "f" * 32, headers=_h()).status_code == 404


def test_a_button_shows_its_label_never_its_call(c):
    board = _stock("08_buttons")
    pieces = c.get(f"/api/boards/{board['id']}", headers=_h()).get_json()["board"]["pieces"]
    assert "args" not in pieces[0]["row_button"] and "args" not in pieces[1]
    assert pieces[1]["label"] == "زيد حليب" and pieces[1]["data"] == {"enabled": True}


def test_the_screens_change_is_a_version_with_an_undo(c):
    board = _stock()
    r = c.patch(f"/api/boards/{board['id']}", json={"title": "المحل", "order": ["p4", "p1"], "drop": ["p2"]},
                headers=_h())
    page = r.get_json()["board"]
    assert r.status_code == 200 and page["title"] == "المحل" and page["version"] == 2
    assert [p["id"] for p in page["pieces"]] == ["p4", "p1", "p3"]
    with active_user_profile_context(A):
        assert boards.versions(board["id"])[0]["reason"] == "screen"
    assert c.post("/api/undo", json={"turn": r.get_json()["undo"]["turn"]}, headers=_h()).status_code == 200
    back = c.get(f"/api/boards/{board['id']}", headers=_h()).get_json()["board"]
    assert back["title"] == "المخزون" and len(back["pieces"]) == 4
    bad = c.patch(f"/api/boards/{board['id']}", json={"title": "x" * 61}, headers=_h(language="en"))
    assert bad.status_code == 400 and bad.get_json()["error"] == "too_long" and "longer" in bad.get_json()["message"]


def test_a_delete_comes_back_by_its_undo(c):
    board = _stock()
    r = c.delete(f"/api/boards/{board['id']}", headers=_h())
    assert r.status_code == 200 and c.get("/api/boards", headers=_h()).get_json()["boards"] == []
    assert c.post("/api/undo", json={"turn": r.get_json()["undo"]["turn"]}, headers=_h()).status_code == 200
    assert len(c.get("/api/boards", headers=_h()).get_json()["boards"]) == 1


def test_the_versions_one_read_only_and_a_step_back(c):
    board = _stock()
    c.patch(f"/api/boards/{board['id']}", json={"drop": ["p4"]}, headers=_h())
    versions = c.get(f"/api/boards/{board['id']}/versions", headers=_h()).get_json()["versions"]
    assert [(v["version"], v["reason"], v["pieces"]) for v in versions] == [(2, "screen", 3), (1, "new", 4)]
    old = c.get(f"/api/boards/{board['id']}/versions/1", headers=_h()).get_json()["board"]
    assert old["version"] == 1 and len(old["pieces"]) == 4 and old["pieces"][3]["data"]["points"]
    assert c.get(f"/api/boards/{board['id']}/versions/9", headers=_h()).status_code == 404
    r = c.post(f"/api/boards/{board['id']}/restore", json={"version": 1}, headers=_h())
    assert r.status_code == 200 and r.get_json()["board"]["version"] == 3 and len(r.get_json()["board"]["pieces"]) == 4
    assert r.get_json()["undo"]["turn"]
    same = c.post(f"/api/boards/{board['id']}/restore", json={"version": 3}, headers=_h())
    assert same.status_code == 404 and same.get_json()["error"] == "no_old_version"


def test_a_press_its_question_and_his_answer(c):
    with active_user_profile_context(A):
        board = build("01_stock")
        held = boards.create({"title": "فضّي", "pieces": [{"type": "button", "label": "فضّي", "tool": "table_rows_delete",
                                                           "args": [{"name": "table", "value": "المخزون"},
                                                                    {"name": "everything", "value": "true"}]}]})
    p = "2" * 32
    r = c.post(f"/api/boards/{held['id']}/press", json={"press": p, "piece": "p1", "version": 1}, headers=_h())
    assert r.status_code == 200 and r.get_json()["held"] and "board" not in r.get_json()
    no = c.post(f"/api/boards/{held['id']}/press/{p}/no", json={}, headers=_h()).get_json()
    assert no["done"] is False and no["reply"] == lang.PHRASES["board_press_no"]["ar"]
    assert c.get(f"/api/boards/{board['id']}", headers=_h()).get_json()["board"]["pieces"][0]["data"]["value"] == 16
    bad = c.post(f"/api/boards/{held['id']}/press", json={"press": "nope", "piece": "p1"}, headers=_h())
    assert bad.status_code == 400
    assert c.post(f"/api/boards/{held['id']}/press/{'3' * 32}/yes", json={}, headers=_h()).status_code == 404


def test_a_yes_sent_twice_while_it_runs_is_never_asked_again(c, monkeypatch):
    with active_user_profile_context(A):
        build("01_stock")
        held = boards.create({"title": "فضّي", "pieces": [{"type": "button", "label": "فضّي", "tool": "table_rows_delete",
                                                           "args": [{"name": "table", "value": "المخزون"},
                                                                    {"name": "everything", "value": "true"}]}]})
    p, real, again = "6" * 32, board_press._run, []
    c.post(f"/api/boards/{held['id']}/press", json={"press": p, "piece": "p1", "version": 1}, headers=_h())

    def slow(*a, **k):
        again.append(board_press.answer("userA", held["id"], p, True))     # the app's retry comes meanwhile
        return real(*a, **k)
    monkeypatch.setattr(board_press, "_run", slow)
    with active_user_profile_context(A):
        assert board_press.answer("userA", held["id"], p, True)["done"]
        assert again[0].get("running") and not again[0].get("held") and len(again) == 1
        assert board_press.answer("userA", held["id"], p, True)["done"]


def test_a_press_on_a_changed_button_answers_409_with_the_new_page(c):
    board = _stock("08_buttons")
    c.patch(f"/api/boards/{board['id']}", json={"drop": ["p2"]}, headers=_h())
    r = c.post(f"/api/boards/{board['id']}/press", json={"press": "4" * 32, "piece": "p2", "version": 1}, headers=_h())
    assert r.status_code == 409 and r.get_json()["error"] == "changed" and r.get_json()["board"]["version"] == 2


@pytest.mark.parametrize("wipe", ["delete", "reset"])
def test_deleting_the_account_and_a_reset_take_the_boards(c, brain_db, wipe):  # noqa: F811
    from app.features import account_delete
    board = _stock("08_buttons")
    c.post(f"/api/boards/{board['id']}/press", json={"press": "5" * 32, "piece": "p2", "version": 1}, headers=_h())
    assert brain_db[boards.PRESSES].count_documents({}) == 1
    (account_delete.delete_account if wipe == "delete" else account_delete.wipe_account_data)("userA")
    for coll in (boards.BOARDS, boards.VERSIONS, boards.PRESSES):
        assert brain_db[coll].count_documents({}) == 0


# 9 Dec 2026: «افتح الصفحة» under a reply was lost when the chat was read again from its history.
def test_a_kept_reply_keeps_its_pages_to_open_and_nothing_else(c):
    cid = "conv-12345678"
    page = "a" * 32
    for sent in ([{"id": page, "title": "المخزون"}, {"id": page, "title": "again"}],
                 [{"id": "x/../y", "title": "bad"}, {"title": "no id"}], "sandy://board/1",
                 [{"id": f"{n:032x}", "title": "t" * 200} for n in range(9)]):
        c.post(f"/api/conversations/{cid}/messages", json={"role": "sandy", "text": "t", "boards": sent},
               headers=_h())
    c.post(f"/api/conversations/{cid}/messages", json={"role": "user", "text": "u", "boards": [{"id": page}]},
           headers=_h())
    kept = c.get(f"/api/conversations/{cid}", headers=_h()).get_json()["messages"]
    assert kept[0]["boards"] == [{"id": page, "title": "المخزون"}]
    assert "boards" not in kept[1] and "boards" not in kept[2] and "boards" not in kept[4]
    assert len(kept[3]["boards"]) == 5 and all(len(b["title"]) == 80 for b in kept[3]["boards"])


def test_a_deleted_page_is_listed_and_comes_back(c):
    board = _stock()
    c.delete(f"/api/boards/{board['id']}", headers=_h())
    [gone] = c.get("/api/boards/deleted", headers=_h()).get_json()["boards"]
    assert gone["id"] == board["id"] and gone["title"] == "المخزون" and gone["pieces"] == 4
    assert gone["until"] > gone["deleted_at"]
    assert c.post(f"/api/boards/{board['id']}/undelete", headers=_h("userB")).status_code == 404
    for _ in range(2):          # a second tap changes nothing
        r = c.post(f"/api/boards/{board['id']}/undelete", headers=_h())
        assert r.status_code == 200 and r.get_json()["board"]["title"] == "المخزون"
    assert c.get("/api/boards/deleted", headers=_h()).get_json() == {"boards": []}
    assert len(c.get("/api/boards", headers=_h()).get_json()["boards"]) == 1
