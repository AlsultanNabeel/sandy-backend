"""The app's page of listening sessions (`api/listen_api.py`).

Until 16 Dec 2026 a session could only be reached by talking to her. The page lists his ended
and saved sessions with their kept summary, opens one with its words, and saves, drops or adds
its tasks through her own tools; a press on «add the tasks» is his yes. Behind the `listen`
switch, and never another account's sessions.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.features import listen_store as LS
from app.utils.user_profiles import active_user_profile_context

DIGEST = {"title": "اجتماع المشروع", "summary": "حكوا عن التسليم.", "points": ["التسليم الخميس"],
          "tasks": [{"text": "سلّم المشروع", "due": "الخميس"}, {"text": "احجز القاعة", "due": ""}]}


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", '{"listen": ["userA", "userB"]}')
    from app.api.server import create_app
    from app.brain import tools_listen
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    monkeypatch.setattr(tools_listen, "_summarised", lambda said, uid: DIGEST)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid="userA"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _session(profile=A, digest=True, ended=True):
    with active_user_profile_context(profile):
        sid = LS.open_session("robot", "ar")
        LS.append(sid, 0, ["التسليم الخميس", "لازم نحجز القاعة"])
        if ended:
            LS.end(sid, 600)
        if digest:
            LS.keep_digest(sid, DIGEST)
        return sid


def test_off_is_no_such_page(c, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert c.get("/api/listen", headers=_h()).status_code == 404


def test_the_list_shows_ended_sessions_with_their_summary_newest_first(c):
    first = _session()
    # Begun a minute earlier: two sessions opened in the same millisecond have no order (CI).
    with active_user_profile_context(A):
        row = LS.get(first)
        LS._coll().update_one({"_id": row["_id"]},
                              {"$set": {"started_at": row["started_at"] - timedelta(minutes=1)}})
    second = _session(digest=False)
    _session(ended=False)                    # still open: not on the page
    got = c.get("/api/listen", headers=_h()).get_json()["sessions"]
    assert [s["id"] for s in got] == [second, first]
    s = got[1]
    assert s["status"] == "ended" and s["channel"] == "robot" and s["minutes"] == 10
    assert s["title"] == "اجتماع المشروع" and s["points"] == ["التسليم الخميس"]
    assert s["tasks"][0] == {"n": 1, "text": "سلّم المشروع", "due": "الخميس", "added": False}
    assert got[0]["title"] == "" and got[0]["tasks"] == []


def test_one_session_opens_with_its_words(c):
    sid = _session()
    got = c.get(f"/api/listen/{sid}", headers=_h()).get_json()["session"]
    assert got["lines"] == ["التسليم الخميس", "لازم نحجز القاعة"]
    assert c.get("/api/listen/nope", headers=_h()).status_code == 404


def test_save_keeps_it_as_a_note(c, brain_db):  # noqa: F811
    sid = _session()
    r = c.post(f"/api/listen/{sid}/save", headers=_h()).get_json()
    assert r["ok"] and r["reply"]
    assert brain_db["sandy_entries"].count_documents({"kind": "note"}) == 1
    assert c.get("/api/listen", headers=_h()).get_json()["sessions"][0]["status"] == "saved"


def test_discard_drops_the_words(c):
    sid = _session()
    assert c.post(f"/api/listen/{sid}/discard", headers=_h()).get_json()["ok"]
    assert c.get("/api/listen", headers=_h()).get_json()["sessions"] == []


def test_the_press_adds_the_tasks_without_asking_again(c, brain_db):  # noqa: F811
    sid = _session()
    r = c.post(f"/api/listen/{sid}/tasks", json={"which": [2]}, headers=_h()).get_json()
    assert r["ok"]
    rows = list(brain_db["sandy_items"].find({"list": "tasks"}))
    assert [row["text"] for row in rows] == ["احجز القاعة"]
    tasks = c.get("/api/listen", headers=_h()).get_json()["sessions"][0]["tasks"]
    assert [t["added"] for t in tasks] == [False, True]


def test_another_account_never_sees_or_touches_it(c):
    sid = _session()
    assert c.get("/api/listen", headers=_h("userB")).get_json()["sessions"] == []
    assert c.get(f"/api/listen/{sid}", headers=_h("userB")).status_code == 404
    assert c.post(f"/api/listen/{sid}/discard", headers=_h("userB")).get_json()["ok"] is False
    assert len(c.get("/api/listen", headers=_h()).get_json()["sessions"]) == 1
