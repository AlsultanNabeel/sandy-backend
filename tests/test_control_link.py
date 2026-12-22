"""The robot's control link (`api/control_ws`, `integrations/robot_link`), driven over a
stand-in socket: the signed hello, a command and its ack, who is there, what a robot nobody
paired may be sent, and how a link ends."""
from __future__ import annotations

import hashlib
import hmac
import json
import queue
import threading
import time

import mongomock
import pytest
from simple_websocket import ConnectionClosed

from app import db as appdb
from app.api import control_ws
from app.api.voice_ws import _config
from app.api.voice_ws import session as sess
from app.features import device_keys, device_store, node_store
from app.integrations import robot_link
from app.utils import stopping
from app.utils.user_profiles import active_user_profile_context

SHARED = b"shared-test-key"
ROBOT = "sandy8421"
PARTS = {"outputs": [{"id": "volume", "kind": "audio"}, {"id": "screen", "kind": "pwm"},
                     {"id": "ir", "kind": "ir"}],
         "capabilities": ["screen_busy"], "firmware_version": "0.13.23", "boots": 3}
_ts = [0]


def _as(uid):
    return active_user_profile_context({"chat_id": uid, "user_id": uid, "relation": "user"})


def _until(what, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.01)
    return False


class Robot:
    """The board's end: signs its hello, takes commands and answers them."""

    def __init__(self, node_id=ROBOT, key=SHARED, kv=None, hello=None, answer=True):
        self.environ = {"REMOTE_ADDR": "10.0.0.1"}
        self.inbox: "queue.Queue" = queue.Queue()
        self.got: list = []
        self.answer = answer
        self.gone = False
        _ts[0] = ts = max(int(time.time() * 1000), _ts[0] + 1)
        mac = hmac.new(key, f"{node_id}{ts}".encode(), hashlib.sha256).hexdigest()
        self.inbox.put(json.dumps(hello or {"type": "hello", "device_id": node_id, "ts": ts,
                                            "hmac": mac, **({"kv": kv} if kv else {})}))
        self.thread = threading.Thread(target=control_ws._control_stream, args=(self,), daemon=True)
        self.thread.start()

    # what the server's socket library gives
    def receive(self, timeout=None):
        try:
            item = self.inbox.get(timeout=timeout)
        except queue.Empty:
            return None
        if item is None:
            raise ConnectionClosed(1000, "bye")
        return item

    def send(self, data):
        if self.gone:
            raise ConnectionClosed(1000, "bye")
        m = json.loads(data)
        self.got.append(m)
        if m["type"] == "cmd" and self.answer is not None:
            self.say(type="ack", id=m["id"], ok=self.answer)

    # the board
    def say(self, **message):
        self.inbox.put(json.dumps(message))

    def leave(self):
        self.gone = True
        self.inbox.put(None)
        self.thread.join(3)

    def commands(self):
        return [(m["ch"], m["v"]) for m in self.got if m["type"] == "cmd"]

    def types(self):
        return [m["type"] for m in self.got]


@pytest.fixture
def server(monkeypatch):
    d = mongomock.MongoClient().db
    device_store.init_device_store(d)
    node_store.init_node_store(d)
    links = robot_link.RobotLinks()
    monkeypatch.setattr(robot_link, "_links", links)
    monkeypatch.setattr(robot_link, "ACK_WAIT_S", 0.3)
    monkeypatch.setattr(control_ws, "POLL_S", 0.02)
    monkeypatch.setattr(_config, "_HMAC_KEY", SHARED)
    monkeypatch.setattr(sess, "_HMAC_KEY", SHARED)
    stopping.STOPPING.clear()
    yield d
    stopping.STOPPING.set()          # every link of the test ends
    _until(lambda: not links._links)
    stopping.STOPPING.clear()
    control_ws._INGEST.submit(lambda: None).result(3)
    appdb.reset()


@pytest.fixture
def paired(server):
    """u1's robot, on its own confirmed key; returns (db, connect)."""
    with _as("u1"):
        assert node_store.pair_node("SANDY-8421")["ok"]
    own = bytes.fromhex(device_keys.issue_key(ROBOT))
    device_keys.confirm_key(ROBOT)

    def connect(answer=True):
        r = Robot(key=own, kv=2, answer=answer)
        assert _until(lambda: r.types()[:1] == ["auth_ok"]), r.got
        r.say(type="info", **PARTS)
        assert _until(lambda: _row(server).get("firmware_version") == "0.13.23"
                      and robot_link.get_robot_link().get(ROBOT)
                      and robot_link.get_robot_link().get(ROBOT).ws is r)
        # The row is written before its parts become devices: wait for the whole message.
        control_ws._INGEST.submit(lambda: None).result(3)
        return r
    return server, connect


def _row(db):
    return db["sandy_nodes"].find_one({"node_id": ROBOT}) or {}


def _volume(uid="u1", value="40"):
    with _as(uid):
        return robot_link.get_robot_link().send_to_device(f"{ROBOT}/volume", value)


# ── The hello ───────────────────────────────────────────────────────────────

def test_a_robot_is_let_in_by_its_own_signature_and_is_online(paired):
    db, connect = paired
    r = connect()
    assert "limited" not in r.got[0]
    assert _row(db)["online"] is True
    with _as("u1"):
        assert {d["name"] for d in device_store.list_devices()} >= {"sandy_volume", "sandy_ir"}
        assert all(d["online"] for d in device_store.list_devices())


def test_a_wrong_signature_opens_no_link(paired):
    r = Robot(key=b"another", kv=2)
    assert _until(lambda: r.got)
    assert r.got == [{"type": "error", "msg": "auth_fail"}]
    assert robot_link.get_robot_link().get(ROBOT) is None


def test_an_accounts_token_is_no_robot(server, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api.auth_handlers import make_token
    r = Robot(hello={"type": "hello", "token": make_token("user", "u1")})
    assert _until(lambda: r.got and r.got[-1] == {"type": "error", "msg": "auth_fail"})
    r.thread.join(2)
    assert robot_link.get_robot_link().report()["open"] == 0


def test_with_every_link_taken_a_robot_is_told_and_the_thread_goes_back(paired, monkeypatch):
    monkeypatch.setattr(control_ws, "slots", threading.BoundedSemaphore(1))
    control_ws.slots.acquire()
    own = bytes.fromhex(device_keys.get_key(ROBOT)["hex"])
    r = Robot(key=own, kv=2)
    assert _until(lambda: {"type": "error", "msg": "server_busy"} in r.got)
    r.thread.join(2)
    assert not r.thread.is_alive()


# ── Commands ────────────────────────────────────────────────────────────────

def test_a_command_is_done_when_the_robot_says_so(paired):
    _, connect = paired
    r = connect()
    assert _volume() == robot_link.Sent(True)
    assert ("volume", "40") in r.commands()
    ids = [m["id"] for m in r.got if m["type"] == "cmd"]
    assert len(ids) == len(set(ids))


def test_no_word_back_is_no_answer_and_does_not_hang(paired):
    _, connect = paired
    r = connect()
    r.answer = None
    began = time.monotonic()
    assert _volume() == robot_link.Sent(False, "no_answer")
    assert time.monotonic() - began < 2


def test_a_no_from_the_robot_is_refused(paired):
    _, connect = paired
    r = connect()
    r.answer = False
    assert _volume() == robot_link.Sent(False, "refused")


def test_with_no_link_nothing_is_sent(paired):
    _, connect = paired
    connect().leave()
    assert _volume() == robot_link.Sent(False, "offline")


def test_a_link_that_ends_while_a_command_waits_ends_the_wait(paired, monkeypatch):
    _, connect = paired
    r = connect()
    r.answer = None
    monkeypatch.setattr(robot_link, "ACK_WAIT_S", 10)
    out = []
    t = threading.Thread(target=lambda: out.append(_volume()))
    t.start()
    assert _until(lambda: ("volume", "40") in r.commands())
    r.leave()
    t.join(3)
    assert out == [robot_link.Sent(False, "no_answer")]


def test_another_account_never_reaches_it(paired):
    _, connect = paired
    r = connect()
    before = r.commands()
    assert _volume("u2") == robot_link.Sent(False, "refused")
    assert r.commands() == before


def test_a_late_ack_is_not_taken_for_the_next_command(paired):
    _, connect = paired
    r = connect()
    r.answer = None
    assert _volume().why == "no_answer"
    late = [m["id"] for m in r.got if m["type"] == "cmd"][-1]
    out = []
    t = threading.Thread(target=lambda: out.append(_volume(value="41")))
    t.start()
    assert _until(lambda: ("volume", "41") in r.commands())
    r.say(type="ack", id=late, ok=True)
    t.join(3)
    assert out == [robot_link.Sent(False, "no_answer")]


# ── What it says ────────────────────────────────────────────────────────────

def test_a_beat_is_answered_and_moves_last_seen(paired):
    db, connect = paired
    r = connect()
    db["sandy_nodes"].update_one({"node_id": ROBOT}, {"$unset": {"last_seen": ""}})
    r.say(type="beat", volume=55)
    assert _until(lambda: "beat" in r.types())
    assert _until(lambda: _row(db).get("last_seen") and _row(db)["telemetry"]["volume"] == 55)
    assert _row(db)["telemetry"]["boots"] == 3, "a beat dropped what only the opening says"


def test_a_robot_that_opens_its_link_is_shown_what_runs_now(paired):
    """Sent from the ingest worker, so the link's own thread is free to read their acks."""
    _, connect = paired
    r = connect()
    assert _until(lambda: {"focus", "busy"} <= {c for c, _ in r.commands()})
    assert _until(lambda: robot_link.get_robot_link().stats["acked"] >= 2)


def test_a_code_it_caught_and_an_event_are_kept(paired):
    db, connect = paired
    r = connect()
    r.say(type="ir", code="9000,4500,560")
    r.say(type="event", e={"k": "wake", "why": "heard"})
    assert _until(lambda: _row(db).get("last_ir") == "9000,4500,560")
    assert _until(lambda: db["sandy_robot_events"].find_one({"kind": "wake", "user_id": "u1"}))


def test_rubbish_is_counted_and_the_link_stays(paired):
    _, connect = paired
    r = connect()
    r.inbox.put("not json")
    r.inbox.put(b"\x00\x01")
    r.inbox.put("[1]")
    assert _until(lambda: robot_link.get_robot_link().stats["errors"] == 3)
    assert _volume()


def test_the_queue_behind_a_stalled_database_is_bounded(paired, monkeypatch):
    _, connect = paired
    r = connect()
    assert control_ws._INGEST._max_workers == 1, "messages would be stored out of order"
    monkeypatch.setattr(control_ws, "_INGEST_MAX_PENDING", 0)
    r.say(type="beat", volume=1)
    assert _until(lambda: robot_link.get_robot_link().stats["dropped"] >= 1)


# ── How a link ends ─────────────────────────────────────────────────────────

def test_a_closed_link_is_offline_at_once(paired):
    db, connect = paired
    r = connect()
    r.leave()
    assert _until(lambda: _row(db)["online"] is False)
    assert db["sandy_robot_events"].find_one({"kind": "offline"})["why"] == "link_closed"


def test_a_silent_link_is_dropped(paired, monkeypatch):
    db, connect = paired
    r = connect()
    monkeypatch.setattr(control_ws, "DEAD_S", 0.1)
    r.thread.join(3)
    assert not r.thread.is_alive()
    assert _until(lambda: _row(db)["online"] is False)


def test_the_newest_link_is_the_robots_and_the_older_leaves_it_online(paired):
    db, connect = paired
    older = connect()
    newer = connect()
    older.thread.join(3)
    assert not older.thread.is_alive()
    control_ws._INGEST.submit(lambda: None).result(3)
    assert _row(db)["online"] is True
    assert _volume() and ("volume", "40") in newer.commands()


def test_a_server_going_down_says_restart_and_does_not_call_it_offline(paired):
    db, connect = paired
    r = connect()
    stopping.STOPPING.set()
    r.thread.join(3)
    assert not r.thread.is_alive() and r.types()[-1] == "restart"
    control_ws._INGEST.submit(lambda: None).result(3)
    assert _row(db)["online"] is True
    assert db["sandy_robot_events"].count_documents({"kind": "offline"}) == 0


def test_the_pool_does_not_hold_the_server_open(monkeypatch):
    """Its worker is joined as Python exits and can be waiting on the database: past Heroku's
    thirty seconds the process is killed."""
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(control_ws, "_INGEST", pool)
    control_ws._drop_pending_ingest()
    with pytest.raises(RuntimeError):
        pool.submit(lambda: None)


# ── A robot nobody paired ───────────────────────────────────────────────────

def test_a_new_robot_takes_the_pairing_code_and_its_erase_only(server):
    r = Robot()
    assert _until(lambda: r.got) and r.got[0] == {"type": "auth_ok", "limited": True}
    r.say(type="info", **PARTS)
    assert _until(lambda: node_store.unpaired_board_present(ROBOT))
    links = robot_link.get_robot_link()
    assert links.send_service(f"{ROBOT}/pair_code", "123456")
    for channel in ("wifi", "ota", "radio", "busy", "screen_img"):
        assert links.send_service(f"{ROBOT}/{channel}", "x").why == "refused", channel
    assert r.commands() == [("pair_code", "123456")]
    r.say(type="event", e={"k": "wake", "why": "heard"})
    r.say(type="ir", code="1,2,3")
    r.say(type="beat")
    assert _until(lambda: "beat" in r.types())
    assert server["sandy_robot_events"].count_documents({}) == 0


def test_pairing_opens_the_link_again_with_everything_and_its_own_key(server, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    c = create_app(mongo_db=server).test_client()
    h = {"Authorization": f"Bearer {make_token('user', 'u1')}"}

    r = Robot()
    assert _until(lambda: r.got)
    r.say(type="info", **PARTS)
    assert _until(lambda: node_store.unpaired_board_present(ROBOT))
    assert c.post("/api/nodes/pair", json={"code": "SANDY-8421"}, headers=h).status_code == 202
    code = dict(r.commands())["pair_code"]
    done = c.post("/api/nodes/pair/confirm", json={"code": "SANDY-8421", "presence": code}, headers=h)
    assert done.status_code == 200, done.get_json()
    assert r.types()[-1] == "renew"
    r.thread.join(3)
    assert not r.thread.is_alive()

    again = Robot()
    assert _until(lambda: again.got)
    assert "limited" not in again.got[0] and len(again.got[0]["device_key"]) == 64
    again.say(type="info", **PARTS)
    assert _until(lambda: server["sandy_devices"].find_one({"name": "sandy_volume"}))
    assert _row(server)["online"] is True
    assert _volume() and ("volume", "40") in again.commands()


def test_a_release_erases_it_then_limits_its_link(paired):
    _, connect = paired
    r = connect()
    with _as("u1"):
        out = node_store.unpair_node(ROBOT)
    assert out["ok"] and out["board_wiped"] is True
    assert [c for c, _ in r.commands()][-1] == "factory_reset" and r.types()[-1] == "renew"
    r.thread.join(3)
    assert not r.thread.is_alive()


def test_a_re_key_opens_the_link_again(paired, monkeypatch):
    db, connect = paired
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    r = connect()
    c = create_app(mongo_db=db).test_client()
    other = c.post(f"/api/devices/{ROBOT}/rekey",
                   headers={"Authorization": f"Bearer {make_token('user', 'u2')}"})
    assert other.status_code == 404 and "renew" not in r.types()
    mine = c.post(f"/api/devices/{ROBOT}/rekey",
                  headers={"Authorization": f"Bearer {make_token('user', 'u1')}"})
    assert mine.status_code == 200
    assert _until(lambda: "renew" in r.types())


def test_diagnose_counts_links_and_names_no_robot(paired):
    _, connect = paired
    connect()
    report = robot_link.get_robot_link().report()
    assert report["open"] == 1 and report["opened"] == 1
    assert ROBOT not in json.dumps(report)


def test_the_route_is_there():
    from app.api.server import create_app
    app = create_app(mongo_db=mongomock.MongoClient().db)
    assert "/robot" in {r.rule for r in app.url_map.iter_rules()}
