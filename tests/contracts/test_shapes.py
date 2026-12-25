"""The shapes the current and the previous app and robot send and read (`shapes.py`), held
against the server's real code: the real routes, the real sockets' handshakes, the real
control link and OTA. A break names the field and who reads it, and where."""
from __future__ import annotations

import hashlib
import hmac
import json
import time

import mongomock
import pytest
from werkzeug.security import generate_password_hash

from app import db as appdb
from app.api import auth_handlers
from app.api.server import create_app
from app.features import users_store
from contracts import shapes

SHARED = b"shared-contract-key"


def broken(body, reads, call: str, users) -> list[str]:
    """Each field a client reads that the server's answer lacks or gives as another type."""
    out = []
    for path, (kind, where) in reads.items():
        head, _, rest = path.partition("[].")
        values = [body.get(head) if isinstance(body, dict) else None]
        if rest:
            values = [row.get(rest) if isinstance(row, dict) else None for row in (values[0] or [])]
            if not values:
                out.append(f"{call}: `{head}` came back empty, so `{rest}` cannot be held; "
                           f"{', '.join(users)} read it in {where}")
                continue
        for v in values:
            if v is None or not isinstance(v, kind) or (kind is int and isinstance(v, bool)):
                got = "missing" if v is None else type(v).__name__
                out.append(f"{call}: `{path}` is {got}, {kind.__name__} expected; "
                           f"{', '.join(users)} read it in {where}")
                break
    return out


@pytest.fixture
def server(monkeypatch):
    from app.brain import loop
    from app.features import usage_store
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setattr(loop, "run_turn", lambda message, **kw: {"final_response": "hi"})
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    d = mongomock.MongoClient().db
    appdb.configure(d)
    client = create_app(mongo_db=d).test_client()
    users_store.create_email_user(shapes.CONTRACT_EMAIL, generate_password_hash(shapes.CONTRACT_WORD))
    yield d, client
    appdb.reset()


def _ask(client, call: shapes.Call, version: str):
    headers = dict(shapes.APP_HEADERS[version])
    if call.signed_in:
        headers["Authorization"] = f"Bearer {auth_handlers.make_token('user', 'u1')}"
    return client.open(call.path, method=call.method, json=call.body, headers=headers)


@pytest.mark.parametrize("version", [shapes.APP_NOW, shapes.APP_BEFORE])
@pytest.mark.parametrize("call", shapes.APP_CALLS, ids=lambda c: f"{c.method} {c.path}")
def test_what_each_app_reads_back(server, call, version):
    _db, client = server
    for first in call.before:
        assert _ask(client, first, version).status_code < 300, f"{first.method} {first.path}"
    r = _ask(client, call, version)
    name = f"{call.method} {call.path}"
    assert r.status_code == call.status, f"{name}: {r.status_code}, {version} expects {call.status}"
    problems = broken(r.get_json(), call.reads, name, [version])
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("version", [shapes.APP_NOW, shapes.APP_BEFORE])
def test_the_chat_stream_each_app_reads(server, version):
    _db, client = server
    call = shapes.Call("POST", "/api/agent/stream", reads={}, body={"message": "hello"})
    r = _ask(client, call, version)
    events = [json.loads(line[6:]) for line in r.get_data(as_text=True).splitlines()
              if line.startswith("data: ")]
    assert r.status_code == 200 and events, f"the stream said nothing to {version}"
    problems = broken(events[-1], shapes.STREAM_DONE, "the chat stream's last event", [version])
    assert not problems, "\n".join(problems)
    for e in events[:-1]:
        assert set(e) & {"text", "step"}, f"an event {version} cannot read: {sorted(e)}"


# ── The sockets ─────────────────────────────────────────────────────────────

class _WS:
    def __init__(self, hello):
        self._hello = json.dumps(hello)
        self.sent: list = []
        self.environ = {"REMOTE_ADDR": "10.0.0.1"}

    def receive(self, timeout=None):
        return self._hello

    def send(self, data):
        self.sent.append(json.loads(data))


@pytest.mark.parametrize("version", [shapes.APP_NOW, shapes.APP_BEFORE])
def test_the_call_each_app_opens(server, version):
    from app.api.voice_ws import handshake
    ws = _WS({"type": "hello", "token": auth_handlers.make_token("user", "u1"),
              **shapes.APP_HELLO[version]})
    assert handshake._authenticate(ws, "test"), ws.sent
    problems = broken(ws.sent[-1], shapes.VOICE_APP, "the call's auth_ok", [version])
    assert not problems and ws.sent[-1]["type"] == "auth_ok", "\n".join(problems)


def _signed(device_id="sandy8421"):
    ts = int(time.time() * 1000)
    mac = hmac.new(SHARED, f"{device_id}{ts}".encode(), hashlib.sha256).hexdigest()
    return {"type": "hello", "device_id": device_id, "ts": ts, "hmac": mac}


@pytest.mark.parametrize("version", [shapes.ROBOT_NOW, shapes.ROBOT_BEFORE])
def test_the_robots_signed_hello_is_answered(server, monkeypatch, version):
    """Both versions sign the same hello today; each keeps its own run so a change to one
    version's hello is added here beside the other's."""
    from app.api.voice_ws import _config, handshake
    monkeypatch.setattr(_config, "_HMAC_KEY", SHARED)
    monkeypatch.setattr(handshake, "_HMAC_KEY", SHARED)
    ws = _WS(_signed())
    assert handshake._authenticate(ws, "test"), ws.sent
    problems = broken(ws.sent[-1], shapes.VOICE_ROBOT, "the robot's auth_ok", [version])
    assert not problems and ws.sent[-1]["type"] == "auth_ok", "\n".join(problems)


@pytest.mark.parametrize("version", [shapes.ROBOT_NOW, shapes.ROBOT_BEFORE])
def test_the_robots_info_beat_and_commands(server, monkeypatch, version):
    """Its `info` is kept (the app reads its version back), a `beat` is answered, and a
    command is the frame its link reads."""
    from app.api import control_ws
    from app.features import node_store
    from app.integrations import robot_link
    db, _client = server
    node_store.init_node_store(db)
    db["sandy_nodes"].insert_one({"node_id": "sandy8421", "user_id": "u1"})
    ws = _WS({})
    link = robot_link.Link(ws, "sandy8421", False)
    monkeypatch.setattr(robot_link, "ACK_WAIT_S", 0.01)
    control_ws._info(link, {"type": "info", "firmware_version": shapes.ROBOT_VERSION[version],
                            "outputs": [{"id": "screen", "kind": "pwm"}], "capabilities": []})
    control_ws._handle(link, json.dumps({"type": "beat", "uptime": 5}))
    link.command("screen", "text:hi")
    row = db["sandy_nodes"].find_one({"node_id": "sandy8421"})
    problems = broken(row, shapes.INFO_KEPT, "the robot's row after info", [version])
    problems += broken(ws.sent[0], shapes.BEAT_BACK, "the answer to a beat", [version])
    problems += broken(ws.sent[1], shapes.COMMAND, "a command", [version])
    assert not problems, "\n".join(problems)
    assert row["firmware_version"] == shapes.ROBOT_VERSION[version]


@pytest.mark.parametrize("version", [shapes.ROBOT_NOW, shapes.ROBOT_BEFORE])
def test_each_robot_fetches_its_update(server, version):
    from app.features import firmware_store
    _db, client = server
    v = shapes.ROBOT_VERSION[version]
    assert client.get("/api/firmware/manifest?device_id=sandy8421&v=9999.0").status_code == 204
    image = b"\xe9" + b"x" * 4000
    firmware_store.publish("9999.1", image, "ab" * 70, rollout=100)
    r = client.get(f"/api/firmware/manifest?device_id=sandy8421&v={v}")
    problems = broken(r.get_json(), shapes.MANIFEST, "the OTA manifest", [version])
    assert r.status_code == 200 and not problems, "\n".join(problems)
    got = client.get(r.get_json()["url"])
    assert got.status_code == 200 and got.get_data() == image, f"{version} cannot fetch its image"


def test_a_break_names_the_field_and_who_reads_it():
    said = broken({"items": [{"id": "1", "list": "l", "text": "t"}]},
                  {"items[].done": (bool, shapes.ITEM), "token": (str, shapes.AUTH)},
                  "GET /api/items", [shapes.APP_NOW, shapes.APP_BEFORE])
    assert said == [
        f"GET /api/items: `items[].done` is missing, bool expected; {shapes.APP_NOW}, "
        f"{shapes.APP_BEFORE} read it in {shapes.ITEM}",
        f"GET /api/items: `token` is missing, str expected; {shapes.APP_NOW}, "
        f"{shapes.APP_BEFORE} read it in {shapes.AUTH}"]
    assert broken({"done": "yes"}, {"done": (bool, "x")}, "c", ["a"]) == [
        "c: `done` is str, bool expected; a read it in x"]
