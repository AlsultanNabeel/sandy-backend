"""A focus session shows on his robot: its ring and its tones.

The board has drawn the ring (`sandy_mqtt.c::_handle_focus`) and played the focus tones since
June, but the server never sent either, so a session started from the phone or by voice never
reached the robot. The face gets the session's state on `sandy/node/<id>/focus`, the chime its
tone on the robot's `buzzer`, and only on the owner's own online robots.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.features import focus_store
from app.integrations import device_publisher, mqtt_ingest
from app.utils.user_profiles import active_user_profile_context

MINE, THEIRS = "8421", "9001"
FACE = [{"id": "screen", "kind": "pwm"}, {"id": "buzzer", "kind": "buzzer"}]


def beat(node: str, uptime: int = 100, online: bool = True) -> None:
    body = {"online": online, "uptime": uptime, "outputs": FACE} if online else {"online": False}
    mqtt_ingest._handle_message(f"sandy/node/{node}/status", json.dumps(body).encode())


@pytest.fixture
def sent(brain_db, monkeypatch):  # noqa: F811
    """What went to the broker, through the real ownership checks."""
    out = []
    monkeypatch.setattr(device_publisher.DevicePublisher, "_publish",
                        lambda self, topic, payload: out.append((topic, payload)) or True)
    for node, uid in ((MINE, "userA"), (THEIRS, "userB")):
        brain_db["sandy_nodes"].insert_one({"node_id": node, "user_id": uid, "label": "ساندي",
                                            "outputs": [], "telemetry": {}})
        beat(node)
    out.clear()
    return out


def focus_sent(sent, node=MINE):
    return [json.loads(p) for t, p in sent if t == f"sandy/node/{node}/focus"]


def tones(sent, node=MINE):
    return [p for t, p in sent if t == f"sandy/node/{node}/buzzer"]


def _phase_over(db, ago=timedelta(seconds=5)):
    db["sandy_focus"].update_many({}, {"$set": {
        "phase_ends_at": datetime.now(timezone.utc) - ago}})


def test_a_start_shows_the_ring_and_plays_the_start_tone(sent):
    with active_user_profile_context(A):
        assert focus_store.start_focus(focus_min=25, break_min=5, cycles=2)["ok"]
    state, = focus_sent(sent)
    assert state["phase"] == "focus" and state["total_sec"] == 25 * 60
    assert 25 * 60 - 5 <= state["remaining_sec"] <= 25 * 60
    assert tones(sent) == ["focus_start"]


def test_the_break_and_the_next_round_are_shown_with_their_tones(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25, break_min=5, cycles=2)
        sent.clear()
        _phase_over(brain_db)
        focus_store.focus_status()
        state, = focus_sent(sent)
        assert state["phase"] == "break" and state["total_sec"] == 5 * 60
        assert tones(sent) == ["focus_break"]
        sent.clear()
        _phase_over(brain_db)
        focus_store.focus_status()
        state, = focus_sent(sent)
        assert state["phase"] == "focus" and state["total_sec"] == 25 * 60
        assert tones(sent) == ["focus_start"]


def test_the_end_takes_the_ring_away_with_the_end_tone(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
        sent.clear()
        _phase_over(brain_db)
        focus_store.focus_status()
    assert focus_sent(sent) == [{"phase": "off"}]
    assert tones(sent) == ["focus_end"]


@pytest.mark.parametrize("completed", [True, False])
def test_a_stop_by_hand_takes_the_ring_away(sent, completed):
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
        sent.clear()
        assert focus_store.stop_focus(completed=completed)["ok"]
    assert focus_sent(sent) == [{"phase": "off"}]
    assert tones(sent) == ["focus_end"]


def test_a_session_read_hours_late_jumps_to_off_without_a_cascade_of_tones(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25, break_min=5, cycles=4)
        sent.clear()
        _phase_over(brain_db, timedelta(hours=9))
        focus_store.focus_status()
    assert focus_sent(sent) == [{"phase": "off"}]
    assert tones(sent) == []


def test_only_his_own_robots_see_his_session(sent):
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
        focus_store.stop_focus()
    assert focus_sent(sent, THEIRS) == [] and tones(sent, THEIRS) == []
    assert all(t.startswith(f"sandy/node/{MINE}/") for t, _ in sent)


def test_a_robot_that_is_off_is_not_sent(sent):
    beat(MINE, online=False)
    with active_user_profile_context(A):
        assert focus_store.start_focus(focus_min=25)["ok"]
    assert not any(t.startswith(f"sandy/node/{MINE}/") for t, _ in sent)


def test_a_broker_that_fails_never_fails_the_session(sent, monkeypatch):
    def boom(self, topic, payload):
        raise OSError("broker down")
    monkeypatch.setattr(device_publisher.DevicePublisher, "_publish", boom)
    with active_user_profile_context(A):
        assert focus_store.start_focus(focus_min=25)["ok"]
        assert focus_store.stop_focus()["ok"]


def test_the_focus_channel_is_a_service_channel_only_for_that_name():
    p = device_publisher.DevicePublisher()
    assert "focus" in p._SERVICE_CHANNELS
    assert not p.publish_service(f"sandy/node/{MINE}/focus/extra", "{}")


# A robot that comes online while a session runs (switched on, back on Wi-Fi, rebooted)
# gets the session as it stands, with no tone.

def test_a_robot_coming_online_mid_session_gets_the_ring(sent):
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
    beat(MINE, online=False)
    sent.clear()
    beat(MINE, uptime=5)
    state, = focus_sent(sent)
    assert state["phase"] == "focus" and state["total_sec"] == 25 * 60
    assert tones(sent) == []


def test_a_robot_that_rebooted_without_saying_it_went_gets_the_ring(sent):
    beat(MINE, uptime=4000)
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
    sent.clear()
    beat(MINE, uptime=6)          # its uptime went back: it started again
    assert [s["phase"] for s in focus_sent(sent)] == ["focus"]


def test_a_heartbeat_of_a_robot_already_on_sends_nothing(sent):
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
    sent.clear()
    beat(MINE, uptime=160)
    assert sent == []


def test_a_robot_coming_online_with_no_session_is_told_none(sent):
    beat(MINE, online=False)
    sent.clear()
    beat(MINE, uptime=5)
    assert focus_sent(sent) == [{"phase": "off"}]


def test_a_robot_coming_online_gets_only_its_owners_session(sent):
    with active_user_profile_context(B):
        focus_store.start_focus(focus_min=50)
    beat(MINE, online=False)
    sent.clear()
    beat(MINE, uptime=5)
    assert focus_sent(sent) == [{"phase": "off"}]
    assert focus_sent(sent, THEIRS) == []


def test_the_brokers_stored_heartbeat_is_not_a_robot_coming_online(sent):
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
    beat(MINE, online=False)
    sent.clear()
    body = json.dumps({"online": True, "uptime": 5, "outputs": FACE}).encode()
    mqtt_ingest._handle_message(f"sandy/node/{MINE}/status", body, retained=True)
    assert sent == []


# The phases moved only when something read the session, so with the phone locked the ring sat
# at 0:00 and the break was never rung. The minute runner moves every tenant's session whose
# phase is over, each in its own scope.

def test_the_minute_runner_moves_a_phase_no_one_read(sent, brain_db):  # noqa: F811
    from app.services import schedule_runner
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25, break_min=5, cycles=2)
    with active_user_profile_context(B):
        focus_store.start_focus(focus_min=50)
    sent.clear()
    brain_db["sandy_focus"].update_many({"user_id": "userA"}, {"$set": {
        "phase_ends_at": datetime.now(timezone.utc) - timedelta(seconds=30)}})
    schedule_runner.run_all_due(brain_db)
    assert [s["phase"] for s in focus_sent(sent)] == ["break"]
    assert tones(sent) == ["focus_break"]
    assert focus_sent(sent, THEIRS) == [] and tones(sent, THEIRS) == []
    assert brain_db["sandy_focus"].find_one({"user_id": "userB"})["phase"] == "focus"


def test_the_runner_reads_only_sessions_whose_phase_is_over(brain_db):  # noqa: F811
    now = datetime.now(timezone.utc)
    brain_db["sandy_focus"].insert_many([
        {"_id": "a", "user_id": "userA", "state": "active", "phase_ends_at": now - timedelta(seconds=1)},
        {"_id": "b", "user_id": "userB", "state": "active", "phase_ends_at": now + timedelta(minutes=9)},
        {"_id": "c", "user_id": "userC", "state": "done", "phase_ends_at": now - timedelta(hours=1)},
    ])
    assert focus_store.users_with_phase_over(brain_db, now) == ["userA"]


def test_the_face_is_told_how_many_rounds_are_finished(sent, brain_db):  # noqa: F811
    """Her face draws a dot under the time for each finished focus round (16 Dec 2026)."""
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25, break_min=5, cycles=3)
        assert focus_sent(sent)[-1]["rounds_done"] == 0
        sent.clear()
        _phase_over(brain_db)
        focus_store.focus_status()   # the first round is over: its break
        state, = focus_sent(sent)
        assert state["phase"] == "break" and state["rounds_done"] == 1
        sent.clear()
        _phase_over(brain_db)
        focus_store.focus_status()   # the second round starts: still one done
        state, = focus_sent(sent)
        assert state["phase"] == "focus" and state["rounds_done"] == 1


def test_the_face_is_told_how_many_rounds_were_planned(sent):
    """A dot for each planned round, filled as each is finished (16 Dec 2026)."""
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25, break_min=5, cycles=4)
    state, = focus_sent(sent)
    assert state["rounds"] == 4 and state["rounds_done"] == 0


def test_the_face_shows_what_he_is_focusing_on(sent):
    """What he typed in the app goes to her screen as he wrote it (16 Dec 2026)."""
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25, label="مراجعة الفيزياء")
    body, = [p for t, p in sent if t == f"sandy/node/{MINE}/focus"]
    assert "مراجعة الفيزياء" in body               # UTF-8, not \\u escapes, for the board
    assert json.loads(body)["label"] == "مراجعة الفيزياء"


def test_a_long_or_broken_label_is_cut_to_one_short_line(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25, label="سطر\nثاني\t" + "ك" * 100)
    state, = focus_sent(sent)
    assert "\n" not in state["label"] and "\t" not in state["label"]
    assert state["label"].startswith("سطر ثاني ")
    assert len(state["label"]) == focus_store.FACE_LABEL_MAX


def test_no_label_sends_an_empty_one(sent):
    with active_user_profile_context(A):
        focus_store.start_focus(focus_min=25)
    state, = focus_sent(sent)
    assert state["label"] == ""
