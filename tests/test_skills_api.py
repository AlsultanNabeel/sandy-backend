"""The app's Skills screen (`api/skills_api.py`): his skills and their versions, turning a draft on
by his button, pause, resume, going back, delete and his permission for a draft to turn on by
itself; behind the `skills` switch, each user seeing and changing only his own."""
from __future__ import annotations

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.brain import lang
from app.features import skill_store as S
from app.utils.user_profiles import active_user_profile_context

NEWS = {"name": "ملخص الأخبار", "description": "أهم خمس أخبار",
        "steps": [{"text": "دوّري على الأخبار", "tool": "web_search"},
                  {"text": "قدّمي عني", "tool": "page_fill"}],
        "pitfalls": ["لا تكرري"], "check": "خمسة"}


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", '{"skills": ["userA", "userB"]}')
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid="userA"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _skill(user=A, activate=False):
    with active_user_profile_context(user):
        return S.add(NEWS, by_yes=True, activate=activate, lang="ar")


def test_the_list_shows_each_skill_its_version_and_the_steps_blocked_here(c):
    sid = _skill()
    body = c.get("/api/skills", headers=_h()).get_json()
    (row,) = body["skills"]
    assert row["id"] == sid and row["status"] == "draft" and row["version"] == 1
    assert row["blocked"] == 1 and row["tools"][0] == lang.PHRASES["tool_said_web_search"]["ar"]
    assert body["auto"] is False


def test_one_skill_whole_with_its_versions_and_an_old_one_read_only(c):
    sid = _skill()
    with active_user_profile_context(A):
        S.edit(sid, {"description": "أهم تلات"}, by_yes=True)
    whole = c.get(f"/api/skills/{sid}", headers=_h()).get_json()
    assert whole["version"] == 2 and whole["description"] == "أهم تلات"
    assert [s["blocked"] for s in whole["steps"]] == [False, True]
    assert [v["version"] for v in whole["versions"]] == [2, 1] and whole["versions"][0]["reason"] == "edit"
    old = c.get(f"/api/skills/{sid}/versions/1", headers=_h()).get_json()
    assert old["description"] == "أهم خمس أخبار" and old["steps"][0]["text"] == "دوّري على الأخبار"


def test_his_button_turns_a_draft_on_and_pause_and_resume(c):
    sid = _skill()
    assert c.post(f"/api/skills/{sid}/activate", headers=_h()).status_code == 200
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == "active" and S.get(sid)["activated_by"] == "screen"
    c.post(f"/api/skills/{sid}/pause", headers=_h())
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == "paused"
    c.post(f"/api/skills/{sid}/resume", headers=_h())
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == "active"


def test_going_back_is_a_new_version_and_a_gone_one_says_so(c):
    sid = _skill()
    with active_user_profile_context(A):
        S.edit(sid, {"description": "أهم تلات"}, by_yes=True)
    out = c.post(f"/api/skills/{sid}/rollback", json={"version": 1}, headers=_h()).get_json()
    assert out["version"] == 3 and out["restored_from"] == 1
    first = c.post(f"/api/skills/{sid}/rollback", json={"version": 0}, headers=_h())
    assert first.status_code == 400 and first.get_json()["message"] == lang.PHRASES["skill_no_older"]["ar"]


@pytest.mark.parametrize("asked", [2, 5])
def test_going_back_to_the_current_version_or_past_it_is_refused(c, asked):
    sid = _skill()
    with active_user_profile_context(A):
        S.edit(sid, {"description": "أهم تلات"}, by_yes=True)
    out = c.post(f"/api/skills/{sid}/rollback", json={"version": asked}, headers=_h())
    assert out.status_code == 400
    assert out.get_json()["message"] == lang.PHRASES["skill_is_current"]["ar"].format(v=lang.number(2))
    with active_user_profile_context(A):
        assert S.get(sid)["current"] == 2


def test_the_permission_is_his_own_setting(c):
    assert c.put("/api/skills/settings", json={"auto": True}, headers=_h()).get_json()["auto"] is True
    assert c.get("/api/skills", headers=_h()).get_json()["auto"] is True
    assert c.put("/api/skills/settings", json={"auto": "yes"}, headers=_h()).status_code == 400


def test_one_user_never_lists_opens_or_changes_anothers_skill(c):
    sid = _skill(activate=True)
    assert c.get("/api/skills", headers=_h("userB")).get_json()["skills"] == []
    for method, path in (("get", f"/api/skills/{sid}"), ("get", f"/api/skills/{sid}/versions/1"),
                         ("post", f"/api/skills/{sid}/activate"), ("post", f"/api/skills/{sid}/pause"),
                         ("post", f"/api/skills/{sid}/resume"), ("post", f"/api/skills/{sid}/rollback"),
                         ("delete", f"/api/skills/{sid}")):
        assert getattr(c, method)(path, headers=_h("userB")).status_code == 404, path
    with active_user_profile_context(A):
        assert S.get(sid)["status"] == "active"
    assert c.delete(f"/api/skills/{sid}", headers=_h()).status_code == 200
    with active_user_profile_context(A):
        assert S.all_skills() == []


def test_without_the_switch_no_route(c, monkeypatch):
    sid = _skill()
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    for method, path in (("get", "/api/skills"), ("get", f"/api/skills/{sid}"),
                         ("post", f"/api/skills/{sid}/activate"), ("delete", f"/api/skills/{sid}")):
        assert getattr(c, method)(path, headers=_h()).status_code == 404, path
    assert c.put("/api/skills/settings", json={"auto": True}, headers=_h()).status_code == 404
