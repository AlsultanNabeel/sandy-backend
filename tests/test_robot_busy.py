"""Her face says what she is busy with: the radio, background work and the browser (16 Dec 2026).

The robot's screen showed a focus session, a reminder and the call's cards, but nothing of a
radio playing on her, a job running in the background or the browser working on a site. The
server now sends his robots a short list of lines on `<id>/busy` (`robot_busy`), in
his language, each time one of those starts or ends, and the list as it stands to a robot that
has just come up. An empty list takes the line away. Only his own online robots that say they
draw it (`screen_busy`) are sent to.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)
from robot_fakes import says

from app.integrations.robot_link import Sent
from app.features import browser_store, jobs, radio_store, robot_busy
from app.integrations import robot_link
from app.utils.user_profiles import active_user_profile_context

MINE, OLD, THEIRS = "8421", "8422", "9001"
FACE = [{"id": "screen", "kind": "pwm"}]
STATION = {"uuid": "s1", "name": "Monte Carlo", "name_ar": "مونت كارلو", "name_en": "Monte Carlo",
           "url": "https://example.org/live"}


def beat(node: str, caps=("screen_busy",), uptime: int = 100, online: bool = True) -> None:
    body = ({"online": True, "uptime": uptime, "outputs": FACE, "capabilities": list(caps)}
            if online else {"online": False})
    says(node, body)


@pytest.fixture
def sent(brain_db, monkeypatch):  # noqa: F811
    """What went to the robots, through the real ownership checks."""
    # Sent in the background (`show_soon`): here, at once.
    monkeypatch.setattr("app.utils.thread_pool.submit_background",
                        lambda fn, *a, _label=None, **k: fn(*a, **k))
    out = []
    monkeypatch.setattr(robot_link.RobotLinks, "_command",
                        lambda self, address, payload: out.append((address, payload)) or Sent(True))
    jobs.init_jobs(brain_db)
    for node, uid, caps in ((MINE, "userA", ("screen_busy",)), (OLD, "userA", ()),
                            (THEIRS, "userB", ("screen_busy",))):
        brain_db["sandy_nodes"].insert_one({"node_id": node, "user_id": uid, "label": "ساندي",
                                            "outputs": [], "telemetry": {}})
        beat(node, caps)
    out.clear()
    return out


def busy(sent, node=MINE):
    return [json.loads(p)["lines"] for t, p in sent if t == f"{node}/busy"]


def test_a_station_on_her_shows_and_its_stop_clears(sent):
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
        assert busy(sent)[-1] == ["راديو: مونت كارلو"]
        radio_store.stop()
    assert busy(sent)[-1] == []


def test_a_station_on_the_phone_is_not_hers_to_show(sent):
    with active_user_profile_context(A):
        radio_store.start(STATION, "phone")
    assert all(lines == [] for lines in busy(sent))


def test_lines_are_in_his_language(sent, brain_db):  # noqa: F811
    brain_db["sandy_users"].update_one({"_id": "userA"}, {"$set": {"language": "en"}}, upsert=True)
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    assert busy(sent)[-1] == ["Radio: Monte Carlo"]


def test_a_background_job_shows_while_it_runs(sent, brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"jobs": ["userA"]}')
    monkeypatch.setattr(jobs, "_on_pool", lambda job_id, user_id: None)
    with active_user_profile_context(A):
        job_id = jobs.start("compare flight prices", "أسعار الطيران", user_id="userA",
                            thread_id="t1", source="chat", language="ar")
        assert busy(sent)[-1] == ["بشتغل على: أسعار الطيران"]
        jobs.finish(job_id, jobs.DONE, result="40")
    assert busy(sent)[-1] == []
    jobs._SLOTS.release()


def test_his_emergency_stop_clears_his_jobs(sent, brain_db):  # noqa: F811
    now = datetime.now(timezone.utc)
    brain_db[jobs.COLLECTION].insert_one({"_id": "j1", "user_id": "userA", "title": "بحث",
                                          "status": jobs.RUNNING, "created_at": now, "beat_at": now})
    jobs.stop_for("userA")
    assert busy(sent)[-1] == []


def test_the_browser_shows_while_it_works_and_clears_when_it_ends(sent, brain_db):  # noqa: F811
    now = datetime.now(timezone.utc)
    brain_db[browser_store.COLLECTION].insert_one({"_id": "f1", "user_id": "userA", "site": "booking.com",
                                                 "status": browser_store.RUNNING, "created_at": now})
    with active_user_profile_context(A):
        browser_store._save("f1", status=browser_store.APPROVED)
        assert busy(sent)[-1] == ["بتصفّح booking.com"]
        browser_store._save("f1", status=browser_store.DONE)
    assert busy(sent)[-1] == []


def test_a_beat_of_the_browser_sends_nothing(sent, brain_db):  # noqa: F811
    brain_db[browser_store.COLLECTION].insert_one({"_id": "f1", "user_id": "userA", "site": "booking.com",
                                                 "status": browser_store.RUNNING})
    with active_user_profile_context(A):
        browser_store._save("f1", beat_at=datetime.now(timezone.utc))
    assert busy(sent) == []


def test_at_most_three_lines_each_one_short(sent, brain_db):  # noqa: F811
    now = datetime.now(timezone.utc)
    for i in range(4):
        brain_db[jobs.COLLECTION].insert_one({"_id": f"j{i}", "user_id": "userA", "title": "ب" * 80,
                                              "status": jobs.RUNNING, "created_at": now})
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    lines = busy(sent)[-1]
    assert len(lines) == robot_busy.LINES_MAX == 3
    assert lines[0] == "راديو: مونت كارلو"
    assert all(len(line) <= robot_busy.LINE_MAX for line in lines)


def test_only_his_own_robots_that_draw_it_are_sent(sent):
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    assert busy(sent, OLD) == [] and busy(sent, THEIRS) == []


def test_a_robot_that_is_off_is_not_sent(sent):
    beat(MINE, online=False)
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    assert busy(sent) == []


def test_a_robot_that_comes_up_gets_what_runs_now(sent):
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    sent.clear()
    beat(MINE, uptime=5)   # a restart: its uptime went back
    assert busy(sent) == [["راديو: مونت كارلو"]]


def test_a_link_that_fails_never_fails_the_radio(sent, monkeypatch):
    def boom(self, address, payload):
        raise OSError("link down")
    monkeypatch.setattr(robot_link.RobotLinks, "_command", boom)
    with active_user_profile_context(A):
        assert radio_store.start(STATION, "robot", node_id=MINE)
        assert radio_store.stop()


def test_the_busy_channel_is_a_service_channel_only_for_that_name():
    p = robot_link.RobotLinks()
    assert "busy" in robot_link.SERVICE_CHANNELS
    assert not p.send_service(f"{MINE}/busy/extra", "{}")


def test_a_line_of_forty_letters_shows_whole():
    """The pill wraps now (firmware 0.13.18): a job's title of forty letters is not cut."""
    title = "بشتغل على: حجز فندق في اسطنبول لتلات ليالي"
    assert len(title) <= 48
    assert robot_busy._short(title) == title
