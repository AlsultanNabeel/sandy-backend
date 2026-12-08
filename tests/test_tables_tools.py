"""The table tools (`brain/tools_tables.py`): what is new waits for his yes in the code, a
correction while it waits takes its place, every delete waits, the same call twice in a turn
runs once, a claim no table tool backs is taken out, undo and a step back take a write back, and
without the `tables` switch there is no tool, no rule and no answer. In both languages."""
from __future__ import annotations

import json
import uuid

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import tables
from app.brain import context, lang, loop, tools
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context

STOCK = {"name": "المخزون", "fields": [
    {"name": "الصنف", "type": "text"}, {"name": "الكمية", "type": "number", "unit": "كيلو"},
    {"name": "الحد الأدنى", "type": "number"}, {"name": "آخر شرا", "type": "date"}]}
def _made(args):
    from app.brain.model import ToolCall
    return ToolCall(id="c1", name="table_create", args=dict(args))


ON = '{"tables": ["userA"], "tasks": ["userA"]}'


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", ON)


def _run(tool, language="ar", confirmed=False, ctx=None, **args):
    with active_user_profile_context(A), lang.using(language):
        ctx = ctx or TurnCtx(user_id="userA")
        ctx.confirmed = confirmed
        return tools.execute(tool, args, ctx)


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA", source="web",
                             pending_state=pending, complete=model)


def _stock(*rows):
    with active_user_profile_context(A):
        t = tables.create(STOCK["name"], STOCK["fields"])
        tables.add_rows(t, [[{"field": "الصنف", "value": n}, {"field": "الكمية", "value": q},
                             {"field": "الحد الأدنى", "value": m}] for n, q, m in rows])
        return tables.get(t["id"])


def _rows():
    with active_user_profile_context(A):
        t = tables.all_tables()[0]
        return {r["text"]: r["values"] for r in tables.select(t, {})["rows"]}


def test_without_the_switch_no_tool_no_rule_and_404(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA"]}')
    assert "table_create" in {s["function"]["name"] for s in tools.openai_tools("userA")}
    assert "table_query" in {d["name"] for d in tools.declarations("userA")}
    for uid in ("userB", ""):
        assert not {"table_create"} & {s["function"]["name"] for s in tools.openai_tools(uid)}
    with active_user_profile_context(A):
        assert "table_create" in context.build_system("userA", "hi")
        monkeypatch.setenv("SANDY_FLAGS", "{}")
        assert "table_create" not in context.build_system("userA", "hi")
    off = _run("table_create", **STOCK)
    assert not off["ok"] and off["reply"] == lang.PHRASES["table_not_on"]["ar"]
    from app.api.voice_ws import memory
    assert "table_query" not in memory.session_context(history=[])


@pytest.mark.parametrize("language, yes", [("ar", "اه"), ("en", "yes")])
def test_a_table_waits_for_a_yes_and_is_made_on_it(brain_db, on, language, yes):  # noqa: F811
    words = "تابعي المخزون" if language == "ar" else "track my stock"
    state = _turn(ScriptedModel(tools_reply(_made(STOCK)), text_reply("؟")), words)
    assert state["pending_state"]
    assert "«المخزون»" in state["final_response"] and "الكمية (" in state["final_response"]
    with active_user_profile_context(A):
        assert tables.all_tables() == []
    done = _turn(ScriptedModel(text_reply("ok")), yes, state["pending_state"])
    assert done["pending_state"] is None
    with active_user_profile_context(A):
        assert [t["name"] for t in tables.all_tables()] == ["المخزون"]


def test_nothing_is_written_before_the_yes(brain_db, on):  # noqa: F811
    asked = _run("table_create", **STOCK, rows=[[{"field": "الصنف", "value": "برازيلي"}]])
    assert asked["needs_confirmation"] and "١" not in asked["summary"]
    assert brain_db[tables.TABLES].count_documents({}) == 0
    assert brain_db[tables.ROWS].count_documents({}) == 0


def test_a_second_create_while_waiting_takes_the_first_ones_place(brain_db, on):  # noqa: F811
    first = _turn(ScriptedModel(tools_reply(_made(STOCK)), text_reply("")), "تابعي المخزون")
    priced = {**STOCK, "fields": [*STOCK["fields"], {"name": "السعر", "type": "number"}]}
    second = _turn(ScriptedModel(tools_reply(_made(priced)), text_reply("")),
                   "زيدي حقل السعر", first["pending_state"])
    steps = second["pending_state"]["steps"]
    assert len(steps) == 1 and "السعر" in steps[0]["summary"]
    assert second["final_response"].count("؟") == 1 and "السعر" in second["final_response"]
    _turn(ScriptedModel(text_reply("ok")), "اه", second["pending_state"])
    with active_user_profile_context(A):
        assert [f["name"] for f in tables.all_tables()[0]["fields"]][-1] == "السعر"


def test_every_row_delete_waits_for_a_yes(brain_db, on):  # noqa: F811
    _stock(("رز", 3, 5), ("سكر", 12, 5))
    asked = _run("table_rows_delete", table="المخزون", match_text="رز")
    assert asked.get("needs_confirmation") and "«رز»" in asked["summary"]
    assert set(_rows()) == {"رز", "سكر"}
    state = _turn(ScriptedModel(tools_reply(call("table_rows_delete", table="المخزون", match_text="رز")),
                                text_reply("")), "احذفي الرز من المخزون")
    assert set(_rows()) == {"رز", "سكر"}
    _turn(ScriptedModel(text_reply("ok")), "اه", state["pending_state"])
    assert set(_rows()) == {"سكر"}


def test_a_bulk_update_waits_for_a_yes(brain_db, on):  # noqa: F811
    _stock(*[(f"ص{n}", n, 1) for n in range(7)])
    asked = _run("table_rows_update", table="المخزون", where=[{"field": "الكمية", "op": "gte", "value": "0"}],
                 set=[{"field": "الحد الأدنى", "value": "2"}])
    assert asked.get("needs_confirmation") and len(asked["ids"]) == 7
    assert {v["f3"] for v in _rows().values()} == {1}
    few = _run("table_rows_update", table="المخزون", match_text="ص1", set=[{"field": "الحد الأدنى", "value": "2"}])
    assert few["ok"] and _rows()["ص1"]["f3"] == 2


def test_a_restore_waits_for_a_yes(brain_db, on):  # noqa: F811
    _stock(("برازيلي", 12, 5))
    _run("table_rows_update", table="المخزون", match_text="برازيلي", add=[{"field": "الكمية", "value": "10"}])
    asked = _run("table_restore", table="المخزون")
    assert asked.get("needs_confirmation") and "٢٢" in asked["summary"] and "١٢" in asked["summary"]
    assert _rows()["برازيلي"]["f2"] == 22
    with lang.using("en"):
        pass
    done = _run("table_restore", confirmed=True, table="المخزون")
    assert done["ok"] and _rows()["برازيلي"]["f2"] == 12


def test_restore_goes_back_one_step_from_the_log(brain_db, on):  # noqa: F811
    _stock(("برازيلي", 12, 5))
    for n in ("10", "5"):
        _run("table_rows_update", table="المخزون", match_text="برازيلي", add=[{"field": "الكمية", "value": n}])
    assert _rows()["برازيلي"]["f2"] == 27
    _run("table_restore", confirmed=True, table="المخزون")
    assert _rows()["برازيلي"]["f2"] == 22
    _run("table_restore", confirmed=True, table="المخزون")
    assert _rows()["برازيلي"]["f2"] == 12
    # Nothing older than its making: «ما عندي نسخة أقدم».
    _run("table_restore", confirmed=True, table="المخزون")
    last = _run("table_restore", confirmed=True, table="المخزون")
    assert not last["ok"] and last["reply"] == lang.PHRASES["table_no_old_version"]["ar"]


@pytest.mark.parametrize("language, name, said", [("ar", "المصاريف الشهرية", "المصاريف الشهرية"),
                                                   ("en", "Monthly expenses", "monthly expenses")])
def test_a_dropped_table_comes_back_by_its_name(brain_db, on, language, name, said):  # noqa: F811
    with active_user_profile_context(A):
        t = tables.create(name, STOCK["fields"])
        tables.drop(t["id"])
    asked = _run("table_restore", language=language, table=said)
    assert asked.get("needs_confirmation")
    assert lang.PHRASES["table_restore_undrop"][language] in asked["summary"]
    with active_user_profile_context(A):
        assert tables.get(t["id"]) is None
    done = _run("table_restore", language=language, confirmed=True, table=said)
    assert done["ok"] and done["reply"] == lang.PHRASES["table_restored"][language].format(name=name)
    with active_user_profile_context(A):
        assert tables.get(t["id"])["name"] == name


def test_the_newest_dropped_of_one_name_comes_back(brain_db, on):  # noqa: F811
    with active_user_profile_context(A):
        old = tables.create("المصاريف", STOCK["fields"])
        tables.drop(old["id"])
        new = tables.create("المصاريف", STOCK["fields"][:1])
        tables.drop(new["id"])
    assert _run("table_restore", confirmed=True, table="المصاريف")["ok"]
    with active_user_profile_context(A):
        assert tables.get(new["id"]) and tables.get(old["id"]) is None


def test_a_live_table_is_restored_before_a_dropped_one_of_its_name(brain_db, on):  # noqa: F811
    with active_user_profile_context(A):
        gone = tables.create("المخزون", STOCK["fields"])
        tables.drop(gone["id"])
    _stock(("برازيلي", 12, 5))
    out = _run("table_restore", confirmed=True, table="المخزون")
    assert out["ok"]
    with active_user_profile_context(A):
        assert tables.get(gone["id"]) is None and len(tables.all_tables()) == 1


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_restore_of_a_name_matching_nothing_says_so(brain_db, on, language):  # noqa: F811
    with active_user_profile_context(A):
        tables.drop(tables.create("المصاريف", STOCK["fields"])["id"])
    out = _run("table_restore", language=language, confirmed=True, table="الرواتب")
    assert not out["ok"] and out["refused"] == "not_found" and "«الرواتب»" in out["reply"]
    assert out["reply"].startswith(lang.PHRASES["table_missing"][language].split("«")[0])


def test_the_same_increment_twice_in_a_turn_runs_once(brain_db, on):  # noqa: F811
    _stock(("برازيلي", 12, 5))
    add = call("table_rows_update", table="المخزون", match_text="برازيلي",
               add=[{"field": "الكمية", "value": "10"}])
    _turn(ScriptedModel(tools_reply(add), tools_reply(call("table_rows_update", "c2", **add.args)),
                        text_reply("تم")), "زيدي عشرة كيلو برازيلي")
    assert _rows()["برازيلي"]["f2"] == 22


def test_a_resend_runs_no_table_tool_again(brain_db, on, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.features import usage_store
    _stock(("برازيلي", 12, 5))
    real = loop.run_turn
    add = call("table_rows_update", table="المخزون", match_text="برازيلي", add=[{"field": "الكمية", "value": "10"}])
    monkeypatch.setattr(loop, "run_turn", lambda message, **kw: real(
        message, **kw, complete=ScriptedModel(tools_reply(add), text_reply("تم"))))
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    client = create_app(mongo_db=brain_db).test_client()
    body = {"message": "زيدي عشرة كيلو برازيلي", "client_msg_id": uuid.uuid4().hex}
    headers = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    assert client.post("/api/agent", json=body, headers=headers).status_code == 200
    assert client.post("/api/agent", json=body, headers=headers).status_code == 200
    assert _rows()["برازيلي"]["f2"] == 22


@pytest.mark.parametrize("language, claim", [("ar", "ضفت «برازيلي» للمخزون ✅"),
                                             ("en", "Added «برازيلي» to your stock ✅")])
def test_a_claimed_add_with_no_table_tool_is_taken_out(brain_db, on, language, claim):  # noqa: F811
    _stock(("رز", 3, 5))
    words = "ضيفي برازيلي للمخزون" if language == "ar" else "add Brazilian to the stock"
    out = _turn(ScriptedModel(text_reply(claim)), words)
    assert "ضفت" not in out["final_response"] and "Added" not in out["final_response"]


def test_undo_takes_back_a_table_write(brain_db, on):  # noqa: F811
    _stock(("برازيلي", 12, 5))
    _turn(ScriptedModel(tools_reply(call("table_rows_update", table="المخزون", match_text="برازيلي",
                                         add=[{"field": "الكمية", "value": "10"}])), text_reply("تم")),
          "زيدي عشرة كيلو برازيلي")
    assert _rows()["برازيلي"]["f2"] == 22
    _turn(ScriptedModel(tools_reply(call("undo")), text_reply("رجّعتها")), "تراجعي")
    assert _rows()["برازيلي"]["f2"] == 12
    with active_user_profile_context(A):
        assert tables.all_tables()[0]["rows"] == 1


@pytest.mark.parametrize("language, said", [("ar", "«الكمية» لازم يكون رقم"), ("en", "«الكمية» needs a number")])
def test_a_wrong_type_is_refused_with_a_question(brain_db, on, language, said):  # noqa: F811
    _stock(("سكر", 12, 5))
    out = _run("table_rows_update", language, table="المخزون", match_text="سكر",
               set=[{"field": "الكمية", "value": "كتير"}])
    assert not out["ok"] and out["refused"] == "bad_type" and said in out["reply"]
    assert "bad_number" not in out["reply"] and _rows()["سكر"]["f2"] == 12


def test_a_query_gives_the_codes_numbers_and_compares_two_fields(brain_db, on):  # noqa: F811
    _stock(("برازيلي", 3, 5), ("كولومبي", 12, 5), ("رز", 5, 5))
    low = _run("table_query", table="المخزون",
               where=[{"field": "الكمية", "op": "lte", "than_field": "الحد الأدنى"}])
    assert sorted(r["text"] for r in low["rows"]) == ["برازيلي", "رز"] and low["count"] == 2
    assert low["rows"][0]["values"]["الكمية"] in (3, 5) and "rev" not in json.dumps(low)
    total = _run("table_query", table="المخزون", aggregate={"op": "sum", "field": "الكمية"})
    assert total["value"] == 20


def test_export_is_csv_with_a_bom_and_his_field_names(brain_db, on):  # noqa: F811
    from app.features import attachments
    _stock(("برازيلي", 3, 5))
    ctx = TurnCtx(user_id="userA")
    out = _run("table_export", ctx=ctx, table="المخزون")
    assert out["ok"] and ctx.artifacts["files"][0]["name"] == "المخزون.csv"
    with active_user_profile_context(A):
        data = bytes(attachments.get(out["file"])["data"])
    assert data.startswith("﻿".encode()) and "الصنف,الكمية".encode() in data
    spoken = _run("table_export", ctx=TurnCtx(user_id="userA", source="voice"), table="المخزون")
    assert spoken["reply"] == lang.PHRASES["table_export_voice"]["ar"]


def test_an_export_in_the_chat_comes_back_as_its_file(brain_db, on, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.features import usage_store
    _stock(("برازيلي", 3, 5))
    real = loop.run_turn
    made = call("table_export", table="المخزون")
    monkeypatch.setattr(loop, "run_turn", lambda message, **kw: real(
        message, **kw, complete=ScriptedModel(tools_reply(made), text_reply("هاد الملف"))))
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    client = create_app(mongo_db=brain_db).test_client()
    headers = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    out = client.post("/api/agent", json={"message": "صدّري المخزون"}, headers=headers).get_json()
    assert [(f["kind"], f["name"], f["mime"]) for f in out["files"]] == [("file", "المخزون.csv", "text/csv")]
    assert client.get(f"/api/attachments/{out['files'][0]['id']}/file", headers=headers).status_code == 200


@pytest.mark.parametrize("language", ["ar", "en"])
def test_she_knows_his_tables_and_their_fields_every_turn(brain_db, on, monkeypatch, language):  # noqa: F811
    _stock(("رز", 3, 5))
    with active_user_profile_context(A), lang.using(language):
        said = context.build_system("userA", "شو قرب يخلص؟")
        assert "«المخزون»" in said and "الحد الأدنى" in said and context.tables_block() in said
        monkeypatch.setenv("SANDY_FLAGS", "{}")
        assert "«المخزون»" not in context.build_system("userA", "شو قرب يخلص؟")


@pytest.mark.parametrize("language, said", [("ar", "وصلت لـ1 جدول"), ("en", "reached 1 tables")])
def test_her_undo_past_his_limit_says_so_and_puts_nothing_back(brain_db, on, monkeypatch, language, said):  # noqa: F811
    from app import config
    from app.blocks import changes
    with active_user_profile_context(A):
        t = tables.create("المخزون", STOCK["fields"])
        with changes.recording("turn-1"):
            tables.drop(t["id"])
    monkeypatch.setattr(config, "TABLES_MAX", 1)
    with active_user_profile_context(A):
        tables.create("الزباين", STOCK["fields"])
    out = _run("undo", language=language)
    assert out["ok"] is False and said in out["reply"]
    with active_user_profile_context(A):
        assert tables.get(t["id"]) is None and changes.of_turn("turn-1")
