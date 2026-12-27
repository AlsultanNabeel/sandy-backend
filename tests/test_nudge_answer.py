"""A daily-question answer is saved under the question it answers, and only a question
she asked: the id used to be written into the profile's field path as it came."""
import mongomock
import pytest
from accounts import agreed


@pytest.fixture()
def c(monkeypatch):
    from app.api.server import create_app

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    db = mongomock.MongoClient().db
    db["sandy_users"].insert_one(agreed(_id="u1", onboarding={}))
    return create_app(mongo_db=db).test_client(), db


def _h():
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id='u1')}"}


@pytest.mark.parametrize("qid", ["$where", "a.b", "unknown_question"])
def test_an_id_she_never_asked_is_refused(c, qid):
    client, db = c
    r = client.post("/api/daily-nudge/answer", json={"qid": qid, "answer": "x"}, headers=_h())
    assert r.status_code == 400 and r.get_json()["error"] == "unknown_question"
    assert db["sandy_users"].find_one({"_id": "u1"})["onboarding"] == {}


def test_a_real_question_is_saved(c):
    client, db = c
    r = client.post("/api/daily-nudge/answer", json={"qid": "unwind", "answer": "المشي"},
                    headers=_h())
    assert r.status_code == 200
    assert db["sandy_users"].find_one({"_id": "u1"})["onboarding"]["nudge_answers"] == {"unwind": "المشي"}


@pytest.fixture()
def asked(c, monkeypatch):
    from app.api import daily_nudge_api
    monkeypatch.setattr(daily_nudge_api, "_is_question_day", lambda: True)
    monkeypatch.setattr(daily_nudge_api, "_generate_agenda", lambda *_a: "يومك خفيف")
    client, db = c
    return client, db, client.get("/api/daily-nudge", headers=_h()).get_json()


def test_a_skipped_question_is_gone_today_on_every_device(asked, monkeypatch):
    from app.api import daily_nudge_api
    client, _db, q = asked
    assert client.post("/api/daily-nudge/skip", json={"qid": q["qid"]}, headers=_h()).status_code == 200
    assert client.get("/api/daily-nudge", headers=_h()).get_json() == {"kind": "none"}
    monkeypatch.setattr(daily_nudge_api, "_today", lambda: "2099-01-02")
    later = client.get("/api/daily-nudge", headers=_h()).get_json()
    assert later["kind"] == "question" and later["qid"] != q["qid"], "the skipped one came straight back"


def test_a_skipped_question_comes_back_after_the_others(asked, monkeypatch):
    from app.api import daily_nudge_api
    client, _db, q = asked
    seen = []
    for day in range(1, len(daily_nudge_api._QUESTIONS) + 1):
        monkeypatch.setattr(daily_nudge_api, "_today", lambda day=day: f"2099-01-{day:02d}")
        qid = client.get("/api/daily-nudge", headers=_h()).get_json()["qid"]
        client.post("/api/daily-nudge/skip", json={"qid": qid}, headers=_h())
        seen.append(qid)
    assert sorted(seen) == sorted(daily_nudge_api._QUESTIONS)
    monkeypatch.setattr(daily_nudge_api, "_today", lambda: "2099-02-01")
    assert client.get("/api/daily-nudge", headers=_h()).get_json()["qid"] == q["qid"]


@pytest.mark.parametrize("qid", ["$where", "a.b", ""])
def test_only_a_question_she_asks_is_skipped(asked, qid):
    client, db, _q = asked
    assert client.post("/api/daily-nudge/skip", json={"qid": qid}, headers=_h()).status_code == 400
    assert db["sandy_users"].find_one({"_id": "u1"})["onboarding"] == {}


def test_her_questions_switched_off_stop_today_and_after(asked, monkeypatch):
    from app.api import daily_nudge_api
    client, _db, _q = asked
    client.post("/api/notification-settings", json={"question": False}, headers=_h())
    assert client.get("/api/daily-nudge", headers=_h()).get_json() == {"kind": "none"}
    monkeypatch.setattr(daily_nudge_api, "_today", lambda: "2099-01-02")
    assert client.get("/api/daily-nudge", headers=_h()).get_json() == {"kind": "agenda", "text": "يومك خفيف"}


def test_todays_question_is_skipped_by_talk_once(asked):
    from app.api import daily_nudge_api
    from app.utils.user_profiles import active_user_profile_context, as_user
    client, db, _q = asked
    with active_user_profile_context(as_user("u1")):
        assert daily_nudge_api.skip_today(db, "u1") is True
        assert daily_nudge_api.skip_today(db, "u1") is False
    assert client.get("/api/daily-nudge", headers=_h()).get_json() == {"kind": "none"}


def test_an_answered_question_does_not_come_back_the_same_day(c, monkeypatch):
    from app.api import daily_nudge_api
    client, _db = c
    monkeypatch.setattr(daily_nudge_api, "_is_question_day", lambda: True)
    asked = client.get("/api/daily-nudge", headers=_h()).get_json()
    assert asked["kind"] == "question"
    assert client.get("/api/daily-nudge", headers=_h()).get_json() == asked
    client.post("/api/daily-nudge/answer", json={"qid": asked["qid"], "answer": "المشي"}, headers=_h())
    assert client.get("/api/daily-nudge", headers=_h()).get_json() == {"kind": "none"}
