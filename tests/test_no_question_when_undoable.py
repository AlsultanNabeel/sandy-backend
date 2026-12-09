"""The owner's decision of 8 Dec 2026: no «متأكد؟» on anything that can be undone. It is done at
once, said, and «تراجعي» offered (and works: rules and skills are kept for undo too). The yes
question stays only for what cannot come back: a whole table dropped, a list or a table emptied,
more than five rows deleted at once, a form sent. A request whose first part still asks goes on
with the rest after his yes, and the model's own words about the waiting step are never said
next to our question. In both languages."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, system_of, text_reply, tools_reply  # noqa: F401

from app.blocks import changes, items, tables, tasks
from app.brain import lang, loop, tools
from app.brain.ctx import TurnCtx
from app.brain.model import ToolCall
from app.features import rules_store
from app.features import skill_store as S
from app.utils.user_profiles import active_user_profile_context

FLAGS = '{"rules": ["userA"], "skills": ["userA"], "tables": ["userA"], "tasks": ["userA"]}'
NEWS = {"name": "ملخص الأخبار", "description": "أهم خمس أخبار اليوم",
        "steps": [{"text": "دوّري على أخبار اليوم", "tool": "web_search"}]}
STOCK = {"name": "المخزون", "fields": [{"name": "الصنف", "type": "text"},
                                      {"name": "الكمية", "type": "number"}]}


@pytest.fixture
def on(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    # Each change a moment after the last, as his turns are: undo takes the newest.
    from datetime import timedelta

    from app.blocks import _base
    real, ticks = _base.now, iter(range(1, 10 ** 6))
    monkeypatch.setattr(_base, "now", lambda: real() + timedelta(milliseconds=next(ticks)))


def _run(name, /, language="ar", turn="t1", message="", **args):
    with active_user_profile_context(A), lang.using(language), changes.recording(turn):
        return tools.execute(name, args, TurnCtx(user_id="userA", turn_id=turn, message=message))


def _undo(language="ar"):
    with active_user_profile_context(A), lang.using(language):
        return tools.execute("undo", {}, TurnCtx(user_id="userA", turn_id="later"))


def _done(out, language):
    assert out["ok"] and not out.get("needs_confirmation"), out
    assert out["reply"].endswith(lang.PHRASES["undo_hint"][language]), out["reply"]


def _in(fn):
    with active_user_profile_context(A):
        return fn()


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_rule_is_saved_at_once_and_undo_takes_it_back(on, language):
    _done(_run("rule_save", language, text="ردود قصيرة"), language)
    assert [r["text"] for r in _in(rules_store.listed)] == ["ردود قصيرة"]
    assert _undo(language)["ok"] and _in(rules_store.listed) == []


def test_a_rule_changed_or_forgotten_at_once_comes_back_by_undo(on):
    _run("rule_save", text="ردود قصيرة")
    _done(_run("rule_update", turn="t2", match_text="ردود قصيرة", text="ردود قصيرة جداً"), "ar")
    assert _undo()["ok"] and _in(rules_store.listed)[0]["text"] == "ردود قصيرة"
    _done(_run("rule_delete", turn="t3", match_text="ردود قصيرة"), "ar")
    assert _in(rules_store.listed) == []
    assert _undo()["ok"] and _in(rules_store.listed)[0]["text"] == "ردود قصيرة"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_skill_is_written_at_once_and_undo_takes_it_back(on, language):
    out = _run("skill_write", language, **NEWS)
    _done(out, language)
    assert "web_search" not in out["reply"] and "أهم خمس أخبار اليوم" in out["reply"]
    assert [s["status"] for s in _in(S.all_skills)] == [S.ACTIVE]
    assert _undo(language)["ok"] and _in(S.all_skills) == []


def test_a_skill_edited_rolled_back_or_deleted_comes_back_by_undo(on):
    _run("skill_write", **NEWS)
    sid = _in(S.all_skills)[0]["_id"]
    _done(_run("skill_update", turn="t2", match_text="ملخص الأخبار", description="تلات أخبار"), "ar")
    assert _in(lambda: S.get(sid))["current"] == 2
    assert _undo()["ok"]
    assert _in(lambda: S.get(sid))["current"] == 1 and _in(lambda: S.version(sid, 2)) is None
    deleted = _run("skill_delete", turn="t3", message="احذفي مهارة ملخص الأخبار", match_text="ملخص الأخبار")
    _done(deleted, "ar")
    assert _in(S.all_skills) == []
    assert _undo()["ok"]
    assert _in(lambda: S.get(sid))["name"] == "ملخص الأخبار" and _in(lambda: S.version(sid, 1))


def test_a_skill_is_deleted_only_on_his_words(on):
    _run("skill_write", **NEWS)
    out = _run("skill_delete", turn="t2", message="وقّفي المهارة", match_text="ملخص الأخبار")
    assert not out.get("ok") and len(_in(S.all_skills)) == 1


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_table_is_made_and_changed_at_once_and_undo_takes_each_back(on, language):
    made = _run("table_create", language, **STOCK)
    _done(made, language)
    assert "الكمية" in made["reply"]
    changed = _run("table_change", language, turn="t2", table="المخزون",
                   add_fields=[{"name": "السعر", "type": "number"}])
    _done(changed, language)
    assert "السعر" in changed["reply"]
    assert _undo(language)["ok"]
    assert [f["name"] for f in _in(tables.all_tables)[0]["fields"]] == ["الصنف", "الكمية"]
    assert _undo(language)["ok"] and _in(tables.all_tables) == []


def test_a_few_rows_are_deleted_at_once_and_a_big_delete_still_asks(on):
    with active_user_profile_context(A):
        t = tables.create(STOCK["name"], STOCK["fields"])
        tables.add_rows(t, [[{"field": "الصنف", "value": f"صنف {n}"}, {"field": "الكمية", "value": "1"}]
                            for n in range(8)])
    _done(_run("table_rows_delete", table="المخزون", match_text="صنف 0"), "ar")
    assert _undo()["ok"]
    many = _run("table_rows_delete", turn="t2", table="المخزون", ids=[
        r["id"] for r in _in(lambda: tables.select(tables.all_tables()[0], {})["rows"])])
    assert many.get("needs_confirmation")
    emptied = _run("table_rows_delete", turn="t3", table="المخزون", everything=True)
    assert emptied.get("needs_confirmation")
    dropped = _run("table_change", turn="t4", table="المخزون", drop_table=True)
    assert dropped.get("needs_confirmation") and _in(tables.all_tables)
    # More than five rows changed at once is no delete: done, and undone.
    _done(_run("table_rows_update", turn="t5", table="المخزون",
               where=[{"field": "الكمية", "op": "eq", "value": "1"}], set=[{"field": "الكمية", "value": "2"}]), "ar")


def test_a_list_emptied_or_six_rows_deleted_still_ask_but_six_finished_do_not(on):
    with active_user_profile_context(A):
        for n in range(6):
            items.add("shopping", f"غرض {n}")
    finished = _run("list_update", list="shopping", match_text="غرض", all_matching=True, done=True)
    assert finished["ok"] and not finished.get("needs_confirmation")
    assert _undo()["ok"]
    emptied = _run("list_delete", turn="t2", list="shopping", everything=True)
    assert emptied.get("needs_confirmation") and len(_in(lambda: items.match_pool("shopping", done=False))) == 6


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_task_is_made_at_once_and_undo_takes_it_back(on, language, monkeypatch):
    from app.brain import task_runner
    monkeypatch.setattr(task_runner, "start", lambda tid, uid: None)
    out = _run("task_create", language, title="مشاريع مستقل", instructions="تابعي مشاريع مستقل، وإذا في مشروع حلو ادفعي العربون",
               every_minutes=60, check_tool="web_search", check_args={"query": "مستقل"})
    _done(out, language)
    assert lang.PHRASES["task_reads_only"][language] in out["reply"]
    assert len(_in(tasks.running)) == 1
    assert _undo(language)["ok"] and _in(tasks.running) == []


# ── a request whose first part still asks goes on after his yes (fix 3) ────────

@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_yes_carries_on_with_the_rest_of_his_request(on, language):
    with active_user_profile_context(A):
        t = tables.create("المصاريف", [{"name": "البند", "type": "text"}])
        tables.add_rows(t, [[{"field": "البند", "value": "صيدلية"}]])
    asked = ("احذفي جدول المصاريف واعمليلي جدول اسمه مصاريف ٢٠٢٧ فيه نفس الحقول" if language == "ar"
             else "delete the expenses table and make me one called expenses 2027 with the same fields")
    first = ScriptedModel(tools_reply(call("table_change", table="المصاريف", drop_table=True)),
                          text_reply("."))
    with active_user_profile_context(A):
        state = loop.run_turn(asked, user_id="userA", chat_id="userA", source="web", complete=first)
    assert state["pending_state"]["request"] == asked
    then = ScriptedModel(tools_reply(ToolCall(id="c1", name="table_create", args={"name": "مصاريف ٢٠٢٧", "fields": [{"name": "البند", "type": "text"}]})),
                         text_reply(""))
    with active_user_profile_context(A):
        done = loop.run_turn("اه" if language == "ar" else "yes", user_id="userA", chat_id="userA",
                             source="web", pending_state=state["pending_state"], complete=then)
        names = [x["name"] for x in tables.all_tables()]
    assert names == ["مصاريف ٢٠٢٧"]
    assert asked in system_of(then.seen[0])
    assert lang.PHRASES["table_dropped"][language].split("«")[0] in done["final_response"]
    assert lang.PHRASES["gave_up"][language] not in done["final_response"]


def test_on_the_call_the_yes_tells_the_live_model_to_go_on(on):
    from app.brain import voice
    with active_user_profile_context(A):
        tables.create("المصاريف", [{"name": "البند", "type": "text"}])
        voice.dispatch("table_change", {"table": "المصاريف", "drop_table": True}, "userA", heard="احذفيه")
        out = voice.dispatch("confirm", {}, "userA", heard="اه")
    assert out["ok"] and lang.PHRASES["voice_go_on"]["ar"] in out["reply"]


# ── one question, said once (fix 4) ──────────────────────────────────────────

@pytest.mark.parametrize("preface", ["حذف جدول المصاريف ناطر موافقتك.", "I'll wait for your confirmation."])
def test_the_models_own_words_about_the_waiting_step_are_not_said_next_to_the_question(on, preface):
    with active_user_profile_context(A):
        tables.create("المصاريف", [{"name": "البند", "type": "text"}])
        items.add("shopping", "حليب")
    model = ScriptedModel(tools_reply(call("table_change", table="المصاريف", drop_table=True),
                                      call("list_add", cid="c2", list="shopping", text="خبز")),
                          text_reply(f"ضفت الخبز. {preface}"))
    with active_user_profile_context(A):
        state = loop.run_turn("احذفي جدول المصاريف وضيفي خبز", user_id="userA", chat_id="userA",
                              source="web", complete=model)
    reply = state["final_response"]
    assert preface not in reply and "ضفت الخبز" in reply
    assert reply.count("؟") == 1 and reply.rstrip().endswith("(اه/لأ)")
