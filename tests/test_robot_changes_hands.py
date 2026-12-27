"""A robot goes from one account to another while something about it is still under way: what
was asked by, or meant for, the one who had it never reaches the one who has it. Each order is
set by hand (a step of one side runs inside a step of the other), over the real control link,
on a real MongoDB where one is given (`SANDY_TEST_MONGO_URI`)."""
from __future__ import annotations

import os
import threading
import time
import uuid

import mongomock
import pytest
from test_control_link import PARTS, ROBOT, SHARED, Robot, _as, _until

from app import db as appdb
from app.api import control_ws
from app.api.voice_ws import _config, calls, radio_relay
from app.features import (device_keys, device_store, node_provision, node_store, pair_presence,
                          robot_events, robot_voice, screen_sender, wifi_switch)
from app.integrations import robot_link
from app.utils import stopping

URI = os.getenv("SANDY_TEST_MONGO_URI", "")
SELLER, BUYER = "seller", "buyer"


@pytest.fixture
def db(monkeypatch):
    client = None
    if URI:
        from pymongo import MongoClient
        client = MongoClient(URI, serverSelectionTimeoutMS=5000)
        d = client[f"sandy_test_{uuid.uuid4().hex[:10]}"]
    else:
        d = mongomock.MongoClient()["t"]
    node_store.init_node_store(d)
    device_store.init_device_store(d)
    monkeypatch.setattr(_config, "_HMAC_KEY", SHARED)
    monkeypatch.setattr("app.api.voice_ws.handshake._HMAC_KEY", SHARED)
    monkeypatch.setattr(robot_link, "ACK_WAIT_S", 0.3)
    monkeypatch.setattr(robot_link, "_links", robot_link.RobotLinks())
    monkeypatch.setattr(control_ws, "POLL_S", 0.02)
    robot_voice._reset_for_tests()
    yield d
    stopping.STOPPING.set()
    _until(lambda: not robot_link.get_robot_link()._links)
    stopping.STOPPING.clear()
    _settled()
    robot_voice._reset_for_tests()
    appdb.reset()
    if client is not None:
        client.drop_database(d.name)
        client.close()


def _settled():
    control_ws._INGEST.submit(lambda: None).result(5)


def _pair(uid):
    with _as(uid):
        return node_store.pair_node("SANDY-8421")


def _release(uid):
    with _as(uid):
        return node_store.unpair_node(ROBOT)


def _open():
    """The board opens its link with the key it holds: the shared one until it has its own."""
    r = Robot()
    assert _until(lambda: r.types()[:1] == ["auth_ok"]), r.got
    assert _until(lambda: (robot_link.get_robot_link().get(ROBOT) or r).__dict__.get("ws") is r)
    return r


def _connect(**info):
    r = _open()
    r.say(type="info", **{**PARTS, **info})
    time.sleep(0.05)
    _settled()
    return r


def _owner(db):
    return (db["sandy_nodes"].find_one({"node_id": ROBOT}) or {}).get("user_id", "")


def _erases(r):
    return [v for ch, v in r.commands() if ch == "factory_reset"]


def _during(monkeypatch, where, name, work):
    """``work`` runs once inside the next call of ``where.name``, after what it reads was read."""
    real, once = getattr(where, name), []

    def step(*a, **k):
        out = real(*a, **k)
        if not once:
            once.append(1)
            work()
        return out
    monkeypatch.setattr(where, name, step)


def _alongside(work, wait=0.4):
    """Another request, on a thread of its own, given time to go as far as it can."""
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(wait)
    return t


# ── The erase a release owes ─────────────────────────────────────────────────

def _released_while_off(db):
    assert _pair(SELLER)["ok"]
    assert _release(SELLER)["erase_pending"]


def test_pairing_as_the_kept_erase_goes_waits_and_the_buyers_robot_gets_none(db, monkeypatch):
    _released_while_off(db)
    whose, side = [], []
    real = Robot.send

    def send(self, data):
        if "factory_reset" in data:
            whose.append(_owner(db))
        real(self, data)
    monkeypatch.setattr(Robot, "send", send)
    # The erase has seen that nobody owns it and is being signed: the buyer pairs right now,
    # and the board opens its link again as his.
    _during(monkeypatch, node_store, "_first_key",
            lambda: side.append(_alongside(lambda: _pair(BUYER) and _open())))
    _connect()
    assert BUYER not in whose
    assert whose                              # it went, while it was nobody's
    side[0].join(5)
    assert _owner(db) == BUYER
    r = _connect()
    r.say(type="beat", boots=9)
    time.sleep(0.05)
    _settled()
    assert _erases(r) == [] and set(whose) == {""}


def test_paired_before_the_kept_erase_goes_it_never_goes(db):
    _released_while_off(db)
    assert _pair(BUYER)["ok"]
    r = _connect()
    assert _erases(r) == [] and db["node_pending_erase"].count_documents({}) == 0


def test_the_erase_waits_while_someone_types_the_code_on_her_face(db):
    _released_while_off(db)
    db["node_pair_challenges"].insert_one(
        {"node_id": ROBOT, "tenant": BUYER, "expires_at": pair_presence._now()
         + pair_presence.timedelta(minutes=5)})
    assert _erases(_connect()) == []
    db["node_pair_challenges"].update_one({}, {"$set": {
        "expires_at": pair_presence._now() - pair_presence.timedelta(minutes=1)}})
    assert _erases(_connect())                # he left it: it is wiped as it was owed


def test_a_code_shown_before_someone_else_paired_her_is_worth_nothing_after(db):
    r = _connect()
    assert pair_presence.start(ROBOT, "early")["ok"]
    code = dict(r.commands())["pair_code"]
    assert _pair(BUYER)["ok"]
    assert pair_presence.confirm(ROBOT, "early", code)["error"] == "presence_missing"


def test_a_board_that_took_its_erase_is_not_erased_again_on_the_same_network(db):
    """A robot restarted once in its life counts no fewer after the wipe and the setup page."""
    assert _pair(SELLER)["ok"]
    r = _connect(boots=2, ssid="Home")
    assert _release(SELLER)["board_wiped"] and len(_erases(r)) == 1
    assert _erases(_connect(boots=2, ssid="Home")) == []
    assert db["node_pending_erase"].count_documents({}) == 0


# ── Two releases, and a pairing between them ─────────────────────────────────

def test_a_second_release_that_started_before_leaves_the_buyers_robot_alone(db, monkeypatch):
    assert _pair(SELLER)["ok"]
    first = _connect()
    later, sides = [], []

    def meanwhile():
        def rest():
            _release(SELLER)
            later.append(_pair(BUYER)["ok"])
            device_keys.issue_key(ROBOT)
            later.append(_connect())
        sides.append(_alongside(rest, 1.0))
    # The first release has read that the robot is his; before it does anything, the same
    # release again (a second press) goes through, and the buyer pairs.
    _during(monkeypatch, node_store, "_erase_commands", meanwhile)
    _release(SELLER)
    sides[0].join(8)
    assert later[0] is True and _owner(db) == BUYER
    assert _erases(later[1]) == [] and _erases(first)
    assert device_keys.get_key(ROBOT) is not None
    assert db["node_pending_erase"].count_documents({}) == 0


def test_a_new_key_asked_by_the_seller_does_not_drop_the_buyers(db, monkeypatch):
    assert _pair(SELLER)["ok"]
    kept, sides = [], []

    def meanwhile():
        def rest():
            _release(SELLER)
            _pair(BUYER)
            kept.append(device_keys.issue_key(ROBOT))
        sides.append(_alongside(rest))
    real, once = device_keys.revoke_key, []

    def revoke(node_id):
        if not once:                          # his ownership was read; the key goes next
            once.append(1)
            meanwhile()
        real(node_id)
    monkeypatch.setattr(device_keys, "revoke_key", revoke)
    device_keys.reopen_enrolment(SELLER, ROBOT)
    sides[0].join(5)
    assert _owner(db) == BUYER and kept[0]
    assert device_keys.get_key(ROBOT)["hex"] == kept[0]


def test_two_accounts_confirming_at_once_one_has_her(db):
    got = {}
    gate = threading.Barrier(2)

    def pair(uid):
        gate.wait()
        got[uid] = _pair(uid)
    sides = [threading.Thread(target=pair, args=(u,)) for u in ("one", "two")]
    [t.start() for t in sides]
    [t.join(5) for t in sides]
    assert sorted(r["ok"] for r in got.values()) == [False, True]
    won = next(u for u, r in got.items() if r["ok"])
    assert _owner(db) == won and device_keys.enrolment_open(ROBOT)


# ── What the seller sent, checked before and sent after ──────────────────────

def _took(r, channel):
    """Her own face is still shown what is true for whoever has her: only this channel counts."""
    return [v for ch, v in r.commands() if ch == channel]


def _sold(robots):
    def sell():
        _release(SELLER)
        assert _pair(BUYER)["ok"]
        robots.append(_connect())
    return sell


def _of_the_seller(db):
    assert _pair(SELLER)["ok"]
    r = _connect()
    r.answer = True
    return r


def test_a_devices_command_checked_before_never_reaches_the_buyer(db, monkeypatch):
    _of_the_seller(db)
    hers = []
    _during(monkeypatch, device_store, "tenant_owns_address", _sold(hers))
    with _as(SELLER):   # what the app, a scene, a reminder and her tools all send through
        sent = robot_link.get_robot_link().send_to_device(f"{ROBOT}/volume", "90")
    assert not sent and _took(hers[0], "volume") == []


def test_a_network_asked_before_never_reaches_the_buyer(db, monkeypatch):
    _of_the_seller(db)
    hers = []
    _during(monkeypatch, wifi_switch, "_payloads", _sold(hers))
    with _as(SELLER):
        assert wifi_switch.switch_network(ROBOT, "Home", "password1")["error"] == "not_sent"
    assert _took(hers[0], "wifi") == []


def test_the_rest_of_a_picture_never_reaches_the_buyer(db, monkeypatch):
    import io

    from PIL import Image
    first = _of_the_seller(db)
    hers, real = [], robot_link.RobotLinks.send_service

    def send(self, address, value):
        took = real(self, address, value)
        if address.endswith("/screen_img") and value.startswith("1:") and not hers:
            _sold(hers)()
        return took
    monkeypatch.setattr(robot_link.RobotLinks, "send_service", send)
    out = io.BytesIO()
    Image.new("RGB", (240, 240)).save(out, "PNG")
    with _as(SELLER):
        done = screen_sender.send_image(ROBOT, out.getvalue())
    assert done["error"] == "not_sent"
    assert len(_took(first, "screen_img")) == 2 and _took(hers[0], "screen_img") == []


def test_a_night_update_goes_in_its_owners_name(db):
    r = _of_the_seller(db)
    links = robot_link.get_robot_link()
    assert not links.send_service(f"{ROBOT}/ota", "")
    with _as(BUYER):
        assert not links.send_service(f"{ROBOT}/ota", "")
    with _as(SELLER):
        assert links.send_service(f"{ROBOT}/ota", "")
    assert _took(r, "ota") == [""]


# ── What was open for the seller ─────────────────────────────────────────────

def test_a_link_whose_hello_was_read_before_the_sale_opens_again(db, monkeypatch):
    assert _pair(SELLER)["ok"]

    class _Slots:
        """The hello was answered, the link is not here yet: she is sold at this moment."""
        def acquire(self, blocking=False):
            _release(SELLER)
            _pair(BUYER)
            return True

        def release(self):
            pass
    monkeypatch.setattr(control_ws, "slots", _Slots())
    r = Robot()
    assert _until(lambda: "renew" in r.types())
    r.thread.join(3)
    assert robot_link.get_robot_link().get(ROBOT) is None


def test_a_call_a_radio_and_waiting_words_of_the_seller_end(db):
    assert _pair(SELLER)["ok"]
    call = calls.claim(SELLER, ROBOT)
    on_his_phone = calls.claim("someone", "app")
    radio_relay._sockets[ROBOT] = object()
    robot_voice.push(ROBOT, b"\0" * 4000)
    try:
        assert _release(SELLER)["ok"]
        assert calls.told_to_end(call) and not calls.told_to_end(on_his_phone)
        assert ROBOT not in radio_relay._sockets
        assert not robot_voice.pending(ROBOT)
    finally:
        calls.release(SELLER, call)
        calls.release("someone", on_his_phone)
        radio_relay._sockets.pop(ROBOT, None)


def test_what_the_board_said_on_the_sellers_link_is_not_kept_for_the_buyer(db):
    _of_the_seller(db)
    old = robot_link.get_robot_link().get(ROBOT)
    _release(SELLER)
    assert _pair(BUYER)["ok"]
    control_ws._event(old, {"k": "boot", "why": "power", "t": int(time.time())})
    control_ws._ir(old, "nec:1:2")
    control_ws._beat(old, {"type": "beat", "ssid": "SellersHome", "uptime": 5})
    row = db["sandy_nodes"].find_one({"node_id": ROBOT})
    assert "last_ir" not in row and not (row.get("telemetry") or {}).get("ssid")
    assert db[robot_events.COLL].count_documents({"user_id": BUYER, "source": "board"}) == 0


def test_parts_made_as_she_is_released_do_not_stay_with_the_seller(db, monkeypatch):
    assert _pair(SELLER)["ok"]
    _during(monkeypatch, device_store, "_transport_owned", lambda: _release(SELLER))
    node_provision.provision_for_owner(ROBOT, SELLER, PARTS["outputs"])
    assert db["sandy_devices"].count_documents({"user_id": SELLER}) == 0
