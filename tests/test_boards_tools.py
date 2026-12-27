"""The page tools (`brain/tools_boards.py`): a page is made at once and said by the code with how
to undo it, a change touches only the pieces it names, every write is a version and a step back is
a new one, an undo never gives a version number again, a deleted page comes back by its name, a
table and its page in one step make the table first, the same call twice runs once, a claimed page
no tool made is taken out, and a dropped field names the pages that used it. In both languages."""
from __future__ import annotations

import json

import pytest
from board_fixtures import FLAGS, load, set_up
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import boards, tables
from app.brain import context, lang, loop, tools
from app.brain.ctx import TurnCtx
from app.brain.model import ToolCall
from app.utils.user_profiles import active_user_profile_context

STOCK_PIECES = [
    {"type": "table", "title": "الأصناف", "table": "المخزون", "columns": ["الكمية"]},
    {"type": "chart", "title": "الكميات", "style": "bar", "table": "المخزون", "x": "الصنف", "y": "الكمية", "op": "sum"},
    {"type": "list", "title": "قرب يخلص", "tone": "warning", "table": "المخزون",
     "where": [{"field": "الكمية", "op": "lte", "than_field": "الحد الأدنى"}], "empty": "ولا صنف"},
]


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    with active_user_profile_context(A):
        set_up(load("01_stock"))
    return brain_db


def _run(tool, language="ar", ctx=None, **args):
    with active_user_profile_context(A), lang.using(language):
        return tools.execute(tool, args, ctx or TurnCtx(user_id="userA"))


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA",
                             pending_state=pending, complete=model)


def _board():
    with active_user_profile_context(A):
        return boards.all_boards()[0]


def _kinds():
    return [p["type"] for p in _board()["spec"]["pieces"]]


@pytest.mark.parametrize("language, said", [("ar", "عملت صفحة «المخزون»: جدول «الأصناف»"),
                                            ("en", "I made the «المخزون» page: table «الأصناف»")])
def test_a_board_is_made_at_once_and_said_by_the_code(on, language, said):
    words = "اعمليلي صفحة للمخزون" if language == "ar" else "make me a stock page"
    model = ScriptedModel(tools_reply(call("board_create", title="المخزون", pieces=STOCK_PIECES)), text_reply("ok"))
    state = _turn(model, words)
    assert not state["pending_state"]
    out = json.loads(model.seen[1][-1]["content"])
    assert out["ok"] and out["reply"].startswith(said) and out["reply"].endswith(lang.PHRASES["undo_hint"][language])
    assert _kinds() == ["table", "chart", "list"]
    assert state["boards"] == [{"id": _board()["id"], "title": "المخزون"}]
    assert state["undo"] and state["undo"]["turn"]


def test_a_change_touches_only_the_named_pieces(on):
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    before = _board()["spec"]["pieces"]
    out = _run("board_change", board="المخزون", change=[{"id": "p1", "type": "table", "table": "المخزون",
                                                          "columns": ["الكمية", "السعر"]}])
    assert out["ok"] and "عدّلت" in out["reply"]
    after = _board()["spec"]["pieces"]
    assert after[1:] == before[1:] and after[0]["source"]["columns"] == ["f2", "f4"]
    dropped = _run("board_change", board="المخزون", drop=["p2"])
    assert dropped["ok"] and _kinds() == ["table", "list"]
    added = _run("board_change", board="المخزون", add=[{"type": "heading", "text": "فوق"}])
    assert added["ok"] and _board()["spec"]["pieces"][-1] == {"id": "p4", "type": "heading", "text": "فوق", "level": 1}
    moved = _run("board_change", board="المخزون", move=[{"id": "p4", "after": ""}])
    assert moved["ok"] and [p["id"] for p in _board()["spec"]["pieces"]] == ["p4", "p1", "p3"]
    wrong = _run("board_change", board="المخزون", drop=["p9"])
    assert not wrong["ok"] and wrong["refused"] == "not_found"


def test_each_write_is_a_version_and_restore_is_a_new_one(on):
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    _run("board_change", board="المخزون", drop=["p2"])
    with active_user_profile_context(A):
        b = _board()
        assert b["current"] == 2 and [v["version"] for v in boards.versions(b["id"])] == [2, 1]
    back = _run("board_restore", board="المخزون")
    assert back["ok"] and back["restored_from"] == 1 and "١" in back["reply"]
    with active_user_profile_context(A):
        b = _board()
        assert b["current"] == 3 and _kinds() == ["table", "chart", "list"]
        assert boards.versions(b["id"])[0]["reason"] == "restore"


def test_restore_again_steps_further_back(on):
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    _run("board_change", board="المخزون", drop=["p3"])          # v2
    _run("board_change", board="المخزون", drop=["p2"])          # v3
    assert _run("board_restore", board="المخزون")["restored_from"] == 2
    again = _run("board_restore", board="المخزون")
    assert again["restored_from"] == 1 and _kinds() == ["table", "chart", "list"]
    oldest = _run("board_restore", board="المخزون")
    assert not oldest["ok"] and oldest["error"] == "no_old_version" and "١" in oldest["reply"]


def test_an_undo_never_gives_a_version_number_again(on):
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    _turn(ScriptedModel(tools_reply(call("board_change", board="المخزون", drop=["p2"])), text_reply("تم")), "بلا الرسم")
    assert _board()["current"] == 2
    _turn(ScriptedModel(tools_reply(call("undo")), text_reply("رجّعتها")), "تراجعي")
    assert _board()["current"] == 1 and _kinds() == ["table", "chart", "list"]
    _run("board_change", board="المخزون", rename="المحل")
    with active_user_profile_context(A):
        b = _board()
        assert b["current"] == 3 and [v["version"] for v in boards.versions(b["id"])] == [3, 2, 1]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_deleted_board_comes_back_by_name(on, language):
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    gone = _run("board_delete", language, board="المخزون")
    assert gone["ok"] and gone["reply"].endswith(lang.PHRASES["undo_hint"][language])
    with active_user_profile_context(A):
        assert boards.all_boards() == []
    back = _run("board_restore", language, board="المخزون")
    assert back["ok"] and "المخزون" in back["reply"]
    with active_user_profile_context(A):
        b = _board()
        assert b["current"] == 1 and boards.versions(b["id"])


def test_a_table_and_its_board_in_one_step_the_table_first(on):
    clients = {"name": "الزبائن", "fields": [{"name": "الاسم", "type": "text"}, {"name": "المبلغ", "type": "number"}]}
    page = call("board_create", "c1", title="الزبائن", pieces=[{"type": "table", "table": "الزبائن"}])
    made = ToolCall(id="c2", name="table_create", args=clients)
    state = _turn(ScriptedModel(tools_reply(page, made), text_reply("تم")), "اعمليلي صفحة للزبائن")
    assert state["tools_used"] == ["table_create", "board_create"]
    with active_user_profile_context(A):
        assert boards.find("الزبائن")["spec"]["pieces"][0]["source"]["table"] == tables.find("الزبائن")["id"]


def test_the_same_call_twice_in_a_turn_runs_once(on):
    ctx = TurnCtx(user_id="userA")
    first = _run("board_create", ctx=ctx, title="المخزون", pieces=STOCK_PIECES)
    second = _run("board_create", ctx=ctx, title="المخزون", pieces=STOCK_PIECES)
    assert first == second and first["ok"]
    with active_user_profile_context(A):
        assert len(boards.all_boards()) == 1


@pytest.mark.parametrize("language, claim", [("ar", "حطيتلك صفحة المخزون بصفحاتي ✅"),
                                             ("en", "I created the stock page for you ✅")])
def test_a_claimed_page_with_no_tool_is_taken_out(on, language, claim):
    words = "اعمليلي صفحة للمخزون" if language == "ar" else "make me a stock page"
    out = _turn(ScriptedModel(text_reply(claim)), words)
    assert "حطيت" not in out["final_response"] and "created" not in out["final_response"]


def test_table_change_names_the_boards_that_use_a_dropped_field(on):
    _run("board_create", title="صفحة الأسعار", pieces=[{"type": "table", "table": "المخزون", "columns": ["السعر"]}])
    for language, said in (("ar", "صفحة «صفحة الأسعار» كانت بتستعمل «السعر»"), ("en", "the «صفحة الأسعار» page used «السعر»")):
        out = _run("table_change", language, table="المخزون", drop_fields=["السعر"])
        assert out["ok"] and said in out["reply"], out["reply"]
        with active_user_profile_context(A):
            tables.change(tables.find("المخزون")["id"], add_fields=[{"name": "السعر", "type": "number"}])
            _run("board_change", board="صفحة الأسعار", change=[{"id": "p1", "type": "table", "table": "المخزون",
                                                                 "columns": ["السعر"]}])


def test_a_refusal_comes_back_with_its_kind_and_sentence(on):
    for language in ("ar", "en"):
        out = _run("board_create", language, title="x", pieces=[{"type": "map"}])
        assert not out["ok"] and out["refused"] == "bad_piece" and "«map»" in out["reply"]
        tool = _run("board_create", language, title="x", pieces=[
            {"type": "button", "label": "عبّي", "tool": "page_fill", "args": []}])
        assert not tool["ok"] and tool["refused"] == "bad_tool"


def test_the_rule_and_his_pages_are_in_the_prompt_only_with_the_switch(on, monkeypatch):
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    with active_user_profile_context(A):
        system = "\n\n".join(context.build_system("userA", "hi"))
        assert "board_create" in system and "«المخزون»" in system
        monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA"]}')
        assert "board_create" not in "\n\n".join(context.build_system("userA", "hi"))


def test_a_step_back_skips_what_an_undo_already_took_away(on):
    from app.blocks import changes
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    with active_user_profile_context(A), changes.recording("drop"):
        assert boards.save(_board()["id"], {**_board()["spec"], "pieces": _board()["spec"]["pieces"][:2]})
        assert changes.undo(changes.of_turn("drop"))
    assert _kinds() == ["table", "chart", "list"]
    _run("board_change", board="المخزون", add=[{"type": "heading", "text": "فوق"}])     # v3, made on v1
    back = _run("board_restore", board="المخزون")
    assert back["restored_from"] == 1 and _kinds() == ["table", "chart", "list"]


def test_a_step_count_that_is_no_number_is_refused_and_an_old_version_is_read_first(on):
    _run("board_create", title="المخزون", pieces=STOCK_PIECES)
    _run("board_change", board="المخزون", drop=["p2"])
    for bad in ({"steps": "كتير"}, {"to_version": "2x"}):
        out = _run("board_restore", board="المخزون", **bad)
        assert not out["ok"] and not out.get("broke") and _kinds() == ["table", "list"]
    old = _run("board_list", board="المخزون", version="١")
    assert old["read"] and [p["type"] for p in old["pieces"]] == ["table", "chart", "list"]
    assert not _run("board_list", board="المخزون", version=9)["ok"]
    assert _run("board_restore", board="المخزون", to_version="1")["restored_from"] == 1


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_page_with_nothing_on_it_yet_is_said_so(on, language):
    out = _run("board_create", language, title="فاضية", pieces=[])
    if out["ok"]:
        assert out["reply"].startswith(lang.PHRASES["board_made_empty"][language].format(title="فاضية"))
