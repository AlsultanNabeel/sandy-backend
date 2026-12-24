"""The Wi-Fi command is signed like the erase, with its password sealed under the board's key.

A command that is not signed could move a robot onto a stranger's network, and one in the
clear shows its owner's password. The board checks the signature, the time and
that it has not seen the command before, and only then opens the password.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from unittest.mock import patch

import mongomock

import app.db as appdb
from app.integrations.robot_link import Sent
from app.features import device_keys, wifi_switch


def _open(command: str, signer: str, key: bytes):
    """What the board does (sandy_commands.c::_handle_wifi): check, then open."""
    tag, ms, ssid_hex, sealed_hex, mac = command.split(":")
    assert tag == "wifi"
    want = hmac.new(key, f"wifi|{signer}|{ms}|{ssid_hex}|{sealed_hex}".encode(),
                    hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, mac):
        return None
    stream = b"".join(hmac.new(key, f"wifi-pass|{signer}|{ms}|{i}".encode(),
                               hashlib.sha256).digest() for i in range(2))
    plain = bytes(a ^ b for a, b in zip(bytes.fromhex(sealed_hex), stream))
    assert abs(time.time() * 1000 - int(ms)) < 60_000
    return bytes.fromhex(ssid_hex).decode(), plain.split(b"\0")[0].decode()


def _sent_payloads(node, answers=None):
    with patch("app.features.node_store.get_node", return_value=node), \
         patch("app.integrations.robot_link.get_robot_link") as c:
        c.return_value.send_service.side_effect = answers or [Sent(True)]
        res = wifi_switch.switch_network(node["node_id"], "بيت: 5G", "hunter2:22")
    assert res["ok"] is True
    return [call[0] for call in c.return_value.send_service.call_args_list]


def test_signed_and_sealed_with_the_boards_own_key(monkeypatch):
    monkeypatch.setattr("app.api.voice_ws._config._HMAC_KEY", b"shared-secret")
    appdb.configure(mongomock.MongoClient()["t"])
    try:
        device_keys.open_enrolment("n1")
        own = bytes.fromhex(device_keys.issue_key("n1"))
        device_keys.confirm_key("n1")
        sent = _sent_payloads({"node_id": "n1"})
        assert len(sent) == 1
        address, payload = sent[0]
        assert address == "n1/wifi"
        assert "hunter2" not in payload and "5G" not in payload
        assert _open(payload, "n1", own) == ("بيت: 5G", "hunter2:22")
        assert _open(payload, "n1", b"shared-secret") is None
    finally:
        appdb.reset()


def test_a_key_only_issued_sends_it_under_both_keys_and_a_new_board_the_shared_one(monkeypatch):
    monkeypatch.setattr("app.api.voice_ws._config._HMAC_KEY", b"shared-secret")
    appdb.configure(mongomock.MongoClient()["t"])
    try:
        sent = _sent_payloads({"node_id": "n2"})
        assert [_open(p, "n2", b"shared-secret") for _, p in sent] == [("بيت: 5G", "hunter2:22")]

        device_keys.open_enrolment("n3")
        own = bytes.fromhex(device_keys.issue_key("n3"))
        # It still checks with the shared key: the first is refused, the second is taken.
        sent = _sent_payloads({"node_id": "n3"},
                              [Sent(False, "refused"), Sent(True)])
        opened = [(_open(p, "n3", own), _open(p, "n3", b"shared-secret")) for _, p in sent]
        assert len(sent) == 2 and any(o[0] for o in opened) and any(o[1] for o in opened)
    finally:
        appdb.reset()


def test_it_is_signed_whatever_version_the_row_says(monkeypatch):
    """A password is never sent in the clear because a row's version is old or missing."""
    monkeypatch.setattr("app.api.voice_ws._config._HMAC_KEY", b"shared-secret")
    appdb.configure(mongomock.MongoClient()["t"])
    try:
        for version in ("0.11.6", ""):
            (_, sent), = _sent_payloads({"node_id": "n5", "firmware_version": version})
            assert _open(sent, "n5", b"shared-secret") == ("بيت: 5G", "hunter2:22")
    finally:
        appdb.reset()
