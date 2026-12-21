"""The shared factory broker login reaches pairing only, never a paired robot.

Every board carries the same factory login (its factory partition), and esptool reads it
off any one robot. It used to live on `sandy/node/<id>/…` like everything else, so on the
broker it needed `sandy/node/#`: whoever read it off one robot could subscribe to every
customer's robot and publish to its `ir`, `mood` or `ota`. Now a board on the factory login
lives under its own tree, `sandy/pair/<id>/…`, where it sends its heartbeat and takes only
the pairing code and its signed erase. The broker gives that login `sandy/pair/#` and
nothing else; a board moves to `sandy/node/<id>/…` once it has its own login.
"""
from __future__ import annotations

import json
from pathlib import Path

import mongomock
import pytest

from app import db as appdb
from app.features import node_store

_FW = Path(__file__).resolve().parent.parent / "firmware/brain-core/main/sandy_mqtt.c"


def _fn(src: str, head: str) -> str:
    """The definition, not a forward declaration: the head followed by its open brace."""
    start = next(i for i in range(len(src)) if src.startswith(head, i)
                 and src[i:src.index("\n", i)].rstrip().endswith("{"))
    body = src[start:]
    return body[:body.index("\n}\n")]


# ── The board ────────────────────────────────────────────────────────────────

def test_the_board_on_the_factory_login_lives_under_the_pairing_tree():
    src = _FW.read_text(encoding="utf-8")
    assert '"sandy/pair/%s"' in src and '"sandy/node/%s"' in src
    # Which tree follows the login it connects with, and the will goes with it.
    tree = _fn(src, "static void use_tree(")
    assert "last_will.topic" in tree
    assert "use_tree(on_factory_login(s_user))" in _fn(src, "static void creds_load(")
    assert "use_tree(on_factory_login(s_user))" in _fn(src, "static void creds_revert(")
    # A new login is always the board's own, so trying it moves the board to its node tree.
    assert "use_tree(false)" in _fn(src, "static void _apply_pending_credentials(")


def test_on_the_pairing_tree_the_board_takes_only_the_code_and_its_erase():
    src = _FW.read_text(encoding="utf-8")
    dispatch = _fn(src, "static void _dispatch(")
    gate = dispatch[dispatch.index("s_on_pair_tree"):dispatch.index('!strcmp(out, "mood")')]
    assert '"pair_code"' in gate and '"factory_reset"' in gate and "return;" in gate
    # And sends nothing there but its heartbeat: no event, no IR code.
    assert "s_on_pair_tree" in _fn(src, "bool mqtt_publish_node(")
    assert "s_on_pair_tree" in _fn(src, "static bool send_event(")


# ── The server ───────────────────────────────────────────────────────────────

@pytest.fixture
def store():
    from app.features import device_store

    d = mongomock.MongoClient().db
    device_store.init_device_store(d)
    node_store.init_node_store(d)
    yield d
    appdb.reset()


def _beat(tree: str, body: dict) -> None:
    from app.integrations import mqtt_ingest
    mqtt_ingest._handle_message(f"sandy/{tree}/sandy8421/status", json.dumps(body).encode())


def test_the_server_listens_to_the_pairing_tree_for_heartbeats_only():
    from app.integrations import mqtt_ingest

    assert mqtt_ingest._PAIR_STATUS_SUB == "sandy/pair/+/status"
    subs = []

    class _Client:
        def subscribe(self, topics):
            subs.extend(t for t, _ in topics)

    mqtt_ingest._on_connect(_Client(), None, None, 0)
    assert "sandy/pair/+/status" in subs
    assert not any(s.startswith("sandy/pair/") and s != "sandy/pair/+/status" for s in subs)


def test_a_new_robot_on_the_factory_login_is_there_for_pairing(store):
    _beat("pair", {"online": True})
    assert node_store.unpaired_board_present("sandy8421")
    assert node_store.unpaired_topic("sandy8421", "pair_code") == "sandy/pair/sandy8421/pair_code"


def test_a_released_robot_still_on_its_own_login_hears_on_its_node_tree(store):
    _beat("node", {"online": True})
    assert node_store.unpaired_topic("sandy8421", "factory_reset") == \
        "sandy/node/sandy8421/factory_reset"


def test_the_pairing_code_goes_where_the_robot_listens(store, monkeypatch):
    from app.features import pair_presence

    sent = []

    class _Client:
        def publish_service(self, topic, payload):
            sent.append(topic)
            return True

    monkeypatch.setattr("app.integrations.device_publisher.get_device_publisher",
                        lambda: _Client())
    _beat("pair", {"online": True})
    assert pair_presence.start("sandy8421", "alice")["sent"] is True
    assert sent == ["sandy/pair/sandy8421/pair_code"]


def test_a_paired_robot_heard_on_the_factory_login_is_not_counted_as_there(store):
    """Its commands go to its node tree, which the factory login cannot hear: the app must
    not show it there until it is on its own login (handed over at its first call)."""
    store["sandy_nodes"].insert_one({"node_id": "sandy8421", "user_id": "alice",
                                     "online": False, "outputs": []})
    _beat("pair", {"online": True, "firmware_version": "9.9.9"})
    row = store["sandy_nodes"].find_one({"node_id": "sandy8421"})
    assert row["online"] is False and "last_seen" not in row
    assert not row.get("firmware_version")


def test_a_pending_erase_reaches_a_released_robot_on_the_factory_login(store, monkeypatch):
    from datetime import datetime, timezone

    from app.api.voice_ws import _config

    monkeypatch.setattr(_config, "_HMAC_KEY", b"shared-secret")
    sent = []

    class _Client:
        def publish_service(self, topic, payload):
            sent.append(topic)
            return True

    monkeypatch.setattr("app.integrations.device_publisher.get_device_publisher",
                        lambda: _Client())
    store["node_pending_erase"].insert_one({"_id": "sandy8421",
                                            "since": datetime.now(timezone.utc)})
    _beat("pair", {"online": True})
    assert sent == ["sandy/pair/sandy8421/factory_reset"]


def test_on_the_pairing_tree_only_the_code_and_the_erase_are_published():
    from app.integrations.device_publisher import DevicePublisher

    publisher = DevicePublisher()
    out = []
    publisher._publish = lambda topic, payload: out.append(topic) or True
    for ok in ("sandy/pair/8421/pair_code", "sandy/pair/8421/factory_reset"):
        assert publisher.publish_service(ok, "x") is True, ok
    for bad in ("sandy/pair/8421/wifi", "sandy/pair/8421/ota", "sandy/pair/8421/radio",
                "sandy/pair/8421/ir", "sandy/other/8421/pair_code"):
        assert publisher.publish_service(bad, "x") is False, bad
