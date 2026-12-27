"""His skills notebook (`features/skill_store.py`): a skill is saved and turned on only after his
yes, every change is a new version and the old ones are kept, two writers never share a number,
the long words are sealed, and his skills go with his account and with a reset."""
from __future__ import annotations

import threading

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.brain.ctx import IN_TOOL
from app.features import skill_store as S
from app.utils.user_profiles import active_user_profile_context

NEWS = {"name": "ملخص أخبار الذكاء الاصطناعي", "description": "أهم خمس أخبار اليوم بسطرين لكل خبر",
        "when_to_use": "لما يطلب ملخص أخبار الذكاء الاصطناعي",
        "steps": [{"text": "دوّري على أخبار اليوم", "tool": "web_search"},
                  {"text": "اختاري أهم خمسة واكتبي سطرين لكل وحدة"}],
        "pitfalls": ["لا تكرري نفس الخبر"], "check": "خمس أخبار، كل وحدة إلها مصدر"}


@pytest.fixture
def store(brain_db):  # noqa: F811
    S.init_skill_store(brain_db)
    with active_user_profile_context(A):
        yield brain_db


def _add(**over):
    return S.add({**NEWS, **over}, activate=False, lang="ar")


def test_every_change_is_kept_for_undo_and_undo_puts_it_back(store):
    from app.blocks import changes
    with changes.recording("t1"):
        sid = S.add(NEWS, activate=True, lang="ar")
    with changes.recording("t2"):
        S.remove(sid)
    assert S.all_skills() == []
    changes.undo(changes.of_turn("t2"))
    assert S.get(sid)["status"] == S.ACTIVE and S.version(sid, 1)
    changes.undo(changes.of_turn("t1"))
    assert S.all_skills() == [] and S.version(sid, 1) is None


def test_the_yes_saves_a_draft_and_activates_it_only_when_the_question_said_so(store):
    draft = _add()
    assert S.get(draft)["status"] == S.DRAFT and S.get(draft)["activated_by"] is None
    active = S.add({**NEWS, "name": "مهارة تانية"}, activate=True, lang="ar")
    row = S.get(active)
    assert row["status"] == S.ACTIVE and row["activated_by"] == "yes" and row["current"] == 1


def test_an_edit_is_a_new_version_and_the_old_one_is_kept(store):
    sid = _add()
    n = S.edit(sid, {"description": "أهم تلات أخبار اليوم"})
    assert n == 2 and S.get(sid)["current"] == 2 and S.get(sid)["status"] == S.DRAFT
    assert S.version(sid, 1)["description"] == NEWS["description"]
    assert S.version(sid, 2)["description"] == "أهم تلات أخبار اليوم"
    assert S.version(sid, 2)["steps"] == NEWS["steps"]
    assert [v["reason"] for v in S.versions(sid)] == ["edit", "new"]


def test_an_edit_keeps_an_active_skill_active(store):
    sid = S.add(NEWS, activate=True, lang="ar")
    S.edit(sid, {"description": "أهم تلات أخبار"})
    assert S.get(sid)["status"] == S.ACTIVE


def test_going_back_is_a_new_version_copied_from_the_old_one(store):
    sid = _add()
    S.edit(sid, {"description": "أهم تلات أخبار اليوم"})
    out = S.restore(sid)
    assert out == {"version": 3, "restored_from": 1}
    third = S.version(sid, 3)
    assert third["description"] == NEWS["description"] and third["restored_from"] == 1
    assert [v["version"] for v in S.versions(sid)] == [3, 2, 1]


def test_going_back_from_the_first_version_is_refused(store):
    sid = _add()
    with pytest.raises(S.SkillError) as err:
        S.restore(sid)
    assert err.value.code == "no_older"


def test_at_most_thirty_versions_are_kept_and_never_the_current_one(store):
    sid = _add()
    for i in range(S.MAX_VERSIONS + 4):
        S.edit(sid, {"description": f"نسخة {i}"})
    kept = [v["version"] for v in S.versions(sid)]
    assert len(kept) == S.MAX_VERSIONS and kept[0] == S.get(sid)["current"] == S.MAX_VERSIONS + 5
    with pytest.raises(S.SkillError) as err:
        S.restore(sid, 1)
    assert err.value.code == "version_gone" and err.value.slots == {"v": 1, "oldest": min(kept)}


def test_the_same_yes_twice_makes_one_skill_and_one_version(store):
    first, again = _add(), _add()
    assert first == again and len(S.all_skills()) == 1 and len(S.versions(first)) == 1


def test_a_name_already_there_is_refused(store):
    _add()
    with pytest.raises(S.SkillError) as err:
        _add(description="شي تاني")
    assert err.value.code == "exists"


def test_two_writers_never_share_a_version_number(store):
    sid = _add()
    numbers, errors = [], []

    def write(i):
        try:
            with active_user_profile_context(A):
                numbers.append(S.edit(sid, {"description": f"كاتب {i}"}))
        except Exception as exc:  # noqa: BLE001 — the test reads it
            errors.append(exc)
    threads = [threading.Thread(target=write, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(set(numbers)) == 8
    assert len(S.versions(sid)) == 9


def test_the_limits_are_kept(store):
    for field, value, code in (("name", "x" * (S.MAX_NAME + 1), "too_long"),
                               ("description", "x" * (S.MAX_DESCRIPTION + 1), "too_long"),
                               ("steps", [{"text": "خطوة"}] * (S.MAX_STEPS + 1), "too_long"),
                               ("steps", [{"text": "x" * (S.MAX_STEP + 1)}], "too_long"),
                               ("steps", [], "empty"), ("name", "", "empty")):
        with pytest.raises(S.SkillError) as err:
            _add(**{field: value})
        assert err.value.code == code, field
    for i in range(S.MAX_SKILLS):
        store["sandy_skills"].insert_one({"_id": f"s{i}", "user_id": "userA", "name_key": f"k{i}"})
    with pytest.raises(S.SkillError) as err:
        _add()
    assert err.value.code == "limit"


def test_the_long_words_are_sealed(store, monkeypatch):
    from cryptography.fernet import Fernet

    from app.utils import ltm_crypto
    monkeypatch.setenv("SANDY_LTM_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(ltm_crypto, "_fernet", None)
    monkeypatch.setattr(ltm_crypto, "_init_attempted", False)
    sid = _add()
    raw = store["sandy_skill_versions"].find_one({"skill_id": sid})
    assert ltm_crypto.encryption_ready()
    assert NEWS["steps"][0]["text"] not in str(raw) and NEWS["check"] not in str(raw)
    assert S.version(sid)["steps"][0]["text"] == NEWS["steps"][0]["text"]


def test_one_user_never_reads_or_changes_anothers_skill(store):
    sid = S.add(NEWS, activate=True, lang="ar")
    with active_user_profile_context(B):
        assert S.all_skills() == [] and S.get(sid) is None and S.version(sid) is None
        assert S.in_prompt(60) == [] and not S.remove(sid)
        assert not S.set_status(sid, S.PAUSED)
        with pytest.raises(S.SkillError):
            S.edit(sid, {"description": "x"})
    assert S.get(sid)["status"] == S.ACTIVE


def test_skills_are_erased_with_the_account_and_a_reset(store):
    from app.features import account_delete
    store["sandy_users"].insert_one({"_id": "userA", "skills_auto": True})
    for erase in (account_delete.wipe_account_data, account_delete.delete_account):
        _add()
        with active_user_profile_context(B):
            S.add(NEWS, activate=False, lang="ar")
        assert store["sandy_skills"].count_documents({"user_id": "userA"}) == 1
        erase("userA")
        assert store["sandy_skills"].count_documents({"user_id": "userA"}) == 0
        assert store["sandy_skill_versions"].count_documents({"user_id": "userA"}) == 0
        assert store["sandy_skills"].count_documents({"user_id": "userB"}) == 1
        assert not (store["sandy_users"].find_one({"_id": "userA"}) or {}).get("skills_auto")


def test_only_he_turns_on_auto_activation(store):
    store["sandy_users"].insert_one({"_id": "userA"})
    token = IN_TOOL.set(True)
    try:
        with pytest.raises(PermissionError):
            S.set_auto("userA", True)
    finally:
        IN_TOOL.reset(token)
    with pytest.raises(PermissionError):
        S.set_auto("userB", True)
    assert not S.auto_allowed("userA")
    assert S.set_auto("userA", True) and S.auto_allowed("userA")


def test_two_clean_trials_activate_a_draft_only_when_he_allowed_it(store):
    store["sandy_users"].insert_one({"_id": "userA"})
    sid = _add()

    def trial(corrected=False):
        S.start_trial(sid, turn_id="t", thread_id="th", version_n=S.get(sid)["current"])
        (row,) = S.trials_in("th")
        return S.settle_trial(row, corrected=corrected, user_id="userA")
    assert not trial() and not trial()
    assert S.get(sid)["status"] == S.DRAFT and S.get(sid)["successes"] == 2
    S.set_auto("userA", True)
    assert not trial(corrected=True) and S.get(sid)["successes"] == 0
    assert not trial() and trial()
    assert S.get(sid)["status"] == S.ACTIVE and S.get(sid)["activated_by"] == "auto"


def test_reading_a_skill_while_a_change_is_written_finds_its_newest_kept_words(store):
    """A writer takes its number before its words are in. A reading in that moment must find the
    newest kept version, not nothing (fe765fd7)."""
    sid = _add()
    store[S.COLLECTION].update_one({"_id": sid}, {"$inc": {"current": 1}})   # number taken
    now = S.version(sid)
    assert now is not None and now["description"] == NEWS["description"]


@pytest.mark.parametrize("change, key", [
    ({"name": ""}, "skill_needs_name"), ({"steps": []}, "skill_needs_steps"), ({"name": "x" * 51}, "skill_long_name"),
    ({"description": "x" * 81}, "skill_long_description"), ({"steps": ["خطوة"] * 16}, "skill_long_steps"),
    ({"steps": ["x" * 301]}, "skill_too_long")])
def test_what_keeps_a_skill_out_is_said_by_its_name(change, key):
    from app.brain import lang
    with pytest.raises(S.SkillError) as refused:
        S.clean({"name": "صباحية", "description": "ملخص", "steps": ["خطوة"], **change})
    assert refused.value.phrase() == key
    assert "{" not in lang.say(key, **{k: v for k, v in refused.value.slots.items() if k != "field"})
