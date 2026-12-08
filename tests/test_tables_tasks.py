"""A task that checks a table (phase one reads phase three): «tell me when something runs low»
compares two reads of the rows under the condition, so it tells once when a row enters and once
when it leaves, never as a number moves inside; a table and its alert are made in one turn, the
table first; a list task never hears of a table's rows; and without the switch it does not run."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, ScriptedModel, brain_db, text_reply, tools_reply  # noqa: F401

from app import notify
from app.blocks import events, schedules, tables, tasks
from app.brain import background, lang, loop, task_runner, tools, tools_tasks
from app.brain.ctx import TurnCtx
from app.brain.model import ToolCall
from app.brain.tools_blocks import in_scope, log_scope
from app.utils.user_profiles import active_user_profile_context

STOCK = [{"name": "الصنف", "type": "text"}, {"name": "الكمية", "type": "number"},
         {"name": "الحد الأدنى", "type": "number"}]
LOW = [{"field": "الكمية", "op": "lte", "than_field": "الحد الأدنى"}]
TASK = {"title": "المخزون", "instructions": "نبّهيني إذا شي قرب يخلص", "every_minutes": 60,
        "check_tool": "table_query", "check_args": {"table": "المخزون", "where": LOW},
        "notify_when": "صنف وصل حدّه الأدنى"}


@pytest.fixture
def world(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["userA"], "tables": ["userA"]}')
    answers, asked, sent = [], [], []

    def call(what, messages, **kw):
        asked.append(what)
        text = answers.pop(0) if answers else "NOTHING"
        return NS(choices=[NS(message=NS(content=text, tool_calls=None))])
    monkeypatch.setattr(background, "call", call)
    monkeypatch.setattr(notify, "CHANNELS", [lambda r: sent.append(r["body"])])
    return NS(answers=answers, asked=asked, sent=sent)


def _exec(name, **args):
    with active_user_profile_context(A):
        return tools.execute(name, args, TurnCtx(user_id="userA"))


def _stock():
    with active_user_profile_context(A):
        t = tables.create("المخزون", STOCK)
        tables.add_rows(t, [[{"field": "الصنف", "value": n}, {"field": "الكمية", "value": q},
                             {"field": "الحد الأدنى", "value": 5}] for n, q in (("برازيلي", 12), ("رز", 9))])
        return tables.get(t["id"])


def _set(t, name, qty):
    with active_user_profile_context(A):
        tables.update_rows(t, [tables.by_text(t, name)[0]["id"]], set_values=[{"field": "الكمية", "value": qty}])


def _task_doc():
    with active_user_profile_context(A):
        return schedules.get(tasks.running()[0]["id"])


def _run():
    with active_user_profile_context(A):
        return task_runner.run(_task_doc(), "userA")


def test_a_task_on_a_table_keeps_its_ids_and_watches_who_is_under(world):
    t = _stock()
    assert _exec("task_create", **TASK)["ok"]
    probe = _task_doc()["payload"]["probe"]
    assert probe["tool"] == "table_query" and probe["args"]["table"] == t["id"]
    assert probe["args"]["where"][0]["field"] == "f2" and probe["args"]["where"][0]["than_field"] == "f3"
    assert probe["args"]["columns"] == ["f1"]
    # A rename breaks nothing: the check names ids.
    with active_user_profile_context(A):
        tables.change(t["id"], rename="مخزن المحل", rename_fields=[{"field": "الكمية", "name": "العدد"}])
    world.answers.append("NOTHING")
    _run()
    with active_user_profile_context(A):
        assert tasks.state(_task_doc()["id"]).get("failures", 0) == 0


def test_a_low_stock_task_tells_once_when_an_item_enters_and_once_when_it_leaves(world):
    t = _stock()
    _exec("task_create", **TASK)
    world.asked.clear()
    _set(t, "رز", 4)                      # enters the condition
    world.answers += ["«رز» قرب يخلص", "«رز» قرب يخلص"]
    _run()
    assert len(world.sent) == 1 and "رز" in world.sent[0]
    _set(t, "رز", 3)                      # still under: no news
    _run()
    assert len(world.sent) == 1
    _set(t, "رز", 20)                     # leaves
    world.answers += ["«رز» رجع", "«رز» رجع"]
    _run()
    assert len(world.sent) == 2


def test_twenty_runs_with_no_one_entering_call_no_model(world):
    t = _stock()
    _exec("task_create", **TASK)
    world.asked.clear()
    for n in range(20):
        _set(t, "برازيلي", 30 + n)          # numbers move, nobody enters
        _run()
    assert world.asked == [] and world.sent == []


@pytest.mark.parametrize("alert_first", [False, True])
def test_a_table_and_its_alert_are_made_in_one_turn_the_table_first(world, alert_first):
    made = ToolCall(id="c1", name="table_create", args={"name": "المخزون", "fields": STOCK})
    alert = ToolCall(id="c2", name="task_create", args=TASK)
    # Written alert first (as the model did on 7 Dec): the table still runs first.
    calls = (alert, made) if alert_first else (made, alert)
    with active_user_profile_context(A):
        done = loop.run_turn("تابعي المخزون ونبّهيني إذا شي قرب يخلص", user_id="userA", chat_id="userA",
                             source="web", complete=ScriptedModel(tools_reply(*calls), text_reply("تم")))
        assert not done["pending_state"]
        t = tables.all_tables()[0]
        assert tasks.running()[0]["payload"]["probe"]["args"]["table"] == t["id"]


@pytest.mark.parametrize("language, name", [("ar", "برازيلي"), ("en", "Brazilian")])
def test_a_table_event_is_never_told_to_a_list_task(world, language, name):
    with active_user_profile_context(A), lang.using(language):
        t = tables.create("Stock", STOCK)
        tables.add_rows(t, [[{"field": "الصنف", "value": name}]])
        scope = log_scope("recall", {"query": name})
        log = [events.opened(e) for e in events.since(0)]
        assert log and not any(in_scope(scope, e) for e in log)


def test_a_task_on_a_table_needs_the_switch(world, monkeypatch):
    _stock()
    _exec("task_create", **TASK)
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["userA"]}')
    refused = _exec("task_create", **{**TASK, "title": "تاني"})
    assert not refused["ok"] and "table_query" in refused["error"]
    for _ in range(task_runner.FAILURES_TO_STOP):
        _run()
    with active_user_profile_context(A):
        assert _task_doc()["status"] == "paused"


def test_a_task_on_a_dropped_field_fails_and_stops_after_three(world):
    t = _stock()
    _exec("task_create", **TASK)
    with active_user_profile_context(A):
        tables.change(t["id"], drop_fields=["الحد الأدنى"])
        # What she says of the drop names the task that used the field.
        dropped = tools.execute("table_change", {"table": "المخزون", "drop_fields": ["الكمية"]},
                                TurnCtx(user_id="userA"))
    assert "«المخزون»" in dropped["reply"] and "مهمة" in dropped["reply"]
    for _ in range(task_runner.FAILURES_TO_STOP):
        _run()
    with active_user_profile_context(A):
        assert _task_doc()["status"] == "paused"
    assert world.sent and "المخزون" in world.sent[-1]


def test_a_check_from_the_tasks_screen_is_kept_by_its_ids_too(world):
    t = _stock()
    with active_user_profile_context(A):
        kept = tools_tasks.kept_check("table_query", {"table": "المخزون", "where": LOW}, "userA")
        gone = tools_tasks.kept_check("table_query", {"table": "غيره"}, "userA")
    assert kept["args"]["table"] == t["id"] and kept["args"]["where"][0]["field"] == "f2"
    assert gone is None
