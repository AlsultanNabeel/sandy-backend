"""A page's buttons (`board_press.press`, `board_press.answer`): a button runs its own tool through
`tools.execute` as the app, so the tool's own guards and its question run as in the chat; a tool
outside `BUTTON_TOOLS` is refused when the page is saved; a held press runs on his yes only, once,
and never after five minutes; the same press twice runs once; a button whose meaning changed under
him is refused; `{row}` takes only a row of its own piece; a press leaves an undo and a trace row."""
from __future__ import annotations

from datetime import timedelta

import pytest
from board_fixtures import FLAGS, build, load
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import _base, board_press, board_view, boards, items, table_query, tables
from app.blocks.boards import BoardError
from app.brain import lang, tools
from app.utils.user_profiles import active_user_profile_context

P = "1" * 32


def _press(n):
    return f"{n:032x}"


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    with active_user_profile_context(A):
        board = build("08_buttons")
    return board


def _rows():
    with active_user_profile_context(A):
        t = tables.find("المخزون")
        return {r["text"]: r["values"].get("f2") for r in table_query.select(t, {})["rows"]}


def _row_id(name):
    with active_user_profile_context(A):
        t = tables.find("المخزون")
        return next(r["id"] for r in table_query.select(t, {})["rows"] if r["text"] == name)


def _do(fn, *args, language="ar"):
    with active_user_profile_context(A), lang.using(language):
        return fn("userA", *args)


def test_a_button_runs_its_tool_through_execute_as_the_app(on, monkeypatch):
    seen = []
    real = tools.execute
    monkeypatch.setattr(tools, "execute", lambda name, args, ctx: seen.append((name, ctx.source)) or real(name, args, ctx))
    out = _do(board_press.press, on["id"], P, "p2", None, 1)
    assert out["done"] and seen == [("list_add", "app")]
    with active_user_profile_context(A):
        assert [i["text"] for i in items.list_items("shopping")] == ["حليب"]


@pytest.mark.parametrize("tool", ["page_fill", "page_read", "web_search", "image", "table_create", "table_change",
                                  "board_create", "board_delete", "task_create", "skill_write", "rule_save",
                                  "list_delete", "undo", "no_such_tool"])
def test_a_button_outside_the_allowed_tools_is_refused_at_save(on, tool):
    with active_user_profile_context(A), pytest.raises(BoardError) as got:
        boards.create({"title": "x", "pieces": [{"type": "button", "label": "x", "tool": tool, "args": []}]})
    assert got.value.code == "bad_tool"


# A press of each allowed tool, and whether it is one that asks first (owner, 8 Dec 2026: only a
# big delete asks; sending and a site's form are not buttons at all).
ALLOWED = {
    "table_rows_update": ([{"name": "table", "value": "المخزون"}, {"name": "match_text", "value": "برازيلي"}, {"name": "add", "value": '[{"field": "الكمية", "value": "1"}]'}], False),
    "table_rows_add": ([{"name": "table", "value": "المخزون"}, {"name": "rows", "value": '[[{"field": "الصنف", "value": "يمني"}]]'}], False),
    "table_rows_delete": ([{"name": "table", "value": "المخزون"}, {"name": "everything", "value": "true"}], True),
    "list_add": ([{"name": "list", "value": "shopping"}, {"name": "text", "value": "خبز"}], False),
    "list_update": ([{"name": "match_text", "value": "خبز"}, {"name": "done", "value": "true"}], False),
    "remember": ([{"name": "kind", "value": "note"}, {"name": "text", "value": "شربت مي"}], False),
    "schedule": ([{"name": "kind", "value": "reminder"}, {"name": "text", "value": "مي"}, {"name": "in_minutes", "value": "30"}], False),
    "device_control": ([{"name": "device", "value": "المكيف"}, {"name": "action", "value": "off"}], False),
    "scene_apply": ([{"name": "name", "value": "النوم"}], False),
    "room_restore": ([], False),
}


def test_every_allowed_tool_that_can_ask_asks_from_a_button(on):
    assert set(ALLOWED) == set(boards.BUTTON_TOOLS)
    with active_user_profile_context(A):
        board = boards.create({"title": "كل الأزرار", "pieces": [
            {"type": "button", "label": f"زر {n}", "tool": tool, "args": args}
            for n, (tool, (args, _)) in enumerate(list(ALLOWED.items())[:8])]})
        more = boards.create({"title": "الباقي", "pieces": [
            {"type": "button", "label": f"زر {n}", "tool": tool, "args": args}
            for n, (tool, (args, _)) in enumerate(list(ALLOWED.items())[8:])]})
    for n, (tool, (_, asks)) in enumerate(ALLOWED.items()):
        b, piece = (board, f"p{n + 1}") if n < 8 else (more, f"p{n - 7}")
        out = _do(board_press.press, b["id"], _press(n + 10), piece, None, 1)
        assert bool(out.get("held")) == asks, (tool, out)
        if asks:
            assert out["question"] and _rows()     # nothing went before his yes


def _held(on):
    with active_user_profile_context(A):
        board = boards.create({"title": "فضّي", "pieces": [{"type": "button", "label": "فضّي المخزون",
                                                            "tool": "table_rows_delete", "args": [
                                                                {"name": "table", "value": "المخزون"},
                                                                {"name": "everything", "value": "true"}]}]})
    out = _do(board_press.press, board["id"], P, "p1", None, 1)
    assert out["held"] and "المخزون" in out["question"]
    return board


def test_the_yes_runs_the_held_call_only_and_once(on, monkeypatch):
    board = _held(on)
    ran = []
    real = tools.execute
    monkeypatch.setattr(tools, "execute", lambda name, args, ctx: ran.append((name, ctx.confirmed)) or real(name, args, ctx))
    yes = _do(board_press.answer, board["id"], P, True)
    assert yes["done"] and _rows() == {} and ran == [("table_rows_delete", True)]
    again = _do(board_press.answer, board["id"], P, True)
    assert again == yes and len(ran) == 1


def test_a_no_lets_it_go(on):
    board = _held(on)
    no = _do(board_press.answer, board["id"], P, False)
    assert not no["done"] and len(_rows()) == 3


def test_a_yes_after_five_minutes_does_nothing(on, brain_db):  # noqa: F811
    board = _held(on)
    brain_db[boards.PRESSES].update_one({"_id": P}, {"$set": {"at": _base.now() - timedelta(seconds=boards.HOLD_S + 1)}})
    late = _do(board_press.answer, board["id"], P, True)
    assert not late["done"] and late["reply"] == lang.PHRASES["board_press_late"]["ar"] and len(_rows()) == 3


def test_the_same_press_twice_runs_once(on):
    row = _row_id("برازيلي")
    first = _do(board_press.press, on["id"], P, "p1", row, 1)
    second = _do(board_press.press, on["id"], P, "p1", row, 1)
    assert first == second and first["done"] and _rows()["برازيلي"] == 11


def test_a_press_on_an_old_version_whose_button_changed_is_refused(on):
    with active_user_profile_context(A):
        spec = dict(on["spec"])
        spec["pieces"] = [{**p, "args": [{"name": "list", "value": "shopping"}, {"name": "text", "value": "خبز"}]}
                          if p["id"] == "p2" else p for p in spec["pieces"]]
        boards.save(on["id"], spec)
    with pytest.raises(BoardError) as got:
        _do(board_press.press, on["id"], P, "p2", None, 1)
    assert got.value.code == "changed"
    # A button that did not change still presses from the old version.
    assert _do(board_press.press, on["id"], _press(2), "p3", None, 1)["done"] is False   # no such device: refused, not changed


def test_row_placeholder_takes_only_a_row_of_its_piece(on):
    with active_user_profile_context(A):
        other = tables.create("غيره", [{"name": "x", "type": "text"}])
        tables.add_rows(other, [[{"field": "x", "value": "y"}]])
        foreign = table_query.select(tables.get(other["id"]), {})["rows"][0]["id"]
    for row in (foreign, "f" * 32, None):
        with pytest.raises(BoardError) as got:
            _do(board_press.press, on["id"], _press(3), "p1", row, 1)
        assert got.value.code == "row_gone"
    with active_user_profile_context(A), pytest.raises(BoardError) as outside:
        boards.create({"title": "x", "pieces": [{"type": "button", "label": "x", "tool": "table_rows_update",
                                                 "args": [{"name": "table", "value": "المخزون"},
                                                          {"name": "id", "value": "{row}"}]}]})
    assert outside.value.code == "row_outside"


def test_a_press_leaves_an_undo_and_a_trace_row(on, brain_db):  # noqa: F811
    out = _do(board_press.press, on["id"], P, "p1", _row_id("حبشي"), 1)
    assert out["done"] and out["undo"]["turn"] and _rows()["حبشي"] == 2
    trace = brain_db["sandy_traces"].find_one({"_id": out["undo"]["turn"]})
    assert trace["source"] == "board" and [t["name"] for t in trace["tools"]] == ["table_rows_update"]
    assert trace["model_calls"] == [] and trace["cost_usd"] == 0
    from app.blocks import changes
    with active_user_profile_context(A):
        changes.undo(changes.of_turn(out["undo"]["turn"]))
    assert _rows()["حبشي"] == 3


def test_a_button_on_a_dropped_table_is_off(on):
    with active_user_profile_context(A):
        tables.drop(tables.find("المخزون")["id"])
        data = {d["id"]: d for d in board_view.resolve(on, "userA")}
    assert data["p1"]["error"]["code"] == "table_gone"
    assert data["p2"]["data"] == {"enabled": True}
    assert load("08_buttons")["spec"]["pieces"][1]["tool"] == "list_add"
