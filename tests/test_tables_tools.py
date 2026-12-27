"""The table tools (`brain/tools_tables.py`): what can be undone is done at once and said, a
big delete (the table, every row, more than five) waits for his yes in the code, the same call twice in a turn
runs once, a claim no table tool backs is taken out, undo and a step back take a write back, and
without the `tables` switch there is no tool, no rule and no answer. In both languages."""
from __future__ import annotations

import json
import uuid

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import changes, table_query, tables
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


def _run(tool, language="ar", ctx=None, **args):
    with active_user_profile_context(A), lang.using(language):
        return tools.execute(tool, args, ctx or TurnCtx(user_id="userA"))


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA",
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
        return {r["text"]: r["values"] for r in table_query.select(t, {})["rows"]}


def test_without_the_switch_no_tool_no_rule_and_404(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA"]}')
    assert "table_create" in {s["function"]["name"] for s in tools.openai_tools("userA")}
    assert "table_query" in {d["name"] for d in tools.declarations("userA")}
    for uid in ("userB", ""):
        assert not {"table_create"} & {s["function"]["name"] for s in tools.openai_tools(uid)}
    with active_user_profile_context(A):
        assert "table_create" in "\n\n".join(context.build_system("userA", "hi"))
        monkeypatch.setenv("SANDY_FLAGS", "{}")
        assert "table_create" not in "\n\n".join(context.build_system("userA", "hi"))
    off = _run("table_create", **STOCK)
    assert not off["ok"] and off["reply"] == lang.PHRASES["table_not_on"]["ar"]
    from app.api.voice_ws import memory
    assert "table_query" not in memory.session_context(history=[])


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_table_is_made_at_once_with_its_fields_said(brain_db, on, language):  # noqa: F811
    words = "تابعي المخزون" if language == "ar" else "track my stock"
    model = ScriptedModel(tools_reply(_made(STOCK)), text_reply("ok"))
    state = _turn(model, words)
    assert not state["pending_state"]
    said = json.loads(model.seen[1][-1]["content"])["reply"]
    assert "«المخزون»" in said and "الكمية (" in said
    with active_user_profile_context(A):
        assert [t["name"] for t in tables.all_tables()] == ["المخزون"]


def test_rows_given_with_it_are_put_in_and_counted(brain_db, on):  # noqa: F811
    made = _run("table_create", **STOCK, rows=[[{"field": "الصنف", "value": "برازيلي"}]])
    assert made["ok"] and made["reply"].endswith(lang.PHRASES["undo_hint"]["ar"])
    assert brain_db[tables.ROWS].count_documents({}) == 1


def test_a_second_create_of_the_same_name_is_refused_and_a_field_is_added_by_a_change(brain_db, on):  # noqa: F811
    _run("table_create", **STOCK)
    again = _run("table_create", **STOCK)
    assert not again["ok"]
    added = _run("table_change", table="المخزون", add_fields=[{"name": "السعر", "type": "number"}])
    assert added["ok"] and "السعر" in added["reply"]
    with active_user_profile_context(A):
        assert [f["name"] for f in tables.all_tables()[0]["fields"]][-1] == "السعر"


def test_a_few_rows_go_at_once_and_a_big_delete_waits_for_a_yes(brain_db, on):  # noqa: F811
    _stock(*[(f"ص{n}", n, 1) for n in range(8)])
    one = _run("table_rows_delete", table="المخزون", match_text="ص1")
    assert one["ok"] and "ص1" not in _rows() and one["reply"].endswith(lang.PHRASES["undo_hint"]["ar"])
    # More than BULK_ROWS in one turn, in one call or several, waits.
    ctx = TurnCtx(user_id="userA")
    for n in (2, 3, 4, 5, 6):
        assert _run("table_rows_delete", ctx=ctx, table="المخزون", match_text=f"ص{n}")["ok"]
    sixth = _run("table_rows_delete", ctx=ctx, table="المخزون", match_text="ص7")
    assert sixth.get("needs_confirmation") and "ص7" in _rows()
    # Every row, by the flag or by a filter that leaves none, waits too.
    everything = _run("table_rows_delete", table="المخزون", everything=True)
    assert everything.get("needs_confirmation")
    emptied = _run("table_rows_delete", table="المخزون", where=[{"field": "الكمية", "op": "gte", "value": "0"}])
    assert emptied.get("needs_confirmation") and set(_rows()) == {"ص0", "ص7"}
    state = _turn(ScriptedModel(tools_reply(call("table_rows_delete", table="المخزون", everything=True)),
                                text_reply("")), "فضّي المخزون")
    _turn(ScriptedModel(text_reply("ok")), "اه", state["pending_state"])
    assert _rows() == {}


def test_a_bulk_update_is_done_at_once(brain_db, on):  # noqa: F811
    _stock(*[(f"ص{n}", n, 1) for n in range(7)])
    done = _run("table_rows_update", table="المخزون", where=[{"field": "الكمية", "op": "gte", "value": "0"}],
                set=[{"field": "الحد الأدنى", "value": "2"}])
    assert done["ok"] and {v["f3"] for v in _rows().values()} == {2}


def test_a_restore_is_done_at_once_and_says_what_went_back(brain_db, on):  # noqa: F811
    _stock(("برازيلي", 12, 5))
    _run("table_rows_update", table="المخزون", match_text="برازيلي", add=[{"field": "الكمية", "value": "10"}])
    done = _run("table_restore", table="المخزون")
    assert done["ok"] and _rows()["برازيلي"]["f2"] == 12
    assert "٢٢" in done["reply"] and "١٢" in done["reply"]


def test_restore_goes_back_one_step_from_the_log(brain_db, on):  # noqa: F811
    _stock(("برازيلي", 12, 5))
    for n in ("10", "5"):
        _run("table_rows_update", table="المخزون", match_text="برازيلي", add=[{"field": "الكمية", "value": n}])
    assert _rows()["برازيلي"]["f2"] == 27
    _run("table_restore", table="المخزون")
    assert _rows()["برازيلي"]["f2"] == 22
    _run("table_restore", table="المخزون")
    assert _rows()["برازيلي"]["f2"] == 12
    # Nothing older than its making: «ما عندي نسخة أقدم».
    _run("table_restore", table="المخزون")
    last = _run("table_restore", table="المخزون")
    assert not last["ok"] and last["reply"] == lang.PHRASES["table_no_old_version"]["ar"]


@pytest.mark.parametrize("language, name, said", [("ar", "المصاريف الشهرية", "المصاريف الشهرية"),
                                                   ("en", "Monthly expenses", "monthly expenses")])
def test_a_dropped_table_comes_back_by_its_name(brain_db, on, language, name, said):  # noqa: F811
    with active_user_profile_context(A):
        t = tables.create(name, STOCK["fields"])
        tables.drop(t["id"])
    done = _run("table_restore", language=language, table=said)
    assert done["ok"] and not done.get("needs_confirmation")
    assert lang.PHRASES["table_restore_undrop"][language] in done["reply"]
    assert lang.PHRASES["undo_hint"][language] in done["reply"]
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
        message, **{**kw, "complete": ScriptedModel(tools_reply(add), text_reply("تم"))}))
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
        message, **{**kw, "complete": ScriptedModel(tools_reply(made), text_reply("هاد الملف"))}))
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
        said = "\n\n".join(context.build_system("userA", "شو قرب يخلص؟"))
        assert "«المخزون»" in said and "الحد الأدنى" in said and context.tables_block() in said
        monkeypatch.setenv("SANDY_FLAGS", "{}")
        assert "«المخزون»" not in "\n\n".join(context.build_system("userA", "شو قرب يخلص؟"))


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


# 9 Dec 2026: a new spending row is added without a question; only the same day and about the
# same amount is asked about, and «another one» adds it.
def test_a_new_spending_row_is_added_and_the_same_one_is_asked_about(brain_db, on):  # noqa: F811
    spend = [{"name": "البيان", "type": "text"}, {"name": "المبلغ", "type": "number"},
             {"name": "التاريخ", "type": "date"}]
    _run("table_create", name="المصاريف", fields=spend)

    def row(amount, day):
        return [[{"field": "البيان", "value": "صيدلية"}, {"field": "المبلغ", "value": amount},
                 {"field": "التاريخ", "value": day}]]

    assert _run("table_rows_add", table="المصاريف", rows=row("75", "yesterday"))["ok"]
    added = _run("table_rows_add", table="المصاريف", rows=row("25", "today"))
    assert added["ok"] and not added.get("existing")
    again = _run("table_rows_add", table="المصاريف", rows=row("25", "today"))
    assert not again["ok"] and again["existing"] and "anyway" in again["error"]
    another = _run("table_rows_add", table="المصاريف", rows=row("25", "today"), anyway=True)
    assert another["ok"] and len(_rows_all()) == 3


@pytest.mark.parametrize("language, pinned, unpinned", [
    ("ar", "صار «التاريخ» العمود الثابت أول الجدول", "صار أول عمود رقم الصف"),
    ("en", "«التاريخ» is now the pinned first column", "the first column is now the row's number")])
def test_he_pins_a_column_by_talk_and_takes_it_back(brain_db, on, language, pinned, unpinned):  # noqa: F811
    spend = [{"name": "البيان", "type": "text"}, {"name": "المبلغ", "type": "number"},
             {"name": "التاريخ", "type": "date"}]
    _run("table_create", language, name="المصاريف", fields=spend)
    put = _run("table_change", language, table="المصاريف", pinned="التاريخ")
    assert put["ok"] and pinned in put["reply"]
    back = _run("table_change", language, table="المصاريف", pinned="#")
    assert back["ok"] and unpinned in back["reply"]
    with active_user_profile_context(A):
        assert tables.all_tables()[0]["pinned"] == ""


def _rows_all():
    with active_user_profile_context(A):
        t = tables.all_tables()[0]
        return table_query.select(t, {})["rows"]


def test_a_row_added_beside_one_of_its_name_tells_of_it(brain_db, on):  # noqa: F811
    _run("table_create", name="المخزن", fields=[{"name": "الصنف", "type": "text"}, {"name": "الكمية", "type": "number"},
                                                {"name": "التاريخ", "type": "date"}])

    def row(name, amount, day):
        return [[{"field": "الصنف", "value": name}, {"field": "الكمية", "value": amount},
                 {"field": "التاريخ", "value": day}]]

    assert "same_name" not in _run("table_rows_add", table="المخزن", rows=row("موز", "20", "yesterday"))
    more = _run("table_rows_add", table="المخزن", rows=row("موز", "10", "today"))
    assert more["ok"] and [r["values"]["الكمية"] for r in more["same_name"]] == [20]


def test_a_step_back_is_one_request_with_all_it_changed(brain_db, on):  # noqa: F811
    with changes.recording("made"):
        _stock(("برازيلي", 12, 5))
    for turn, names in (("first", ("هندي", "يمني")), ("second", ("حبشي", "كيني", "كولومبي"))):
        with changes.recording(turn):
            _run("table_rows_add", table="المخزون", rows=[[{"field": "الصنف", "value": n}] for n in names])
    back = _run("table_restore", table="المخزون")
    assert back["changed"] == 3 and set(_rows()) == {"برازيلي", "هندي", "يمني"}
    _run("table_restore", table="المخزون")
    assert set(_rows()) == {"برازيلي"}
    # The rows it was made with are the table itself.
    last = _run("table_restore", table="المخزون")
    assert not last["ok"] and set(_rows()) == {"برازيلي"}


@pytest.mark.parametrize("steps", ["one step", "a step each"])
def test_a_sum_asked_for_again_after_a_change_counts_it(brain_db, on, steps):  # noqa: F811
    """27 Dec: «the sum, make Ahmad's accepted, and count again» gave 900 twice, not 1300: both sums
    ran at once before the change, and the second was the first one's answer kept."""
    _stock(("أحمد", 400, 1), ("سارة", 900, 2))
    ask = {"table": "المخزون", "where": [{"field": "الحد الأدنى", "op": "eq", "value": "2"}],
           "aggregate": {"op": "sum", "field": "الكمية"}}
    calls = [call("table_query", "q1", **ask),
             call("table_rows_update", "u1", table="المخزون", match_text="أحمد",
                  set=[{"field": "الحد الأدنى", "value": "2"}]),
             call("table_query", "q2", **ask)]
    model = ScriptedModel(*([tools_reply(*calls)] if steps == "one step" else map(tools_reply, calls)),
                          text_reply("كان تسعمية وصار ألف وتلتمية"))
    _turn(model, "قديش مجموع المقبولة؟ وغيّري أحمد لمقبول واحسبيها من جديد")
    said = {m["tool_call_id"]: m["content"] for m in model.seen[-1] if m.get("role") == "tool"}
    assert "900" in said["q1"] and "1300" not in said["q1"]
    assert "1300" in said["q2"], said["q2"]


def test_a_page_and_an_expense_are_read_after_what_changes_them(brain_db, on, monkeypatch):  # noqa: F811
    """The same for his spending, lists, tasks and the devices: one step, in the order written."""
    log = []
    for name in ("summarize", "recall", "remember", "list_add", "task_list", "task_create", "web_search"):
        monkeypatch.setitem(tools.HANDLERS, name, lambda args, ctx, n=name: log.append(n) or {"ok": True, "text": n})
    order = ["summarize", "recall", "remember", "summarize", "recall", "list_add", "recall", "task_create", "task_list"]
    _turn(ScriptedModel(tools_reply(*(call(n, f"c{i}") for i, n in enumerate(order))), text_reply("هيك")), "كم صرفت؟")
    assert [sorted(log[a:b]) for a, b in ((0, 2), (3, 5))] == [["recall", "summarize"]] * 2
    assert [log[i] for i in (2, 5, 6, 7, 8)] == ["remember", "list_add", "recall", "task_create", "task_list"]


def _spending():
    with active_user_profile_context(A):
        return tables.create("المصاريف الشهرية", [{"name": "البند", "type": "text"},
                                                  {"name": "المبلغ", "type": "number"}])


ROW = {"table": "المصاريف الشهرية",
       "rows": [[{"field": "البند", "value": "مواصلات"}, {"field": "المبلغ", "value": "120"}]]}


def _spent_then_row(message, **ctx):
    ctx = TurnCtx(user_id="userA", message=message, **ctx)
    kept = _run("remember", ctx=ctx, kind="expense", text="مواصلات", data={"amount": 120, "currency": "ILS"})
    assert kept["ok"], kept
    return _run("table_rows_add", ctx=ctx, **ROW)


def test_an_expense_is_not_put_in_his_table_unasked(brain_db, on):  # noqa: F811
    """27 Dec: one expense of three went into «المصاريف الشهرية», and he did not know what it was."""
    _spending()
    out = _spent_then_row("صرفت 120 شيكل مواصلات")
    assert not out["ok"] and "reply" not in out
    assert _rows() == {}


@pytest.mark.parametrize("line", ["صرفت 120 شيكل مواصلات، سجليها بالجدول كمان",
                                  "صرفت 120 شيكل مواصلات، حطيها بالمصاريف الشهرية"])
def test_it_is_when_he_asks(brain_db, on, line):  # noqa: F811
    _spending()
    assert _spent_then_row(line)["ok"]
    assert list(_rows()) == ["مواصلات"]


def test_it_is_when_a_rule_of_his_says_so(brain_db, on, monkeypatch):  # noqa: F811
    from app.features import rules_store
    monkeypatch.setattr(rules_store, "active", lambda: [{"text": "كل مصروف سجليه بجدول المصاريف الشهرية"}])
    _spending()
    assert _spent_then_row("صرفت 120 شيكل مواصلات")["ok"]


def test_a_row_of_another_table_is_as_before(brain_db, on):  # noqa: F811
    _stock()
    ctx = TurnCtx(user_id="userA", message="اشتريت 3 كيلو برازيلي ب 120 شيكل")
    _run("remember", ctx=ctx, kind="expense", text="برازيلي", data={"amount": 120, "currency": "ILS"})
    assert _run("table_rows_add", ctx=ctx, table="المخزون", rows=[
        [{"field": "الصنف", "value": "برازيلي"}, {"field": "الكمية", "value": "3"},
         {"field": "الحد الأدنى", "value": "120"}]])["ok"]
