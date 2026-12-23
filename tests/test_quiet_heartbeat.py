"""A heartbeat that changes nothing costs a few trips, not ten (B7a-11), and one that does change
something still shows on the devices."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from round_trips import slow_db

from app.features import device_store, node_store
from app.utils.user_profiles import active_user_profile_context

PARTS = [{"id": "volume", "kind": "audio"}, {"id": "mic_l", "kind": "audio"},
         {"id": "mic_r", "kind": "audio"}]
BEAT = {"volume": 40, "mic_l_muted": False, "mic_r_muted": False}


@pytest.fixture
def board(brain_db):  # noqa: F811
    device_store.init_device_store(brain_db)
    node_store.init_node_store(brain_db)
    brain_db.sandy_nodes.insert_one({"node_id": "brainquiet1", "user_id": "userA", "label": "Sandy"})
    getattr(node_store, "_provisioned", {}).clear()
    node_store.ingest_status("brainquiet1", True, ["audio"], PARTS, "1.0.0", BEAT, came_up=True)
    node_store.ingest_status("brainquiet1", True, telemetry=BEAT)
    return brain_db


def _states():
    with active_user_profile_context(A):
        return {d["transport"]["output"]: d.get("state") for d in device_store.list_devices()}


def test_a_beat_that_changes_nothing_is_a_few_trips(board, monkeypatch):
    assert _states()["volume"] == "40"
    with slow_db(monkeypatch) as trips:
        monkeypatch.setattr("round_trips.time.sleep", lambda s: None)
        trips.on = True
        node_store.ingest_status("brainquiet1", True, telemetry=BEAT)
        trips.on = False
    assert len(trips.calls) <= 4, trips.calls


def test_a_change_on_the_board_still_shows(board):
    node_store.ingest_status("brainquiet1", True, telemetry={**BEAT, "volume": 65, "mic_l_muted": True})
    assert _states() == {"volume": "65", "mic_l": "off", "mic_r": "on"}


def test_a_deleted_part_comes_back_when_the_board_comes_up_or_later(board, monkeypatch):
    with active_user_profile_context(A):
        name = next(d["name"] for d in device_store.list_devices() if d["transport"]["output"] == "volume")
        device_store.delete_device(name)
    node_store.ingest_status("brainquiet1", True, telemetry=BEAT)
    assert "volume" not in _states()
    monkeypatch.setattr(node_store, "PROVISION_EVERY_S", 0)
    node_store.ingest_status("brainquiet1", True, telemetry=BEAT)
    assert "volume" in _states()
