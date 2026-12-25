"""Two accounts over the real HTTP API: what one owns, the other can neither read nor change.

The stores are proved tenant scoped one by one (`test_tenant_isolation.py`,
`test_isolation_more.py`); this is the same promise through the routes the app calls, with
the other account holding the first one's ids: its devices and robots, conversations, lists,
log and schedules, photos and browser fills.

The last part walks every route the app serves and every tool she can call, from the code
(`url_map`, `HANDLERS`): a second account with the first one's ids and names, in every
collection the code opens, changes, deletes and reads nothing of it. A route added tomorrow is
walked with no line written here; a socket or a job says which test proves it instead.
"""
from __future__ import annotations

import copy
import itertools
import json
import os
import re
import socket
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from bson import ObjectId
from brain_fakes import brain_db  # noqa: F401 — fixture
from test_every_collection_is_erased_or_excused import collections_in_code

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
    from app.integrations import robot_link

    sent = []
    monkeypatch.setattr(robot_link, "get_robot_link", lambda: type(
        "P", (), {"send_to_device": lambda self, address, payload: sent.append(address) or True})())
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
    from app.features import browser_store

    monkeypatch.setattr(tools_browser, "offered", lambda uid: True)
    with _as(A):
        browser_store._coll().insert_one({
            "_id": "job-a", "site": "bank.example", "status": browser_store.HELD, "closed_at": None,
            "live": "https://steel.example/view/abc", "thread_id": A,
            "created_at": datetime.now(timezone.utc), "updated_at": datetime.now(timezone.utc)})
    assert c.get("/api/browser/jobs", headers=_h(B)).get_json()["jobs"] == []
    _refused(c.get("/api/browser/jobs/job-a", headers=_h(B)))
    _refused(c.get("/api/browser/jobs/job-a/live", headers=_h(B)))
    _refused(c.get("/api/browser/jobs/job-a/shot", headers=_h(B)))
    assert [j["id"] for j in c.get("/api/browser/jobs", headers=_h(A)).get_json()["jobs"]] == ["job-a"]
    assert c.get("/api/browser/jobs/job-a/live", headers=_h(A)).status_code == 200


# ── every route and every tool, walked ──────────────────────────────────────────

MARK = "a-only-" + uuid.uuid4().hex[:10]
# What A's rows say past the marker. B types the marker to look for them by name, and an answer
# may say back what B typed; only this, which B never types, shows that A's row came back.
DEEP = "deep-" + uuid.uuid4().hex[:10]
WORDS = f"{MARK} {DEEP}"

# Not walked, each with its reason and the test that proves it instead.
NOT_WALKED = {
    "static": ("files of the web page, no account data", None),
    "index": ("the web page itself", None),
    "_voice_stream": ("a call is by the token's account alone, it takes no id of another",
                      "tests/test_voice_ws_integration.py::test_a_bad_hello_is_refused_with_its_code"),
    "_voice_enroll": ("one enrolment per account, by its token",
                      "tests/test_places_are_shared_fairly.py::"
                      "test_an_enrolment_ends_in_its_time_and_an_account_has_one"),
    "_control_stream": ("the robot's socket, by its own device key, never an account's token",
                        "tests/test_review_device_keys.py::test_enrol_then_only_the_own_key_works"),
}
# The periodic jobs bootstrap starts, read from its code, and the test that each keeps every
# account's rows to that account.
JOBS = {
    "start_nudge_scheduler": "tests/test_nudge_scheduler.py::"
                             "test_each_user_gets_it_at_eight_on_their_own_clock",
    "start_schedule_runner": "tests/test_schedule_runner.py::"
                             "test_the_tick_runs_each_tenant_in_its_own_scope",
}
# Calls that would leave the machine or start a model; the walk keeps them local and cheap.
_TENANT_FIELDS = ("user_id", "chat_id", "thread_id", "owner", "tenant")


@pytest.fixture()
def app(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    real = socket.socket.connect

    def local_only(self, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise OSError("the walk never leaves this machine")
        return real(self, address)
    monkeypatch.setattr(socket.socket, "connect", local_only)
    made = create_app(mongo_db=brain_db)
    made.config["SANDY_TEST_DB"] = brain_db
    return made


def _made_by_routes(c) -> list[str]:
    """What the app makes for A through its own routes, as the phone makes it: the ids."""
    when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    made = [c.post("/api/entries", headers=_h(A), json={"kind": "note", "text": WORDS}),
            c.post("/api/items", headers=_h(A), json={"list": "shopping", "text": WORDS}),
            c.post("/api/schedules", headers=_h(A),
                   json={"kind": "reminder", "text": WORDS, "fire_at": when})]
    cid = uuid.uuid4().hex
    made.append(c.post(f"/api/conversations/{cid}/messages", headers=_h(A),
                       json={"role": "user", "text": WORDS}))
    ids = [cid]
    for r in made:
        assert r.status_code == 200, r.get_json()
        body = r.get_json()
        ids.append(str(body.get("id") or (body.get("item") or {}).get("id")))
    return ids + [MARK, "shopping"]


def _a_row_everywhere(db) -> list[str]:
    """A row of A's in every collection the code opens, by a string id and by an ObjectId."""
    ids = []
    now = datetime.now(timezone.utc)
    for name in sorted(collections_in_code()):
        if name.endswith((".files", ".chunks")):
            continue
        for row_id in (f"a-{name}", ObjectId()):
            doc = {"_id": row_id, "text": WORDS, "name": WORDS, "title": WORDS, "label": WORDS,
                   "node_id": NODE, "created_at": now, "updated_at": now, "last_seen": now}
            doc.update({f: A for f in _TENANT_FIELDS})
            db[name].insert_one(doc)
            ids.append(str(row_id))
    return ids + [MARK, NODE]


def _snapshot(db) -> dict:
    return {(name, str(d["_id"])): d for name in db.list_collection_names()
            for d in db[name].find({"$or": [{f: A} for f in _TENANT_FIELDS]})}


def _filled(rule, values):
    """The rule's path with each of its parts given each value (an int part takes 1)."""
    parts = sorted(rule.arguments)
    kinds = {a: rule._converters[a].__class__.__name__ for a in parts}
    for combo in itertools.product(values, repeat=len(parts)) if len(parts) == 1 else \
            ((v,) * len(parts) for v in values):
        args = {a: (1 if kinds[a] == "IntegerConverter" else v) for a, v in zip(parts, combo)}
        yield rule.rule if not parts else _build(rule, args)


def _build(rule, args):
    path = rule.rule
    for name, value in args.items():
        for conv in ("", "int:", "path:", "string:"):
            path = path.replace(f"<{conv}{name}>", str(value))
    return path


# These end the account's sign-in, so they come last: walked first, every call after them was
# refused as signed out and the walk proved nothing.
_ENDS_THE_SIGN_IN = ("api_account_sign_out_others", "api_account_reset", "api_account_delete")


# Signing in answers 401 to a wrong password, and publishing a release or registering a board's
# first key to a wrong release key, signed in or not (the last has its own test below).
_SIGNS_IN = ("api_auth_", "api_email_", "firmware_publish", "firmware_rollout",
             "firmware_board_key")


def _walk(c, uid, values, methods=None):
    """Every route, every method (or only ``methods``), as uid: the answers' text by
    (method, rule). Every answer before the routes that end the sign-in is one to a signed-in
    account, or the walk stops there."""
    seen = {}
    rules = sorted(c.application.url_map.iter_rules(),
                   key=lambda r: _ENDS_THE_SIGN_IN.index(r.endpoint) + 1
                   if r.endpoint in _ENDS_THE_SIGN_IN else 0)
    for rule in rules:
        if rule.endpoint in NOT_WALKED:
            continue
        for method in sorted((methods or rule.methods) & rule.methods - {"HEAD", "OPTIONS"}):
            for path in _filled(rule, values):
                body = {"id": values[0], "ids": values[:3], "text": "b", "title": "b"}
                r = c.open(path, method=method, headers=_h(uid),
                           json=None if method == "GET" else body)
                assert r.status_code != 401 or rule.endpoint in _ENDS_THE_SIGN_IN \
                    or rule.endpoint.startswith(_SIGNS_IN), (
                    f"{method} {path} answered as signed out: the walk would prove nothing")
                seen.setdefault((method, rule.rule), []).append(r.get_data(as_text=True))
    return seen


def _nothing_reached(c, db, values) -> None:
    before = copy.deepcopy(_snapshot(db))
    seen = _walk(c, B, values)
    leaked = sorted(k for k, texts in seen.items() if any(DEEP in t for t in texts))
    assert not leaked, f"another account's answer held my data: {leaked}"
    after = _snapshot(db)
    gone = sorted(k for k in before if k not in after)
    changed = sorted(k for k in before if k in after and after[k] != before[k])
    assert not gone, f"another account deleted my rows: {gone[:20]}"
    assert not changed, f"another account changed my rows: {changed[:20]}"


def test_an_account_can_never_register_a_boards_first_key(c, brain_db, monkeypatch):  # noqa: F811
    """Only the release key does, whoever is signed in and whatever the board's state."""
    from app import config
    from app.features import device_keys
    monkeypatch.setattr(config, "SANDY_FIRMWARE_TOKEN", "the-release-key")
    first, other = "ab" * 32, "cd" * 32

    def post(headers, key, **more):
        return c.post("/api/firmware/board-key", headers=headers,
                      json={"pair": "SANDY-9", "key": key, **more}).status_code
    assert post(_h(B), other) == 401
    assert brain_db["sandy_factory_keys"].count_documents({}) == 0
    assert post({"Authorization": "Bearer the-release-key"}, first) == 200
    assert post(_h(B), other, replace=True) == 401
    assert device_keys.factory_key("sandy9") == first.encode()


def test_what_the_app_made_for_me_is_out_of_another_accounts_reach(app):
    c = app.test_client()
    values = _made_by_routes(c)
    _nothing_reached(c, app.config["SANDY_TEST_DB"], values)
    # The walk reaches data: made as A, it finds A's own marker on the routes that read it.
    mine = {k for k, texts in _walk(c, A, values, {"GET"}).items()
            if any(DEEP in t for t in texts)}
    for read in (("GET", "/api/entries"), ("GET", "/api/items"), ("GET", "/api/schedules"),
                 ("GET", "/api/conversations/<cid>")):
        assert read in mine, f"the walk never read {read} even as its owner: {sorted(mine)}"


def test_a_row_of_mine_in_any_collection_is_out_of_another_accounts_reach(app):
    _nothing_reached(app.test_client(), app.config["SANDY_TEST_DB"],
                     _a_row_everywhere(app.config["SANDY_TEST_DB"]))


def _named_test_exists(ref: str) -> bool:
    path, _, name = ref.partition("::")
    full = Path(__file__).resolve().parents[1] / path
    return full.is_file() and re.search(rf"^def {re.escape(name)}\(", full.read_text(), re.M)


def test_every_socket_and_job_names_a_test_that_exists():
    """A reason for a route that is gone is a reason for nothing, and a job bootstrap starts
    with no isolation test fails here, like a route with none fails the walk."""
    import mongomock

    from app.api.server import create_app
    os.environ.setdefault("JWT_SECRET", "x" * 32)
    endpoints = {r.endpoint for r in create_app(mongo_db=mongomock.MongoClient().db)
                 .url_map.iter_rules()}
    assert not set(NOT_WALKED) - endpoints, set(NOT_WALKED) - endpoints
    boot = (Path(__file__).resolve().parents[1] / "cloud/app/bootstrap.py").read_text()
    started = set(re.findall(r"\b(start_\w+)\(get_db\(\)\)", boot))
    assert started == set(JOBS), f"a job with no isolation test named: {started ^ set(JOBS)}"
    missing = [ref for ref in [*JOBS.values(), *(r for _, r in NOT_WALKED.values() if r)]
               if not _named_test_exists(ref)]
    assert not missing, missing


def test_no_tool_of_hers_reaches_my_data_for_another_account(app, monkeypatch):
    """Every tool she can call, called in B's turn with A's ids and names, B's yes already given:
    nothing of A's changes, goes, or comes back. The tools come from the code (`HANDLERS`)."""
    from app.brain import tools
    from app.brain.ctx import TurnCtx
    from app.utils.user_profiles import active_user_profile_context

    db = app.config["SANDY_TEST_DB"]
    c = app.test_client()
    values = _made_by_routes(c)
    before = copy.deepcopy(_snapshot(db))
    leaked = []
    with active_user_profile_context({"chat_id": B, "permissions": "all", "relation": "user"}):
        for name in sorted(tools.HANDLERS):
            for value in values:
                ctx = TurnCtx(user_id=B, turn_id=f"walk-{name}")
                ctx.confirmed = True
                args = {"id": value, "ids": [value], "match_text": value, "query": value,
                        "text": value, "list": "shopping", "everything": True}
                try:
                    out = tools.execute(name, args, ctx)
                except Exception:  # noqa: BLE001 — a tool that breaks on odd words reached nothing
                    continue
                if DEEP in json.dumps(out, ensure_ascii=False, default=str):
                    leaked.append(name)
    assert not leaked, f"a tool showed another account my data: {sorted(set(leaked))}"
    after = _snapshot(db)
    assert not [k for k in before if k not in after], "a tool deleted my rows for another account"
    assert not [k for k in before if k in after and after[k] != before[k]], \
        "a tool changed my rows for another account"
