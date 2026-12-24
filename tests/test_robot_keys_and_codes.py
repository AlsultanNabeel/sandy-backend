"""A robot's own key through a wipe and a release (B7a-03), its erase when it was off at the
release (B7a-04), and its code however he types it (B7a-08)."""
from __future__ import annotations

import pytest
from pymongo.errors import PyMongoError
from test_pairing_and_release import _as, _beat, released, two_owners  # noqa: F401
from test_review_device_keys import SHARED, _auth, _hello
from test_review_device_keys import db as keys_db  # noqa: F401

from app.features import device_keys, node_store


def test_a_wiped_robot_with_a_confirmed_key_is_told_to_be_re_secured(keys_db):  # noqa: F811
    own = bytes.fromhex(_auth(_hello("8421", SHARED))[1]["device_key"])
    assert _auth(_hello("8421", own, kv=2))[0]
    # Its memory is wiped: it signs with the shared key again.
    ok, reply = _auth(_hello("8421", SHARED))
    assert not ok and reply["msg"] == "rekey_needed"
    assert device_keys.reopen_enrolment("owner-1", "8421")      # «re-secure her»
    ok, reply = _auth(_hello("8421", SHARED))
    assert ok and reply["device_key"] != own.hex()


def test_someone_without_the_shared_key_learns_nothing(keys_db):  # noqa: F811
    own = bytes.fromhex(_auth(_hello("8421", SHARED))[1]["device_key"])
    _auth(_hello("8421", own, kv=2))
    assert _auth(_hello("8421", b"y" * 32))[1]["msg"] == "auth_fail"


def test_a_key_left_from_before_goes_when_it_is_paired(two_owners):  # noqa: F811
    device_keys.open_enrolment("sandy8421")
    old = device_keys.issue_key("sandy8421")
    device_keys.confirm_key("sandy8421")
    with _as("u1"):
        assert node_store.pair_node("SANDY-8421")["ok"]
    fresh = device_keys.issue_key("sandy8421")
    assert fresh and fresh != old


def test_a_key_that_cannot_be_revoked_stops_the_release(two_owners, monkeypatch):  # noqa: F811
    with _as("u1"):
        node_store.pair_node("SANDY-8421")
        with monkeypatch.context() as m:
            m.setattr(device_keys, "revoke_key", lambda n: (_ for _ in ()).throw(PyMongoError("down")))
            assert node_store.unpair_node("sandy8421")["error"] == "release_failed"
        assert node_store.list_nodes(), "the row went and nothing is left to try again with"
        assert node_store.unpair_node("sandy8421")["ok"]


def test_another_of_the_sellers_networks_is_no_proof_of_a_wipe(released):  # noqa: F811
    _beat({"online": True, "boots": 9, "ssid": "Seller's phone"})
    assert len(released["sent"]) == 2, "it keeps the seller's Wi-Fi for good"


@pytest.mark.parametrize("typed", ["sandy8421", "SANDY 8421", "Sandy_8421", "SANDY-٨٤٢١", "sandy۸۴۲۱"])
def test_his_own_robots_code_is_his_however_he_types_it(two_owners, typed):  # noqa: F811
    with _as("u1"):
        node_store.pair_node("SANDY-8421")
        assert node_store.pair_precheck(typed) == {"state": "ours", "node_id": "sandy8421"}
        assert node_store.pair_node(typed)["already"]
    with _as("buyer"):
        assert node_store.pair_precheck(typed)["state"] == "claimed"
        assert node_store.pair_node(typed)["error"] == "already_claimed"
