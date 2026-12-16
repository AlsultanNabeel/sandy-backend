"""Two accounts over the real HTTP API: what one owns, the other can neither read nor change.

The stores are proved tenant scoped one by one (`test_tenant_isolation.py`,
`test_isolation_more.py`); this is the same promise through the routes the app calls, with
the other account holding the first one's ids: its devices and robots, conversations, lists,
log and schedules, photos and browser fills.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId
from brain_fakes import brain_db  # noqa: F401 — fixture

from app.utils.user_profiles import active_user_profile_context

A, B = "userA", "userB"
NODE = "8421"


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _as(uid):
    return active_user_profile_context({"chat_id": uid, "permissions": "all", "relation": "user"})


def _text(r) -> str:
    """The answer as text, its Arabic as written (the JSON escapes it)."""
    return json.dumps(r.get_json(), ensure_ascii=False)


def _refused(r):
    """Not done and nothing said of whether it exists: a 404, or a 400 that names no owner."""
    assert r.status_code in (400, 404), (r.status_code, r.get_json())


# ── devices and robots ─────────────────────────────────────────────────────────

@pytest.fixture()
def a_robot(c, brain_db, monkeypatch):  # noqa: F811
    from app.integrations import device_publisher

    sent = []
    monkeypatch.setattr(device_publisher, "get_device_publisher", lambda: type(
        "P", (), {"send_to_topic": lambda self, topic, payload: sent.append(topic) or True})())
    brain_db["sandy_nodes"].insert_one({"node_id": NODE, "user_id": A, "label": "ساندي",
                                        "last_seen": datetime.now(timezone.utc)})
    r = c.post("/api/devices", headers=_h(A), json={
        "name": "lamp", "label": "الضو", "control_type": "switch",
        "transport": {"kind": "node", "node_id": NODE, "output": "relay1"}})
    assert r.status_code == 200, r.get_json()
    return sent


def test_another_account_never_sees_or_drives_my_devices(c, brain_db, a_robot):  # noqa: F811
    assert c.get("/api/devices", headers=_h(B)).get_json()["items"] == []
    _refused(c.patch("/api/devices/lamp", headers=_h(B), json={"label": "مسروق"}))
    _refused(c.post("/api/devices/lamp/control", headers=_h(B), json={"action": "on"}))
    _refused(c.delete("/api/devices/lamp", headers=_h(B)))
    assert a_robot == [], "a command went out on another account's word"
    mine = c.get("/api/devices", headers=_h(A)).get_json()["items"]
    assert [(d["name"], d["label"]) for d in mine] == [("lamp", "الضو")]


def test_another_account_cannot_add_a_device_on_my_robot(c, a_robot):
    r = c.post("/api/devices", headers=_h(B), json={
        "name": "spy", "label": "x", "control_type": "switch",
        "transport": {"kind": "node", "node_id": NODE, "output": "relay2"}})
    _refused(r)
    assert c.get("/api/devices", headers=_h(B)).get_json()["items"] == []


def test_another_account_never_sees_renames_releases_or_moves_my_robot(c, brain_db, a_robot):  # noqa: F811
    assert c.get("/api/nodes", headers=_h(B)).get_json()["items"] == []
    _refused(c.patch(f"/api/nodes/{NODE}", headers=_h(B), json={"label": "لي"}))
    _refused(c.delete(f"/api/nodes/{NODE}", headers=_h(B)))
    moved = c.post(f"/api/nodes/{NODE}/wifi", headers=_h(B),
                   json={"ssid": "evil", "password": "12345678"})
    _refused(moved)
    assert moved.get_json()["error"] == "not_yours"
    _refused(c.post(f"/api/nodes/{NODE}/ir/learn", headers=_h(B)))
    _refused(c.get(f"/api/nodes/{NODE}/ir/last", headers=_h(B)))
    assert a_robot == []
    node = brain_db["sandy_nodes"].find_one({"node_id": NODE})
    assert node["user_id"] == A and node["label"] == "ساندي"


# ── conversations ──────────────────────────────────────────────────────────────

def test_another_account_never_reads_or_writes_my_conversation(c):
    cid = uuid.uuid4().hex
    assert c.post(f"/api/conversations/{cid}/messages", headers=_h(A),
                  json={"role": "user", "text": "سر العيلة"}).status_code == 200
    _refused(c.get(f"/api/conversations/{cid}", headers=_h(B)))
    # Rename and delete are idempotent for the app (an «ok» on nothing matched): the proof is
    # that nothing of A's changed, below.
    c.patch(f"/api/conversations/{cid}", headers=_h(B), json={"title": "لي"})
    _refused(c.post(f"/api/conversations/{cid}/messages", headers=_h(B),
                    json={"role": "user", "text": "دخيل"}))
    _refused(c.post(f"/api/conversations/{cid}/rewind", headers=_h(B), json={}))
    c.delete(f"/api/conversations/{cid}", headers=_h(B))
    listed = _text(c.get("/api/conversations", headers=_h(B)))
    found = c.get("/api/conversations/search", query_string={"q": "سر"}, headers=_h(B))
    assert cid not in listed and "سر العيلة" not in _text(found)
    mine = c.get(f"/api/conversations/{cid}", headers=_h(A))
    assert mine.status_code == 200 and "سر العيلة" in _text(mine)
    assert "دخيل" not in _text(mine) and mine.get_json()["title"] != "لي"


# ── blocks: the log, lists and schedules ──────────────────────────────────────

def test_another_account_never_reads_or_changes_my_log_lists_or_schedules(c):
    when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    entry = c.post("/api/entries", headers=_h(A),
                   json={"kind": "note", "text": "رقم الخزنة"}).get_json()
    item = c.post("/api/items", headers=_h(A),
                  json={"list": "shopping", "text": "دوا الضغط"}).get_json()
    sched = c.post("/api/schedules", headers=_h(A),
                   json={"kind": "reminder", "text": "موعد الدكتور", "fire_at": when}).get_json()
    ids = {"entry": entry["item"]["id"], "item": item["id"], "schedule": sched["id"]}

    for path in ("/api/entries", "/api/items", "/api/items/lists", "/api/schedules"):
        seen = _text(c.get(path, headers=_h(B)))
        assert not any(w in seen for w in ("رقم الخزنة", "دوا الضغط", "موعد الدكتور")), path

    _refused(c.patch(f"/api/entries/{ids['entry']}", headers=_h(B), json={"text": "x"}))
    _refused(c.delete(f"/api/entries/{ids['entry']}", headers=_h(B)))
    _refused(c.patch(f"/api/items/{ids['item']}", headers=_h(B), json={"done": True}))
    _refused(c.delete(f"/api/items/{ids['item']}", headers=_h(B)))
    _refused(c.patch(f"/api/schedules/{ids['schedule']}", headers=_h(B), json={"text": "x"}))
    _refused(c.post(f"/api/schedules/{ids['schedule']}/snooze", headers=_h(B),
                    json={"minutes": 10}))
    _refused(c.post(f"/api/schedules/{ids['schedule']}/seen", headers=_h(B)))
    _refused(c.delete(f"/api/schedules/{ids['schedule']}", headers=_h(B)))

    mine = "".join(_text(c.get(p, headers=_h(A)))
                   for p in ("/api/entries", "/api/items", "/api/schedules"))
    assert all(w in mine for w in ("رقم الخزنة", "دوا الضغط", "موعد الدكتور"))
    assert '"done": true' not in _text(c.get("/api/items", headers=_h(A)))


# ── photos ─────────────────────────────────────────────────────────────────────

def test_another_account_never_sees_fetches_or_deletes_my_photo(c, brain_db, monkeypatch):  # noqa: F811
    from app.features import photo_album

    monkeypatch.setattr(photo_album, "_gridfs", object())
    oid = ObjectId()
    brain_db["sandy_photos"].insert_one({
        "_id": oid, "chat_id": A, "name": "جواز السفر", "ai_caption": "", "tags": ["وثائق"],
        "created_at": datetime.now(timezone.utc)})
    assert c.get("/api/photos", headers=_h(B)).get_json()["items"] == []
    assert "وثائق" not in _text(c.get("/api/photos/albums", headers=_h(B)))
    _refused(c.get(f"/api/photos/{oid}/file", headers=_h(B)))
    _refused(c.delete(f"/api/photos/{oid}", headers=_h(B)))
    assert brain_db["sandy_photos"].find_one({"_id": oid}) is not None
    assert [p["id"] for p in c.get("/api/photos", headers=_h(A)).get_json()["items"]] == [str(oid)]


# ── browser fills ──────────────────────────────────────────────────────────────

def test_another_account_never_sees_or_watches_my_fill(c, monkeypatch):
    from app.brain import tools_browser
    from app.features import browser_job

    monkeypatch.setattr(tools_browser, "offered", lambda uid: True)
    with _as(A):
        browser_job._coll().insert_one({
            "_id": "job-a", "site": "bank.example", "status": browser_job.HELD, "closed_at": None,
            "live": "https://steel.example/view/abc", "thread_id": A,
            "created_at": datetime.now(timezone.utc), "updated_at": datetime.now(timezone.utc)})
    assert c.get("/api/browser/jobs", headers=_h(B)).get_json()["jobs"] == []
    _refused(c.get("/api/browser/jobs/job-a", headers=_h(B)))
    _refused(c.get("/api/browser/jobs/job-a/live", headers=_h(B)))
    _refused(c.get("/api/browser/jobs/job-a/shot", headers=_h(B)))
    assert [j["id"] for j in c.get("/api/browser/jobs", headers=_h(A)).get_json()["jobs"]] == ["job-a"]
    assert c.get("/api/browser/jobs/job-a/live", headers=_h(A)).status_code == 200
