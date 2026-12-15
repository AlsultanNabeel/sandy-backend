"""Skills on the call: the same six tools with typed fields the live model can fill, the rule and
his skills in the call's per-session context, a write saved at once with undo offered,
a blocked step that asks every time, and a skill's delete that waits for his voice."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.brain import lang, voice
from app.brain.context import SKILLS_RULE
from app.features import skill_store as S
from app.features import trace_store
from app.utils.user_profiles import active_user_profile_context

SKILL_TOOLS = {"skill_list", "skill_open", "skill_write", "skill_update", "skill_rollback", "skill_delete"}
NEWS = {"name": "ملخص الأخبار", "description": "أهم خمس أخبار",
        "steps": [{"text": "دوّري على الأخبار", "tool": "web_search"}, {"text": "لخّصيهم"}]}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"skills": ["userA"]}')


def _names(decls):
    return {d["name"] for d in decls}


def test_the_calls_declarations_carry_the_skill_tools_with_typed_fields(on):
    assert SKILL_TOOLS <= _names(voice.declarations(user_id="userA"))
    assert not SKILL_TOOLS & _names(voice.declarations(user_id="userB"))
    [write] = [d for d in voice.declarations(user_id="userA") if d["name"] == "skill_write"]
    steps = write["parameters"]["properties"]["steps"]
    assert steps["type"] == "array" and set(steps["items"]["properties"]) == {"text", "tool"}

    def free_form(schema):
        return schema.get("type") == "object" and not schema.get("properties")
    for d in voice.declarations(user_id="userA"):
        if d["name"] in SKILL_TOOLS:
            assert not any(free_form(v) for v in d["parameters"]["properties"].values()), d["name"]


def test_the_calls_context_carries_the_rule_and_his_skills_only_with_the_switch(on, brain_db):  # noqa: F811
    from app.api.voice_ws.memory import session_context_for
    with active_user_profile_context(A):
        S.add(NEWS, activate=True, lang="ar")
    mine = session_context_for("userA", "التطبيق", "", history=[])
    assert SKILLS_RULE.strip() in mine and "- ملخص الأخبار: أهم خمس أخبار" in mine
    assert SKILLS_RULE.strip() not in session_context_for("userB", "التطبيق", "", history=[])


def test_the_call_sees_when_a_skill_is_used(on, brain_db):  # noqa: F811
    # The call matched only name and description, so «عرّفي عن حالك» never opened the skill whose
    # when-to-use covers it.
    from app.api.voice_ws.memory import session_context_for
    with active_user_profile_context(A):
        S.add({**NEWS, "when_to_use": "لما يسأل شو صار بالعالم اليوم"}, activate=True, lang="ar")
    assert "(وقتها: لما يسأل شو صار بالعالم اليوم)" in session_context_for("userA", "التطبيق", "",
                                                                           history=[])


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_skill_is_saved_on_the_call_at_once_with_undo_offered(on, brain_db, language):  # noqa: F811
    with active_user_profile_context(A), lang.using(language):
        done = voice.dispatch("skill_write", NEWS, "userA")
        (row,) = S.all_skills()
    assert done["ok"] and done["reply"].endswith(lang.PHRASES["undo_hint"][language])
    assert row["status"] == S.ACTIVE


def test_a_blocked_step_asks_on_every_open_in_a_call_and_the_trace_names_it(on, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        sid = S.add({**NEWS, "steps": [{"text": "قدّمي عني", "tool": "page_fill"}]},
                    activate=True, lang="ar")
        for _ in range(2):
            out = voice.dispatch("skill_open", {"name": "ملخص الأخبار"}, "userA")
            assert out.get("ok") is not True and "قدّمي عني" in out["reply"]
            voice.dispatch("confirm", {}, "userA", heard="لا")
        trace = trace_store.Trace("userA", "voice")
        with trace_store.using(trace):
            voice.dispatch("skill_open", {"name": "ملخص الأخبار"}, "userA")
            voice.dispatch("confirm", {}, "userA", heard="اه")
    assert [(k["id"], k["blocked"]) for k in trace.skills] == [(sid, 1)]


@pytest.mark.parametrize("language,yes", [("ar", "اه"), ("en", "yes")])
def test_his_yes_on_the_call_gives_the_live_model_the_opened_steps(on, brain_db, language, yes):  # noqa: F811
    with active_user_profile_context(A), lang.using(language):
        # Long enough that a cut answer would lose its last step.
        steps = [{"text": f"خطوة {i}: " + "اقري كل مصدر وقارني بينهم " * 6} for i in range(8)]
        S.add({**NEWS, "steps": [{"text": "قدّمي عني", "tool": "page_fill"}, *steps,
                                 {"text": "آخر خطوة: لخّصيهم", "tool": "web_search"}]},
              activate=True, lang="ar")
        voice.dispatch("skill_open", {"name": "ملخص الأخبار"}, "userA")
        out = voice.dispatch("confirm", {}, "userA", heard=yes)
    assert out["ok"] and '"skipped": true' in out["reply"] and "آخر خطوة: لخّصيهم" in out["reply"]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_skill_opened_on_the_call_reaches_the_live_model_whole(on, brain_db, language):  # noqa: F811
    import json
    with active_user_profile_context(A), lang.using(language):
        # Past the old 1 500-character cut, which lost the steps after it mid-word.
        steps = [{"text": f"خطوة {i}: " + "اقري كل مصدر وقارني بينهم " * 6} for i in range(8)]
        S.add({**NEWS, "steps": [*steps, {"text": "آخر خطوة: لخّصيهم", "tool": "web_search"}]},
              activate=True, lang="ar")
        out = voice.dispatch("skill_open", {"name": "ملخص الأخبار"}, "userA")
    opened = json.loads(out["reply"])
    assert out["ok"] and len(out["reply"]) > 1500 and "cut" not in opened
    assert opened["steps"][-1]["text"] == "آخر خطوة: لخّصيهم"


def test_a_long_answer_on_the_call_is_cut_by_whole_items_and_says_so():
    import json
    rows = [{"text": "سطر " * 40, "n": i} for i in range(200)]
    out = json.loads(voice._brief({"ok": True, "rows": rows}))
    assert out["cut"] is True and 0 < len(out["rows"]) < 200
    assert out["rows"] == rows[:len(out["rows"])]
    assert len(voice._brief({"ok": True, "rows": rows})) <= voice.BRIEF_MAX


@pytest.mark.parametrize("heard", ["", "وقّفي مهارة ملخص الأخبار"])
def test_on_the_call_a_skill_is_deleted_only_on_his_heard_words(on, brain_db, heard):  # noqa: F811
    with active_user_profile_context(A):
        S.add(NEWS, activate=True, lang="ar")
        out = voice.dispatch("skill_delete", {"match_text": "ملخص الأخبار"}, "userA", heard=heard)
        assert out["ok"] is False and "ملخص الأخبار" not in out["reply"]
        voice.dispatch("confirm", {}, "userA", heard="اه")
        assert len(S.all_skills()) == 1


def test_on_the_call_his_heard_words_asking_it_delete_the_skill_at_once(on, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        S.add(NEWS, activate=True, lang="ar")
        done = voice.dispatch("skill_delete", {"match_text": "ملخص الأخبار"}, "userA",
                              heard="احذفي مهارة ملخص الأخبار")
        assert done["ok"] and "ملخص الأخبار" in done["reply"] and S.all_skills() == []


def test_a_skills_delete_waits_for_his_voice():
    from app.api.voice_ws.speaker import _is_sensitive_call
    assert _is_sensitive_call("skill_delete")


def test_on_the_call_a_skill_and_her_own_story_are_not_cut_to_two_sentences():
    """«احكيلي عنك» on the robot came back in two sentences: the call's brevity rule won."""
    from pathlib import Path
    tools = (Path(__file__).resolve().parent.parent / "cloud" / "app" / "api" / "voice_ws"
             / "tools.py").read_text(encoding="utf-8")
    exception = tools[tools.index("استثناء مهم من قاعدة"):tools.index("لا تختصري المحتوى نفسه")]
    assert "مهارة فتحتيها" in exception and "تحكي عن حالك" in exception


def test_a_skill_is_matched_by_meaning():
    """He asked in words other than the skill's, and she never opened it (14 Dec 2026)."""
    from app.brain.context import SKILLS_RULE
    assert "Match a skill by meaning" in SKILLS_RULE


@pytest.mark.parametrize("gate_on", [True, False])
def test_on_the_call_the_long_answer_exception_comes_after_the_two_sentence_rule(gate_on):
    """15 Dec 2026: the skill opened on the robot and she still said two sentences. The «one or
    two sentences at most» line sat after the exception, so it won."""
    from app.api.voice_ws.tools import _system_instruction_body
    body = _system_instruction_body("", gate_on)
    assert body.rindex("جملة أو جملتين كحد أقصى") < body.index("استثناء مهم من قاعدة")


def test_an_opened_skill_tells_her_not_to_shorten_it():
    from app.brain.tools_skills import NOTE
    assert "do not shorten" in NOTE


def test_the_shared_call_instruction_is_rebuilt_after_this_change():
    """The robot read the instruction kept in the database; without a new rev it kept the old one."""
    from app.api.voice_ws import tools
    assert tools._PROMPT_REV >= 6
