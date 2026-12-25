"""A board prepared with a first key of its own: only that key speaks for it until it is paired,
and signs what it is sent. A board prepared with the shared key goes on as before."""
from __future__ import annotations

import hashlib
import hmac

import pytest
from test_review_device_keys import SHARED, _auth, _hello
from test_review_device_keys import db as keys_db  # noqa: F401
from test_review_device_keys import rotated_ltm_key  # noqa: F401

from app.api.voice_ws import _config
from app.features import device_keys, node_store

FIRST = "ab" * 32


@pytest.fixture
def board(keys_db, monkeypatch):  # noqa: F811
    """A prepared board nobody has paired yet."""
    monkeypatch.setattr(_config, "_HMAC_KEY", SHARED)
    assert device_keys.register_factory_key("sandy7", FIRST) is None
    return keys_db


def _pair(db):
    db["sandy_nodes"].insert_one({"node_id": "sandy7", "user_id": "owner-7"})
    device_keys.open_enrolment("sandy7")


def test_only_its_first_key_speaks_for_it_before_pairing(board):
    ok, reply = _auth(_hello("sandy7", FIRST.encode()))
    assert ok and reply["limited"]
    ok, reply = _auth(_hello("sandy7", SHARED))
    assert not ok and reply["msg"] == "auth_fail"


def test_only_its_first_key_takes_its_own_key_while_it_is_paired(board):
    _pair(board)
    ok, reply = _auth(_hello("sandy7", SHARED))
    assert not ok and reply["msg"] == "auth_fail" and "device_key" not in reply
    ok, reply = _auth(_hello("sandy7", FIRST.encode()))
    assert ok
    assert _auth(_hello("sandy7", bytes.fromhex(reply["device_key"]), kv=2))[0]


def test_another_boards_first_key_does_not_speak_for_it(board):
    assert device_keys.register_factory_key("sandy8", "cd" * 32) is None
    assert _auth(_hello("sandy7", b"cd" * 32))[1]["msg"] == "auth_fail"


def test_released_it_goes_back_to_its_first_key(board):
    _pair(board)
    own = bytes.fromhex(_auth(_hello("sandy7", FIRST.encode()))[1]["device_key"])
    _auth(_hello("sandy7", own, kv=2))
    board["sandy_nodes"].delete_one({"node_id": "sandy7"})
    device_keys.revoke_key("sandy7")
    assert _auth(_hello("sandy7", own, kv=2))[1]["msg"] == "key_unknown"
    assert _auth(_hello("sandy7", FIRST.encode()))[0]
    assert not _auth(_hello("sandy7", SHARED))[0]


def test_its_erase_and_commands_are_signed_with_its_first_key(board):
    assert node_store.signing_keys("sandy7") == [FIRST.encode()]
    _, ms, mac = node_store._erase_command("sandy7").split(":")
    assert mac == hmac.new(FIRST.encode(), f"factory_reset|sandy7|{ms}".encode(),
                           hashlib.sha256).hexdigest()
    assert node_store.signing_keys("sandy9") == [SHARED]


def test_its_kept_erase_is_sent_with_its_first_key(board, monkeypatch):
    from app.integrations import robot_link
    sent = []

    class _Link:
        def send_service(self, _topic, command):
            sent.append(command)
            return False
    monkeypatch.setattr(robot_link, "get_robot_link", _Link)
    monkeypatch.setattr(node_store, "_erase_command", lambda _n, key, *_: key.decode())
    board["node_pending_erase"].insert_one({"_id": "sandy7", "sent_at": None})
    node_store._resend_erase("sandy7")
    assert sent == [FIRST]


def test_a_first_key_that_cannot_be_read_is_our_fault(board, rotated_ltm_key):  # noqa: F811
    assert device_keys.register_factory_key("sandy7", FIRST, replace=True) is None
    rotated_ltm_key()
    for key in (FIRST.encode(), SHARED):
        ok, reply = _auth(_hello("sandy7", key))
        assert not ok and reply["msg"] == "server_error"


def test_a_board_someone_holds_is_never_given_another_first_key(board):
    assert device_keys.register_factory_key("8421", FIRST) == "paired"
    assert device_keys.register_factory_key("8421", FIRST, replace=True) == "paired"
    assert _auth(_hello("8421", SHARED))[0]


def test_a_first_key_is_replaced_only_when_asked(board):
    assert device_keys.register_factory_key("sandy7", FIRST) is None        # stopped halfway
    assert device_keys.register_factory_key("sandy7", "cd" * 32) == "exists"
    assert device_keys.register_factory_key("sandy7", "cd" * 32, replace=True) is None
    assert device_keys.factory_key("sandy7") == b"cd" * 32


def test_the_route_is_the_owners_alone(board, monkeypatch):
    from flask import Flask

    from app import config
    from app.api.firmware_api import register_firmware_api
    app = Flask(__name__)
    register_firmware_api(app)
    c = app.test_client()
    monkeypatch.setattr(config, "SANDY_FIRMWARE_TOKEN", "t0k")

    def post(body, token="t0k"):
        r = c.post("/api/firmware/board-key", json=body,
                   headers={"Authorization": f"Bearer {token}"})
        return r.status_code, r.get_json()
    assert post({"pair": "SANDY-9", "key": FIRST}, token="no")[0] == 401
    assert device_keys.factory_key("sandy9") is None
    assert post({"pair": "SANDY-9", "key": FIRST}) == (200, {"ok": True, "node_id": "sandy9"})
    assert post({"pair": "SANDY-9", "key": "cd" * 32}) == (409, {"error": "exists"})
    assert post({"pair": "SANDY-9", "key": "short"}) == (400, {"error": "bad_key"})
    assert post({"pair": "x", "key": FIRST}) == (400, {"error": "bad_code"})
    assert post([1]) == (400, {"error": "bad_code"})
