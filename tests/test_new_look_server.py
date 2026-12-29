"""What the server sends a robot in its new look (`features/new_look.py`): his next reminder for
her wall and her scenes of real work, as they happen. A robot in the old look, by its own word or
because it knows of no other, is sent exactly what it always was."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401 (fixture)
from robot_fakes import beats as heartbeat
from test_idle_life import MINE, NOON, OLD, beat, beats, run, sent  # noqa: F401 (fixture)

from app.blocks import schedules
from app.features import new_look, research
from app.utils.user_profiles import active_user_profile_context

ALL = ("idle_life", "idle_scenes", "idle_fill")


@pytest.fixture(autouse=True)
def at_once(monkeypatch):
    monkeypatch.setattr("app.utils.thread_pool.submit_latest", lambda key, fn, _label: fn())
    monkeypatch.setattr("app.features.notify_prefs.quiet", lambda prefs, now: False)


def looks(on: bool, node: str = MINE) -> None:
    beat(node, ALL)
    heartbeat(node, {"online": True, "uptime": 101, "new_look_on": on})


def mine(fn, *a, **kw):
    with active_user_profile_context(A):
        return fn(*a, **kw)


def soon(minutes: int = 60) -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=minutes)


def test_the_old_look_is_sent_what_it_always_was(sent, brain_db):  # noqa: F811
    looks(False)
    sent.clear()
    row = mine(schedules.add, "reminder", "اتصل بأمي", soon())
    mine(schedules.update, row, status="cancelled")
    mine(new_look.show, "searching")
    assert sent == []
    run(brain_db, 20)
    got = beats(sent)
    assert got and all(set(b) <= {"move", "line", "ms", "fill", "gap", "for"} for b in got)


def test_each_beat_says_what_hangs_on_her_wall(sent, brain_db):  # noqa: F811
    looks(True)
    run(brain_db, 3)
    assert beats(sent) and {b["wall"] for b in beats(sent)} == {""}   # no reminder, nothing there
    sent.clear()
    mine(schedules.add, "reminder", "اتصل بأمي", NOON + timedelta(hours=8, minutes=30))
    sent.clear()
    run(brain_db, 3, start=NOON + timedelta(minutes=5))
    assert {b["wall"] for b in beats(sent)} == {"6:30\nاتصل بأمي"}     # in Cairo, two hours ahead


def test_a_reminder_goes_up_with_its_scene_and_comes_down_with_its_check(sent):  # noqa: F811
    looks(True)
    sent.clear()
    row = mine(schedules.add, "reminder", "دوا الضغط", soon())
    up = beats(sent)[-1]
    assert up["move"] == "reminder_added" and up["talk"] is True
    assert up["wall"].endswith("\nدوا الضغط")
    mine(schedules.update, row, text="دوا السكري")
    moved = beats(sent)[-1]
    assert moved["move"] == "" and moved["wall"].endswith("\nدوا السكري")
    mine(schedules.update, row, status="cancelled")        # what «done» on the phone writes
    done = beats(sent)[-1]
    assert done["move"] == "reminder_done" and done["wall"] == ""


def test_a_reminder_taken_off_unmet_has_no_check(sent):  # noqa: F811
    looks(True)
    row = mine(schedules.add, "reminder", "دوا الضغط", soon())
    mine(schedules.delete, row)
    assert beats(sent)[-1]["move"] == "" and beats(sent)[-1]["wall"] == ""


def test_the_check_waits_for_the_write(sent, monkeypatch):  # noqa: F811
    looks(True)
    row = mine(schedules.add, "reminder", "دوا الضغط", soon())
    sent.clear()

    def refused(*_a, **_k):
        raise RuntimeError("not kept")
    monkeypatch.setattr("app.blocks._base.write", refused)
    with pytest.raises(RuntimeError):
        mine(schedules.update, row, status="cancelled")
    assert sent == []


def test_only_reminders_are_her_walls(sent):  # noqa: F811
    looks(True)
    sent.clear()
    mine(schedules.add, "message_to_future_self", "sealed", soon())
    assert sent == []


@pytest.mark.parametrize("results, end", [([{"title": "t", "url": "", "text": "x"}], "found"), ([], "nothing"),
                                          (None, "nothing")])
def test_a_search_is_seen_while_it_runs_and_so_is_its_end(sent, monkeypatch, results, end):  # noqa: F811
    looks(True)
    sent.clear()

    def search(_query):
        assert [b["move"] for b in beats(sent)] == ["searching"]
        if results is None:
            raise ConnectionError("down")
        return results
    monkeypatch.setattr(research, "EXA_API_KEY", "test")
    monkeypatch.setattr(research, "web_results", search)
    monkeypatch.setattr("app.brain.background.call", lambda *a, **k: (_ for _ in ()).throw(OSError("no model")))
    mine(research.web_answer, "x", "x")
    assert [b["move"] for b in beats(sent)] == ["searching", end]
    assert all("wall" not in b for b in beats(sent))       # his reminders have not changed


def test_in_his_quiet_time_the_wall_follows_without_a_scene(sent, monkeypatch):  # noqa: F811
    looks(True)
    sent.clear()
    monkeypatch.setattr("app.features.notify_prefs.quiet", lambda prefs, now: True)
    mine(schedules.add, "reminder", "دوا الضغط", soon())
    mine(new_look.show, "searching")
    assert [b["move"] for b in beats(sent)] == [""] and beats(sent)[0]["wall"]


def test_the_scenes_are_the_boards_own(sent):  # noqa: F811
    from new_look_host import POSES
    assert set(new_look.SCENES) == set(json.loads(POSES.read_text(encoding="utf-8"))["scenes"])
