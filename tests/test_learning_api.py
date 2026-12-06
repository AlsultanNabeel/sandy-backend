"""The app's Rules and Suggestions screens (`api/learning_api.py`, phase five): his rules read,
added, changed, paused and removed, and what she offers with today's count, each yes or no
from the screen; behind their switches, each user seeing only his own, errors in his language."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.brain import lang
from app.features import rules_store as R, suggestions_store as S
from app.utils.user_profiles import active_user_profile_context

PROPOSAL = {"tool": "schedule", "args": {"kind": "reminder", "text": "«خبز»؟"}}


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", '{"rules": ["userA", "userB"], "routines": ["userA", "userB"]}')
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    S.init_suggestions_store(brain_db)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid="userA", language=None):
    from app.api.auth_handlers import make_token
    head = {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}
    if language:
        head["X-Lang"] = language
    return head


def _rule(text="ردودك أقصر", profile=A):
    with active_user_profile_context(profile):
        return R.add(text, language="ar", source="chat")["rule"]


def _suggestion(profile=A, key="k1"):
    now = datetime.now(timezone.utc)
    routine = {"key": key, "source": "event", "what": {"name": "add", "args": {}}, "said": None,
               "cadence": "daily", "weekday": None, "at": "07:45",
               "seen": [now - timedelta(days=d) for d in range(1, 4)]}
    with active_user_profile_context(profile):
        S.note(routine, PROPOSAL)
        return next(r for r in S.listed() if r["key"] == key)


RULE_ROUTES = [("GET", "/api/rules"), ("POST", "/api/rules"), ("PATCH", "/api/rules/x"),
               ("DELETE", "/api/rules/x")]
SUGGESTION_ROUTES = [("GET", "/api/suggestions"), ("POST", "/api/suggestions/x/accept"),
                     ("POST", "/api/suggestions/x/refuse"), ("PUT", "/api/suggestions/weekly")]


@pytest.mark.parametrize("method,path", RULE_ROUTES + SUGGESTION_ROUTES)
def test_routes_answer_404_with_the_switch_off(c, monkeypatch, method, path):
    monkeypatch.setenv("SANDY_FLAGS", '{"rules": ["userB"], "routines": ["userB"]}')
    assert c.open(path, method=method, headers=_h(), json={"text": "x"}).status_code == 404


@pytest.mark.parametrize("method,path", RULE_ROUTES + SUGGESTION_ROUTES)
def test_signed_out_is_refused(c, method, path):
    assert c.open(path, method=method, json={}).status_code == 401


def test_each_screen_has_its_own_switch(c, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"rules": ["userA"]}')
    assert c.get("/api/rules", headers=_h()).status_code == 200
    assert c.get("/api/suggestions", headers=_h()).status_code == 404


def test_rules_are_listed_added_changed_and_removed(c):
    made = c.post("/api/rules", headers=_h(), json={"text": "  بلا   إيموجي "})
    assert made.status_code == 201
    rule = made.get_json()["rule"]
    assert rule["text"] == "بلا إيموجي" and rule["status"] == "active"
    again = c.post("/api/rules", headers=_h(), json={"text": "بلا إيموجي"})
    assert again.status_code == 200 and again.get_json()["rule"]["id"] == rule["id"]
    body = c.get("/api/rules", headers=_h()).get_json()
    assert body["max"] == R.MAX_RULES
    assert [(r["id"], r["text"], r["lang"], r["status"]) for r in body["rules"]] == [
        (rule["id"], "بلا إيموجي", "ar", "active")]
    assert body["rules"][0]["created_at"].endswith("+00:00")
    paused = c.patch(f"/api/rules/{rule['id']}", headers=_h(), json={"status": "paused"})
    assert paused.status_code == 200 and paused.get_json()["rule"]["status"] == "paused"
    edited = c.patch(f"/api/rules/{rule['id']}", headers=_h(), json={"text": "no emojis"})
    assert edited.get_json()["rule"]["text"] == "no emojis"
    assert c.delete(f"/api/rules/{rule['id']}", headers=_h()).status_code == 204
    assert c.get("/api/rules", headers=_h()).get_json()["rules"] == []


def test_the_twenty_first_rule_is_refused(c):
    for n in range(R.MAX_RULES):
        _rule(f"قاعدة رقم {chr(0x0627 + n)}")
    out = c.post("/api/rules", headers=_h(), json={"text": "وحدة كمان"})
    assert out.status_code == 409 and out.get_json()["error"] == "full"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_route_errors_are_phrases_in_his_language(c, language):
    cases = [(c.post("/api/rules", headers=_h(language=language), json={"text": "  "}), 400, "rule_empty"),
             (c.post("/api/rules", headers=_h(language=language), json={"text": "x" * 300}), 400, "rule_too_long"),
             (c.patch("/api/rules/nope", headers=_h(language=language), json={"status": "paused"}), 404,
              "rule_missing"),
             (c.delete("/api/rules/nope", headers=_h(language=language)), 404, "rule_missing"),
             (c.post("/api/suggestions/nope/accept", headers=_h(language=language)), 404, "suggestion_gone"),
             (c.post("/api/suggestions/nope/refuse", headers=_h(language=language), json={}), 404,
              "suggestion_gone"),
             (c.put("/api/suggestions/weekly", headers=_h(language=language),
                    json={"on": True, "weekday": 9, "at": "18:00"}), 400, "weekly_bad_day"),
             (c.put("/api/suggestions/weekly", headers=_h(language=language),
                    json={"on": True, "weekday": 6, "at": "6pm"}), 400, "weekly_bad_time")]
    rid = _rule()["id"]
    cases.append((c.patch(f"/api/rules/{rid}", headers=_h(language=language), json={"status": "x"}), 400,
                  "rule_bad_status"))
    for response, status, phrase in cases:
        assert response.status_code == status, phrase
        assert response.get_json()["message"] == lang.PHRASES[phrase][language], phrase


def test_suggestions_are_listed_with_todays_count(c):
    row = _suggestion()
    body = c.get("/api/suggestions", headers=_h()).get_json()
    assert body["today"] == {"offered": 0, "max": S.SUGGESTIONS_A_DAY}
    [shown] = body["suggestions"]
    assert shown["id"] == row["id"] and shown["status"] == "new" and shown["cadence"] == "daily"
    assert shown["at"] == "07:45" and shown["seen"] == 3
    with active_user_profile_context(A):
        assert shown["text"] == S.text(S.get(row["id"]))


def test_the_weekly_summary_is_read_set_and_turned_off_from_the_screen(c):
    assert c.get("/api/suggestions", headers=_h()).get_json()["weekly"] == {
        "on": False, "weekday": None, "at": None}
    out = c.put("/api/suggestions/weekly", headers=_h(), json={"on": True, "weekday": 6, "at": "18:00"})
    assert out.status_code == 200 and out.get_json() == {"weekly": {"on": True, "weekday": 6, "at": "18:00"}}
    assert c.get("/api/suggestions", headers=_h()).get_json()["weekly"]["at"] == "18:00"
    assert c.get("/api/suggestions", headers=_h("userB")).get_json()["weekly"]["on"] is False
    out = c.put("/api/suggestions/weekly", headers=_h(), json={"on": False})
    assert out.get_json() == {"weekly": {"on": False, "weekday": None, "at": None}}


def test_the_schedules_route_never_makes_a_weekly_summary(c):
    out = c.post("/api/schedules", headers=_h(), json={
        "kind": "weekly_summary", "text": "x", "fire_at": "2099-01-01T10:00:00Z", "recurrence": "weekly"})
    assert out.status_code == 400
    assert c.get("/api/suggestions", headers=_h()).get_json()["weekly"]["on"] is False


def test_a_yes_from_the_screen_runs_it_once_and_takes_nothing_from_the_day(c):
    from app.blocks import schedules
    row = _suggestion()
    out = c.post(f"/api/suggestions/{row['id']}/accept", headers=_h())
    assert out.status_code == 200
    body = out.get_json()
    assert body["ok"] and body["made"]["kind"] == "schedule" and body["reply"]
    again = c.post(f"/api/suggestions/{row['id']}/accept", headers=_h()).get_json()
    assert again["reply"] == lang.PHRASES["suggestion_done"]["ar"]
    with active_user_profile_context(A):
        assert len(schedules.list_schedules("reminder", status="pending")) == 1
        assert S.get(row["id"])["status"] == "accepted" and S.offered_today() == 0


def test_a_no_and_a_never_from_the_screen(c):
    first, second = _suggestion(key="k1"), _suggestion(key="k2")
    assert c.post(f"/api/suggestions/{first['id']}/refuse", headers=_h(), json={}).get_json() == {
        "status": "refused"}
    assert c.post(f"/api/suggestions/{second['id']}/refuse", headers=_h(),
                  json={"never": True}).get_json() == {"status": "dropped"}


def test_anothers_rule_and_suggestion_answer_404(c):
    rule, row = _rule(profile=B), _suggestion(profile=B)
    assert c.get("/api/rules", headers=_h()).get_json()["rules"] == []
    assert c.get("/api/suggestions", headers=_h()).get_json()["suggestions"] == []
    for method, path, body in [("PATCH", f"/api/rules/{rule['id']}", {"status": "paused"}),
                               ("DELETE", f"/api/rules/{rule['id']}", None),
                               ("POST", f"/api/suggestions/{row['id']}/accept", None),
                               ("POST", f"/api/suggestions/{row['id']}/refuse", {"never": True})]:
        assert c.open(path, method=method, headers=_h(), json=body).status_code == 404, path
    with active_user_profile_context(B):
        assert R.get(rule["id"])["status"] == "active" and S.get(row["id"])["status"] == "new"
