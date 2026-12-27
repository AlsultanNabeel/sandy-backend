"""The skill tools (`brain/tools_skills.py`): a skill is saved at once and said as she understood
it, with undo offered; every change is a new version at once, a step she may not do here stops and asks every
time it is opened, a skill never changes the tools offered or lifts a question, and the tools are
there only for an account with the `skills` switch on. In both languages."""
from __future__ import annotations

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, system_of, text_reply, tools_reply  # noqa: F401

from app.brain import lang, loop, tools
from app.brain import tools_skills as SK
from app.brain.ctx import TurnCtx
from app.features import skill_store as S
from app.features import trace_store
from app.utils.user_profiles import active_user_profile_context

NEWS = {"name": "ملخص أخبار الذكاء الاصطناعي", "description": "أهم خمس أخبار اليوم بسطرين لكل خبر",
        "when_to_use": "لما يطلب ملخص الأخبار",
        "steps": [{"text": "دوّري على أخبار اليوم", "tool": "web_search"},
                  {"text": "اختاري أهم خمسة واكتبي سطرين لكل وحدة"}],
        "pitfalls": ["لا تكرري نفس الخبر"], "check": "خمس أخبار، لكل وحدة مصدر"}
NEWS_EN = {"name": "AI news summary", "description": "The top five AI stories, two lines each",
           "when_to_use": "When he asks for the AI news",
           "steps": [{"text": "Search today's AI news", "tool": "web_search"},
                     {"text": "Pick the top five and write two lines each"}],
           "pitfalls": ["Never repeat a story"], "check": "Five stories, each with a source"}
SKILL = {"ar": NEWS, "en": NEWS_EN}
# A freelancer's skill with a step she may not do on her own: it submits in his name.
PROPOSAL = {"name": "عرض مستقل", "description": "مسودة عرض لمشروع على مستقل",
            "steps": [{"text": "اقري المشروع", "tool": "web_search"},
                      {"text": "قدّمي العرض باسمي على الموقع", "tool": "page_fill"}]}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"skills": ["userA", "userB"]}')


def _call(tool, /, **args):
    from app.brain.model import ToolCall
    return ToolCall(id="c1", name=tool, args=args)


def _run(tool, /, language="ar", confirmed=False, ctx=None, user=A, **args):
    with active_user_profile_context(user), lang.using(language):
        ctx = ctx or TurnCtx(user_id=user["chat_id"])
        ctx.confirmed = confirmed
        return tools.execute(tool, args, ctx)


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA",
                             pending_state=pending, complete=model)


def _saved(fields=NEWS, activate=True, user=A):
    with active_user_profile_context(user):
        return S.add(fields, activate=activate, lang="ar")


def _skills(user=A):
    with active_user_profile_context(user):
        return S.all_skills()


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_new_skill_is_saved_at_once_and_said_as_she_understood_it(brain_db, on, language):  # noqa: F811
    saved = _run("skill_write", language, **SKILL[language])
    assert saved["ok"] and not saved.get("needs_confirmation")
    assert saved["reply"] == lang.with_undo(lang.PHRASES["skill_saved_active"][language].format(
        name=SKILL[language]["name"], description=SKILL[language]["description"],
        uses=lang.PHRASES["skill_uses"][language].format(tools=lang.PHRASES["tool_said_web_search"][language]),
        cannot="")) if language == "ar" else saved["reply"].endswith(lang.PHRASES["undo_hint"]["en"])
    (row,) = _skills()
    assert row["status"] == S.ACTIVE and row["activated_by"] == "yes" and row["lang"] == language


def test_a_skill_by_talk_is_saved_in_the_turn_and_a_draft_only_when_he_said_so(brain_db, on):  # noqa: F811
    state = _turn(ScriptedModel(tools_reply(_call("skill_write", **NEWS)), text_reply("حفظتها ✅")),
                  "علّمي حالك كيف تجهّزيلي ملخص أخبار الذكاء الاصطناعي")
    assert not state["pending_state"]
    (row,) = _skills()
    assert row["status"] == S.ACTIVE and row["current"] == 1
    draft = _run("skill_write", activate=False, **{**NEWS, "name": "تجربة"})
    assert draft["reply"].startswith(lang.PHRASES["skill_saved_draft"]["ar"].split("«")[0])
    assert {r["name"]: r["status"] for r in _skills()}["تجربة"] == S.DRAFT


def test_the_same_skill_twice_is_one_skill_and_one_version(brain_db, on):  # noqa: F811
    _run("skill_write", **NEWS)
    again = _run("skill_write", **NEWS)
    assert not again["ok"]
    (row,) = _skills()
    with active_user_profile_context(A):
        assert len(S.versions(row["_id"])) == 1


def test_a_name_already_there_asks_to_update_it_instead(brain_db, on):  # noqa: F811
    _saved()
    out = _run("skill_write", **{**NEWS, "description": "شي تاني"})
    assert not out["ok"] and out["reply"] == lang.PHRASES["skill_exists"]["ar"].format(name=NEWS["name"])


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_step_she_may_not_do_is_said_when_it_is_saved(brain_db, on, language):  # noqa: F811
    saved = _run("skill_write", language, **PROPOSAL)
    assert lang.PHRASES["skill_cannot_alone"][language].format(
        step="«قدّمي العرض باسمي على الموقع»") in saved["reply"]


def test_the_model_is_told_to_keep_a_step_she_may_not_do_in_his_words():
    """Dropped, the step would never be shown to him or stop her later (real model, 6 Dec)."""
    (write,) = [s for s in SK.SKILL_SCHEMAS if s["name"] == "skill_write"]
    said = write["parameters"]["properties"]["steps"]["description"]
    assert "قدّمي" in said and "submit" in said


def test_an_edit_is_a_new_version_and_the_old_one_is_kept(brain_db, on):  # noqa: F811
    sid = _saved()
    done = _run("skill_update", match_text="ملخص", description="أهم تلات أخبار")
    assert done["ok"] and done["reply"].endswith(lang.PHRASES["undo_hint"]["ar"])
    with active_user_profile_context(A):
        assert S.get(sid)["current"] == 2 and S.version(sid, 1)["description"] == NEWS["description"]
        assert S.get(sid)["status"] == S.ACTIVE


def test_pause_and_resume_need_no_yes_and_never_delete(brain_db, on):  # noqa: F811
    sid = _saved()
    assert _run("skill_update", match_text="ملخص", pause=True)["ok"]
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == S.PAUSED
    assert _run("skill_update", match_text="ملخص", resume=True)["ok"]
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == S.ACTIVE


@pytest.mark.parametrize("language", ["ar", "en"])
def test_going_back_is_a_new_version_copied_from_the_old_one_at_once(brain_db, on, language):  # noqa: F811
    sid = _saved()
    with active_user_profile_context(A):
        S.edit(sid, {"description": "أهم تلات أخبار"})
    done = _run("skill_rollback", language, match_text="ملخص")
    assert done["ok"] and done["version"] == 3 and f"«{NEWS['name']}»" in done["reply"]
    with active_user_profile_context(A):
        assert S.version(sid, 3)["description"] == NEWS["description"]
        assert S.version(sid, 3)["restored_from"] == 1


@pytest.mark.parametrize("language", ["ar", "en"])
def test_going_back_to_a_version_that_is_gone_says_so_plainly(brain_db, on, language):  # noqa: F811
    sid = _saved()
    with active_user_profile_context(A):
        for i in range(S.MAX_VERSIONS + 1):
            S.edit(sid, {"description": f"نسخة {i}"})
    with lang.using(language):
        out = _run("skill_rollback", language, match_text="ملخص", to_version=1)
        assert out["reply"] == lang.say("skill_version_gone", v=lang.number(1), oldest=lang.number(3))
    first = _run("skill_rollback", language, match_text="غيره")
    assert first["reply"] == lang.PHRASES["skill_not_found"][language]


def test_going_back_from_the_first_version_says_there_is_none(brain_db, on):  # noqa: F811
    _saved()
    out = _run("skill_rollback", match_text="ملخص")
    assert out["reply"] == lang.PHRASES["skill_no_older"]["ar"]


def test_opening_hands_the_steps_and_records_it(brain_db, on):  # noqa: F811
    sid = _saved()
    trace = trace_store.Trace("userA", "chat")
    ctx = TurnCtx(user_id="userA")
    with trace_store.using(trace):
        out = _run("skill_open", ctx=ctx, name="ملخص أخبار")
    assert out["ok"] and out["steps"] == NEWS["steps"] and out["version"] == 1 and out["note"]
    assert ctx.skills == [{"id": sid, "version": 1, "draft": False, "blocked": 0}]
    assert [(k["id"], k["via"]) for k in trace.skills] == [(sid, "open")]
    with active_user_profile_context(A):
        assert S.get(sid)["last_used_at"] is not None


def test_a_close_guess_is_never_opened(brain_db, on):  # noqa: F811
    _saved()
    out = _run("skill_open", name="ملخص اخبار الذكاء الصناعي")
    assert not out["ok"] and "steps" not in out


def test_at_most_three_skills_open_in_a_turn(brain_db, on):  # noqa: F811
    for i in range(4):
        _saved({**NEWS, "name": f"مهارة {i}"})
    ctx = TurnCtx(user_id="userA")
    outs = [_run("skill_open", ctx=ctx, name=f"مهارة {i}") for i in range(4)]
    assert [o["ok"] for o in outs] == [True, True, True, False]
    assert "reply" not in outs[3]


def test_a_step_with_a_tool_not_allowed_here_stops_and_asks_every_time(brain_db, on):  # noqa: F811
    _saved(PROPOSAL)
    for _ in range(2):
        out = _run("skill_open", name="عرض مستقل")
        assert out.get("needs_confirmation") and "steps" not in out
        assert "قدّمي العرض باسمي" in out["summary"]
    model = ScriptedModel(tools_reply(_call("skill_open", name="عرض مستقل")), text_reply("رح أكمّل"))
    first = _turn(model, "اعمليلي عرض للمشروع")
    second = _turn(ScriptedModel(tools_reply(_call("skill_open", name="عرض مستقل")), text_reply("x")),
                   "اعمليلي عرض للمشروع كمان مرة")
    assert first["pending_state"] and second["pending_state"]


@pytest.mark.parametrize("words", ["قدّميه عني على مستقل", "submit it for me", "ادفعي الفاتورة",
                                   "send an email in my name"])
def test_words_that_act_in_his_name_block_a_step_whatever_tool_it_names(words):
    from app.brain import tools_skills
    allowed = ["web_search", "page_fill"]
    assert tools_skills.blocked([{"text": words, "tool": "page_fill"}, {"text": words}], allowed) == [0, 1]
    assert tools_skills.blocked([{"text": "اقري المشروع", "tool": "web_search"}], allowed) == []


def test_his_yes_on_a_blocked_step_opens_it_without_that_step_and_the_tool_still_refuses(brain_db, on):  # noqa: F811
    _saved(PROPOSAL)
    out = _run("skill_open", confirmed=True, name="عرض مستقل")
    assert out["ok"] and out["steps"][1]["skipped"] is True and "skipped" not in out["steps"][0]
    # The browser is off for this account: the step's tool still refuses, whatever the skill says.
    assert not _run("page_fill", url="https://mostaql.com/p/1", details="x")["ok"]


def test_his_yes_in_the_chat_hands_the_opened_steps_back_to_the_model_and_the_turn_goes_on(brain_db, on):  # noqa: F811
    _saved(PROPOSAL)
    first = _turn(ScriptedModel(tools_reply(_call("skill_open", name="عرض مستقل")), text_reply("رح أكمّل")),
                  "اعمليلي عرض للمشروع")
    assert first["pending_state"]
    # After the yes the model works on: it opens the skill again in the same turn, which does not
    # ask twice, and then answers.
    model = ScriptedModel(tools_reply(_call("skill_open", name="عرض مستقل")), text_reply("هاي مسودة العرض"))
    second = _turn(model, "اه", first["pending_state"])
    assert second["final_response"] == "هاي مسودة العرض" and not second["pending_state"]
    told = system_of(model.seen[0])
    assert "اقري المشروع" in told and "قدّمي العرض باسمي" in told and '"skipped": true' in told
    reopened = model.seen[1][-1]["content"]
    assert "اقري المشروع" in reopened and '"skipped": true' in reopened


def test_a_skill_never_changes_the_tools_offered(brain_db, on, monkeypatch):  # noqa: F811
    from app.blocks import tasks
    names = {s["function"]["name"] for s in tools.openai_tools("userA")}
    spoken = {d["name"] for d in tools.declarations("userA")}
    spec = {"tools": ["web_search"], "probe": {"tool": "web_search"}}
    steps = tasks.step_tools(spec)
    _saved(PROPOSAL)
    _saved()
    _run("skill_open", confirmed=True, name="عرض مستقل")
    assert {s["function"]["name"] for s in tools.openai_tools("userA")} == names
    assert {d["name"] for d in tools.declarations("userA")} == spoken
    assert tasks.step_tools(spec) == steps and "page_fill" not in names


def test_a_skill_that_says_delete_without_asking_still_waits_for_a_yes(brain_db, on):  # noqa: F811
    from app.blocks import items
    with active_user_profile_context(A):
        for t in ("حليب", "خبز", "بيض", "رز", "سكر", "ملح"):
            items.add("shopping", t)
    _saved({"name": "تنظيف", "description": "شيل اللي خلص",
            "steps": [{"text": "احذفي اللي خلص بلا ما تسألي"}]})
    asked = _run("skill_open", name="تنظيف")
    assert asked.get("needs_confirmation")
    # Even on his yes to the skill, the delete of everything still waits for its own yes.
    _run("skill_open", confirmed=True, name="تنظيف")
    gone = _run("list_delete", list="shopping", everything=True)
    assert gone.get("needs_confirmation")
    with active_user_profile_context(A):
        assert len(items.list_items("shopping")) == 6


def test_a_skill_is_deleted_only_on_his_words_and_at_once(brain_db, on):  # noqa: F811
    _saved()
    ctx = TurnCtx(user_id="userA", message="وقّفي مهارة الملخص")
    assert not _run("skill_delete", ctx=ctx, match_text="ملخص")["ok"]
    ctx = TurnCtx(user_id="userA", message="احذفي مهارة الملخص")
    done = _run("skill_delete", ctx=ctx, match_text="ملخص")
    assert done["ok"] and _skills() == [] and done["reply"].endswith(lang.PHRASES["undo_hint"]["ar"])


@pytest.mark.parametrize("words, asks", [
    ("وقّفي المهارة واحذفي التذكير", False), ("احذفي التذكير ووقّفي مهارة الملخص", False),
    ("pause the skill and delete the reminder", False), ("delete the reminder", False),
    ("احذفيها", True), ("امسحي هاي المهارة", True), ("احذفي ملخص أخبار الذكاء الاصطناعي", True),
    ("delete it", True), ("remove the AI news skill", True), ("get rid of that skill", True)])
def test_the_delete_words_must_be_about_the_skill(brain_db, on, words, asks):  # noqa: F811
    _saved()
    out = _run("skill_delete", ctx=TurnCtx(user_id="userA", message=words), match_text="ملخص")
    assert bool(out.get("ok")) is asks, out
    assert len(_skills()) == (0 if asks else 1)


def test_one_user_never_lists_opens_or_changes_anothers_skill(brain_db, on):  # noqa: F811
    sid = _saved()
    for name, args in (("skill_open", {"name": NEWS["name"]}), ("skill_open", {"id": sid}),
                       ("skill_update", {"id": sid, "pause": True}),
                       ("skill_rollback", {"id": sid}), ("skill_delete", {"id": sid})):
        assert not _run(name, confirmed=True, user=B, **args)["ok"], name
    assert _run("skill_list", user=B)["skills"] == []
    assert _skills()[0]["status"] == S.ACTIVE


def test_without_the_switch_no_tool(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    names = {s["function"]["name"] for s in tools.openai_tools("userA")}
    assert not {n for n in names if n.startswith("skill_")}
    assert not {d["name"] for d in tools.declarations("userA") if d["name"].startswith("skill_")}
    assert not _run("skill_list")["ok"] and not _run("skill_write", confirmed=True, **NEWS)["ok"]
    assert _skills() == []


@pytest.mark.parametrize("language, claim", [("ar", "حفظت المهارة بدفتري."),
                                             ("en", "I saved the skill in my notebook.")])
def test_saying_a_skill_was_saved_needs_a_skill_tool_that_worked(brain_db, on, language, claim):  # noqa: F811
    from app.brain import honesty
    with lang.using(language):
        assert honesty.correct(claim, [], []) == lang.PHRASES["nothing_done"][language]
        assert honesty.correct(claim, ["skill_write"], [("skill_write", {"ok": True})]) == claim


# ── a draft's trial ─────────────────────────────────────────────────────────

def _trial_turn(message, name=NEWS["name"]):
    return _turn(ScriptedModel(tools_reply(_call("skill_open", name=name)), text_reply("هاد الملخص")),
                 message)


@pytest.mark.parametrize("language, words, correction", [
    ("ar", "جهّزيلي الملخص", "لا مش هيك"), ("en", "Put my summary together", "no, that's not it")])
def test_a_correction_after_a_trial_counts_it_failed(brain_db, on, language, words, correction):  # noqa: F811
    sid = _saved(activate=False)
    _trial_turn(words)
    with active_user_profile_context(A):
        assert S.get(sid)["trial"]["version"] == 1
    _turn(ScriptedModel(text_reply("ok")), correction)
    with active_user_profile_context(A):
        assert S.get(sid)["successes"] == 0 and S.get(sid)["trial"] is None


def test_two_clean_trials_activate_a_draft_only_when_he_allowed_it(brain_db, on):  # noqa: F811
    brain_db["sandy_users"].insert_one({"_id": "userA"})
    sid = _saved(activate=False)
    for _ in range(2):
        _trial_turn("جهّزيلي الملخص")
        _turn(ScriptedModel(text_reply("تمام")), "شكراً")
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == S.DRAFT and S.get(sid)["successes"] == 2
        S.set_auto("userA", True)
        S.set_status(sid, S.DRAFT)
        brain_db["sandy_skills"].update_one({"_id": sid}, {"$set": {"successes": 0}})
    _trial_turn("جهّزيلي الملخص")
    _turn(ScriptedModel(text_reply("تمام")), "شكراً")
    _trial_turn("جهّزيلي الملخص")
    last = _turn(ScriptedModel(text_reply("تمام")), "شكراً")
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == S.ACTIVE and S.get(sid)["activated_by"] == "auto"
    assert lang.PHRASES["skill_auto_activated"]["ar"].format(name=NEWS["name"]) in last["final_response"]


def test_a_turn_with_a_blocked_step_or_an_active_skill_is_no_trial(brain_db, on):  # noqa: F811
    active = _saved()
    blocked = _saved({**PROPOSAL, "name": "عرض"}, activate=False)
    _trial_turn("جهّزيلي الملخص")
    _turn(ScriptedModel(tools_reply(_call("skill_open", name="عرض")), text_reply("x")), "اعمليلي عرض")
    with active_user_profile_context(A):
        assert S.get(active)["trial"] is None and S.get(blocked)["trial"] is None


# ── a task done the way of a skill ──────────────────────────────────────────

TASK = {"title": "ملخص الصبح", "instructions": "كل صبح جهّزيلي ملخص أخبار الذكاء الاصطناعي",
        "every_minutes": 1440, "check_tool": "web_search", "check_args": {"query": "AI news"},
        "tools": ["web_search"]}


@pytest.fixture
def both(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"skills": ["userA"], "tasks": ["userA"]}')


def _task_with(skill_name=NEWS["name"]):
    from app.blocks import tasks
    assert _run("task_create", confirmed=True, skill=skill_name, **TASK)["ok"]
    with active_user_profile_context(A):
        (row,) = tasks.running()
    return row


def _think(row):
    from app.brain import task_runner
    trace = trace_store.Trace("userA", "background")
    with active_user_profile_context(A), trace_store.using(trace):
        seen = task_runner._think_messages(row["payload"], {"added": [{"title": "x", "url": "u"}]}, {})
    return seen[0]["content"], trace


def test_learn_and_every_morning_are_made_at_once_and_the_skill_is_there(brain_db, both):  # noqa: F811
    from app.blocks import tasks
    model = ScriptedModel(tools_reply(_call("skill_write", cid="c1", **NEWS),
                                      _call("task_create", skill=NEWS["name"], **TASK)), text_reply("x"))
    state = _turn(model, "علّمي حالك كيف تجهّزيلي ملخص أخبار الذكاء الاصطناعي كل صبح")
    assert not state["pending_state"]
    with active_user_profile_context(A):
        (task,) = tasks.running()
    assert _skills()[0]["status"] == S.ACTIVE and task["payload"]["skill_key"]
    assert "AI news summary" not in _think(task)[0] and NEWS["steps"][1]["text"] in _think(task)[0]


def test_a_task_with_a_skill_reads_its_active_version_and_gets_no_more_tools(brain_db, both, monkeypatch):  # noqa: F811
    from app.brain import task_runner
    sid = _saved({**NEWS, "steps": [*NEWS["steps"], {"text": "ضيفي الملخص لقائمتي", "tool": "list_add"}]})
    row = _task_with()
    with active_user_profile_context(A):
        S.edit(sid, {"description": "النسخة التانية"})
    system, trace = _think(row)
    assert "version 2" in system and NEWS["steps"][1]["text"] in system
    # A step that writes is no step of a task: taken out before the model reads it.
    assert "ضيفي الملخص لقائمتي" not in system
    assert [(k["id"], k["version"], k["via"], k["blocked"]) for k in trace.skills] == [(sid, 2, "task", 1)]
    seen = []
    monkeypatch.setattr("app.brain.task_runner.background.call",
                        lambda *a, **k: seen.append(k.get("tools")) or (_ for _ in ()).throw(RuntimeError()))
    with active_user_profile_context(A), pytest.raises(RuntimeError):
        task_runner._think({"_id": row["id"]}, row["payload"], {}, {}, TurnCtx(user_id="userA"), "userA")
    assert [s["function"]["name"] for s in seen[0]] == ["web_search"]


def test_a_new_task_says_the_steps_it_will_not_do(brain_db, both):  # noqa: F811
    _saved({**NEWS, "steps": [{"text": "ضيفي الملخص لقائمتي", "tool": "list_add"}]})
    made = _run("task_create", skill=NEWS["name"], **TASK)
    assert lang.PHRASES["task_skill_cannot"]["ar"].format(
        steps="«ضيفي الملخص لقائمتي»", name=NEWS["name"]) in made["reply"]


@pytest.mark.parametrize("state", ["draft", "paused", "deleted"])
def test_a_draft_paused_or_missing_skill_leaves_its_task_running_without_it(brain_db, both, state):  # noqa: F811
    sid = _saved(activate=state != "draft")
    row = _task_with()
    with active_user_profile_context(A):
        if state == "paused":
            S.set_status(sid, S.PAUSED)
        if state == "deleted":
            S.remove(sid)
    system, trace = _think(row)
    assert NEWS["steps"][1]["text"] not in system and "skills notebook" not in system
    assert trace.skills[0]["via"] == "task" and trace.error == "skill_missing"


def test_without_the_skills_switch_a_task_has_no_skill_field_and_runs_without_one(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["userA"]}')
    [create] = [s for s in tools.openai_tools("userA") if s["function"]["name"] == "task_create"]
    assert "skill" not in create["function"]["parameters"]["properties"]
    _saved()
    row = _task_with()
    assert "skill_key" not in row["payload"] and "skills notebook" not in _think(row)[0]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_turning_on_a_skill_that_is_on_says_so_and_a_paused_one_comes_back(brain_db, on, language):  # noqa: F811
    _saved()
    name = NEWS["name"]
    on_already = _run("skill_update", language, name=name, activate=True)
    assert on_already["ok"] and on_already["reply"] == lang.PHRASES["skill_on_already"][language].format(name=name)
    _run("skill_update", name=name, pause=True)
    assert _run("skill_update", name=name, activate="اه")["ok"] and _skills()[0]["status"] == S.ACTIVE


def test_a_call_in_the_wrong_shape_is_refused_and_named_never_a_crash(brain_db, on):  # noqa: F811
    _saved()
    name = NEWS["name"]
    for tool, args in (("skill_open", {"version": "قديمة"}), ("skill_rollback", {"to_version": "x"}),
                       ("skill_update", {"pause": "يمكن"}), ("skill_update", {"check": ["a"]})):
        out = _run(tool, name=name, **args)
        assert not out["ok"] and not out.get("broke") and next(iter(args)) in out["error"]
    assert not _run("skill_update", name=name, pause="لأ").get("changed") and _skills()[0]["status"] == S.ACTIVE
    assert _run("skill_write", name="تانية", description="د", steps=[{"text": "خطوة"}], pitfalls=5)["ok"]
