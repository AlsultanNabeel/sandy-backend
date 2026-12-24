"""His pages are his alone (`boards`, `tools_boards`, `boards_api`): another account reaches none
of them by a tool, a route, a press or a yes, and a page of its own naming his table or task reads
nothing of it; without the switch there is no tool, no rule and no route; with tables off a table's
piece fails and its buttons are off."""
from __future__ import annotations

import pytest
from board_fixtures import FLAGS, build
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import board_press, board_view, boards, table_query, tables
from app.blocks.boards import BoardError
from app.brain import context, tools
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}", "X-Lang": "ar"}


def _as_b(tool, **args):
    with active_user_profile_context(B):
        return tools.execute(tool, args, TurnCtx(user_id="userB"))


def test_another_user_cannot_reach_a_board_by_tool_route_press_or_yes(c, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        board = build("08_buttons")
        held = boards.create({"title": "فضّي", "pieces": [{"type": "button", "label": "فضّي", "tool": "table_rows_delete",
                                                           "args": [{"name": "table", "value": "المخزون"},
                                                                    {"name": "everything", "value": "true"}]}]})
        stock = tables.find("المخزون")
        rows = {r["id"]: r["values"] for r in table_query.select(stock, {})["rows"]}
    p = "6" * 32
    assert c.post(f"/api/boards/{held['id']}/press", json={"press": p, "piece": "p1", "version": 1},
                  headers=_h("userA")).get_json()["held"]
    bid = board["id"]
    # Tools: his list, by id and by name, change, restore, delete.
    assert _as_b("board_list")["boards"] == []
    for ref in (bid, "أزرار المحل"):
        for tool, extra in (("board_list", {}), ("board_change", {"rename": "x"}), ("board_restore", {}),
                            ("board_delete", {})):
            out = _as_b(tool, board=ref, **extra)
            assert not out["ok"] and out["error"] == "missing", (tool, out)
    # Routes.
    for method, path, body in (
            ("GET", f"/api/boards/{bid}", None), ("PATCH", f"/api/boards/{bid}", {"title": "x"}),
            ("DELETE", f"/api/boards/{bid}", None), ("GET", f"/api/boards/{bid}/versions", None),
            ("GET", f"/api/boards/{bid}/versions/1", None), ("POST", f"/api/boards/{bid}/restore", {"version": 1}),
            ("POST", f"/api/boards/{bid}/press", {"press": "7" * 32, "piece": "p2", "version": 1}),
            ("POST", f"/api/boards/{held['id']}/press/{p}/yes", {})):
        assert c.open(path, method=method, json=body, headers=_h("userB")).status_code == 404, path
    assert c.get("/api/boards", headers=_h("userB")).get_json()["boards"] == []
    # His press id again, by the other account: never his outcome, never run.
    again = c.post(f"/api/boards/{held['id']}/press", json={"press": p, "piece": "p1", "version": 1}, headers=_h("userB"))
    assert again.status_code == 404
    # A page of B's naming A's table, or A's task, is refused when saved.
    with active_user_profile_context(B):
        for piece in ({"type": "table", "source": {"table": stock["id"]}},
                      {"type": "button", "label": "x", "tool": "table_rows_update",
                       "args": [{"name": "table", "value": stock["id"]}, {"name": "id", "value": next(iter(rows))}]}):
            with pytest.raises(BoardError) as got:
                boards.create({"title": "ب", "pieces": [piece]})
            assert got.value.code == "no_table"
    # A description made by hand with A's table in it reads nothing of A's.
    with active_user_profile_context(B):
        forged = boards.create({"title": "مزوّرة", "pieces": [{"type": "heading", "text": "x"}]})
    brain_db[boards.BOARDS].update_one({"_id": forged["id"]}, {"$set": {"spec.pieces": [
        {"id": "p1", "type": "table", "source": {"table": stock["id"]}}]}})
    with active_user_profile_context(B):
        data = board_view.resolve(boards.get(forged["id"]), "userB")
    assert data[0]["error"]["code"] == "table_gone"
    with active_user_profile_context(A):
        assert {r["id"]: r["values"] for r in table_query.select(stock, {})["rows"]} == rows
        assert len(boards.all_boards()) == 2


def test_without_the_switch_no_tool_no_rule_and_404(c, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA"], "boards": ["userB"]}')
    for uid in ("userA", "userB", ""):
        assert not {"board_create"} & {s["function"]["name"] for s in tools.openai_tools(uid)}
        assert not {"board_create"} & {d["name"] for d in tools.declarations(uid)}
    with active_user_profile_context(A):
        assert "board_create" not in "\n\n".join(context.build_system("userA", "hi"))
        out = tools.execute("board_create", {"title": "x", "pieces": []}, TurnCtx(user_id="userA"))
        assert not out["ok"] and boards.all_boards() == []
    assert c.get("/api/boards", headers=_h("userA")).status_code == 404
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    assert "board_create" in {d["name"] for d in tools.declarations("userA")}


def test_with_tables_off_table_pieces_fail_and_buttons_are_off(c, monkeypatch):
    with active_user_profile_context(A):
        board = build("08_buttons")
    monkeypatch.setenv("SANDY_FLAGS", '{"boards": ["userA"]}')
    with active_user_profile_context(A):
        data = {d["id"]: d for d in board_view.resolve(board, "userA")}
        assert data["p1"]["error"]["code"] == "tables_off"
        assert data["p2"]["data"] == {"enabled": True}
        with pytest.raises(BoardError) as got:
            board_press.press("userA", board["id"], "8" * 32, "p1", None, 1)
        assert got.value.code in ("button_off", "row_gone")
        assert len(boards.all_boards()) == 1
