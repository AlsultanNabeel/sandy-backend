"""The sandy_schedules runner, future-self delivery in the brain's turn, the mood
entry, and the speaker gate on the brain's destructive tools."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, text_reply  # noqa: F401

from app.blocks import entries, schedules
from app.brain import loop, tools
from app.brain import when as W
from app.brain.ctx import TurnCtx
from app.features import push_tokens_store
from app.services import apns
from app.services import schedule_runner as R
from app.utils import time as T
from app.utils.user_profiles import active_user_profile_context
from app.integrations.robot_link import Sent

NOW = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture(autouse=True)
def _real_time():
    """Real time: the brain's turn reads the clock itself. Read again for each test: on GitHub the
    whole run takes a quarter of an hour, and a reminder of «a minute ago» counted from its start
    was by then too late to be pushed."""
    global NOW
    NOW = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture
def push(monkeypatch):
    """APNs on, one device per user; records every send."""
    sent, gone = [], []
    state = {"ok": True, "status": "ok"}
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [f"tok-{uid}"])
    monkeypatch.setattr(push_tokens_store, "unregister_token", lambda t, *a: gone.append(t))

    def send(token, title, body, data=None, silent=False, category=None):
        sent.append((token, body, data))
        return state["ok"], state["status"]

    monkeypatch.setattr(apns, "send", send)
    return {"sent": sent, "gone": gone, "state": state}


def _add(kind="reminder", text="دوا", minutes_ago=1, profile=A, **kw):
    with active_user_profile_context(profile):
        return schedules.add(kind, text, NOW - timedelta(minutes=minutes_ago), **kw)


def _get(sid, profile=A):
    with active_user_profile_context(profile):
        return schedules.get(sid)


def _tomorrow(t):
    """The same wall-clock time the next day, where the user is: 23 or 25 hours across a
    clock change."""
    local = t.astimezone(T.current_zone())
    return datetime.combine(local.date() + timedelta(days=1), local.time().replace(tzinfo=None),
                            tzinfo=T.current_zone()).astimezone(timezone.utc)


def _tick(profile=A, now=None):
    with active_user_profile_context(profile):
        return R.run_due(profile["chat_id"], now or NOW)


# ── reminders ────────────────────────────────────────────────────────────────

def test_a_reminder_fires_once(brain_db, push):  # noqa: F811
    sid = _add()
    assert _tick() == {"fired": 1, "failed": 0}
    assert _tick() == {"fired": 0, "failed": 0}
    row = _get(sid)
    assert row["status"] == "sent" and row["fired_at"]
    assert push["sent"] == [("tok-userA", "دوا", {"kind": "reminder", "schedule_id": sid,
                                                   "reminder_id": sid, "reminder_recurrence": "",
                                                   "alarm": "0", "alarm_focus": "0"})]


def test_a_reminder_push_carries_the_phones_buttons(brain_db, monkeypatch):  # noqa: F811
    """The phone's own reminder category, so «later» and «done» are on it as on a local one."""
    calls = []
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: ["tok"])
    monkeypatch.setattr(apns, "send", lambda *a, **k: calls.append(k) or (True, "ok"))
    _add(payload={"important": True})
    _tick()
    assert calls[0]["category"] == R.REMINDER_CATEGORY == "SANDY_REMINDER"
    assert calls[0]["data"]["alarm"] == "1"


def test_only_a_phone_that_did_not_arm_it_gets_the_push(brain_db, push, monkeypatch):  # noqa: F811
    """The phone rings what it scheduled; the push is the fallback for one that did not."""
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: ["armed", "other"])
    sid = _add()
    with active_user_profile_context(A):
        assert schedules.arm("armed", [sid]) == 1
    assert _tick() == {"fired": 1, "failed": 0}
    assert [t for t, *_ in push["sent"]] == ["other"]


def test_every_phone_armed_it_so_nothing_is_pushed(brain_db, push):  # noqa: F811
    sid = _add()
    with active_user_profile_context(A):
        schedules.arm("tok-userA", [sid])
    assert _tick() == {"fired": 1, "failed": 0}
    assert push["sent"] == [] and _get(sid)["status"] == "sent"


def test_arming_is_the_phones_whole_set_and_a_change_unarms(brain_db):  # noqa: F811
    a, b = _add(minutes_ago=-60), _add(minutes_ago=-90)
    with active_user_profile_context(A):
        schedules.arm("p1", [a, b])
        schedules.arm("p2", [a])
        schedules.arm("p1", [b])                    # p1 no longer holds a
        assert schedules.get(a)["armed"] == ["p2"] and schedules.get(b)["armed"] == ["p1"]
        schedules.update(b, fire_at=NOW + timedelta(hours=3))
        assert schedules.get(b)["armed"] == []      # moved: no phone holds the new time yet
        schedules.update(a, text="دوا الضغط")
        assert schedules.get(a)["armed"] == ["p2"]  # same time: still rings there


def test_a_repeat_armed_for_its_next_ring_only_is_pushed_after_it(brain_db, push):  # noqa: F811
    """A repeat whose first time is past the phone's own repeat (F29) is scheduled there as
    one ring: the server leaves that ring to the phone and pushes the ones after it."""
    sid = _add(recurrence="FREQ=DAILY", minutes_ago=1)
    with active_user_profile_context(A):
        assert schedules.arm("tok-userA", [sid], once=[sid]) == 1
        assert schedules.get(sid)["armed_once"] == ["tok-userA"]
    assert _tick() == {"fired": 1, "failed": 0}
    assert push["sent"] == []                         # the phone rang the first
    row = _get(sid)
    assert row["armed"] == [] and row["armed_once"] == []
    assert _tick(now=_tomorrow(NOW)) == {"fired": 1, "failed": 0}
    assert [t for t, *_ in push["sent"]] == ["tok-userA"]  # the next is the server's


def test_a_phone_holding_the_whole_repeat_keeps_it_armed(brain_db, push):  # noqa: F811
    sid = _add(recurrence="FREQ=DAILY", minutes_ago=1)
    with active_user_profile_context(A):
        schedules.arm("tok-userA", [sid], once=[sid])
        schedules.arm("tok-userA", [sid])             # now it holds the repeat itself
    _tick()
    assert _get(sid)["armed"] == ["tok-userA"]


def _claim(sid, now=None):
    with active_user_profile_context(A):
        coll = R._base.coll(R._base.SCHEDULES)
        return R._claim(coll, coll.find_one({"_id": sid}), now or NOW)


def test_the_claim_is_won_once(brain_db):  # noqa: F811
    sid = _add()
    with active_user_profile_context(A):
        coll = R._base.coll(R._base.SCHEDULES)
        doc = coll.find_one({"_id": sid})
        assert R._claim(coll, doc, NOW) is not None
        assert R._claim(coll, doc, NOW) is None


def test_a_row_being_fired_still_reads_pending(brain_db):  # noqa: F811
    sid = _add()
    assert _claim(sid) is not None
    with active_user_profile_context(A):
        assert [r["id"] for r in schedules.list_schedules("reminder", status="pending")] == [sid]


def test_a_worker_killed_mid_fire_does_not_lose_the_row(brain_db, push):  # noqa: F811
    """Claimed, then the worker died (a restart, a deploy): it rings once the claim lapses."""
    sid = _add()
    assert _claim(sid) is not None
    assert _tick(now=NOW + timedelta(minutes=1)) == {"fired": 0, "failed": 0}
    assert _tick(now=NOW + R.CLAIM_LEASE + timedelta(seconds=1))["fired"] == 1
    row = _get(sid)
    assert row["status"] == "sent" and not row.get("claimed_until") and len(push["sent"]) == 1


def test_a_row_that_never_finishes_firing_fails_after_three_tries(brain_db, push, caplog):  # noqa: F811
    sid = _add(recurrence="FREQ=DAILY")
    now = NOW
    for _ in range(R.MAX_FIRE_TRIES):
        assert _claim(sid, now) is not None
        now = now + R.CLAIM_LEASE + timedelta(seconds=1)
    assert _tick(now=now) == {"fired": 0, "failed": 1}
    row = _get(sid)
    assert row["status"] == "failed" and row["last_error"] and push["sent"] == []
    assert sid in caplog.text


def test_a_future_reminder_waits(brain_db, push):  # noqa: F811
    sid = _add(minutes_ago=-10)
    assert _tick() == {"fired": 0, "failed": 0}
    assert _get(sid)["status"] == "pending" and push["sent"] == []


def test_a_recurring_reminder_advances_to_its_next_time(brain_db, push):  # noqa: F811
    sid = _add(recurrence="FREQ=DAILY")
    assert _tick()["fired"] == 1
    row = _get(sid)
    assert row["status"] == "pending"
    assert row["fire_at"].replace(tzinfo=timezone.utc) == _tomorrow(NOW - timedelta(minutes=1))
    # Not due again until tomorrow.
    assert _tick(now=NOW + timedelta(hours=1))["fired"] == 0
    assert _tick(now=_tomorrow(NOW))["fired"] == 1
    assert len(push["sent"]) == 2


def test_a_recurrence_that_ended_is_sent(brain_db, push):  # noqa: F811
    sid = _add(recurrence="FREQ=DAILY;COUNT=1")
    _tick()
    assert _get(sid)["status"] == "sent"


def test_a_repeat_with_a_count_ends_after_that_many(brain_db, push):  # noqa: F811
    """The count runs from the series' start, not from each ring's own time."""
    sid = _add(recurrence="FREQ=DAILY;COUNT=2")
    assert _tick()["fired"] == 1
    # The second ring is at the same wall-clock time tomorrow: 23 or 25 hours on a clock change.
    second = W.aware_utc(_get(sid)["fire_at"])
    assert _tick(now=second + timedelta(minutes=1))["fired"] == 1
    assert _get(sid)["status"] == "sent"
    assert _tick(now=second + timedelta(days=1, minutes=1))["fired"] == 0
    assert len(push["sent"]) == 2


def test_without_apns_a_reminder_is_settled_and_nothing_is_pushed(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(apns, "send", lambda *a, **k: pytest.fail("pushed"))
    sid = _add()
    assert _tick()["fired"] == 1 and _get(sid)["status"] == "sent"


def test_a_late_reminder_is_pushed_with_the_time_it_was_due(brain_db, push, monkeypatch):  # noqa: F811
    """The server was away for forty minutes: he is told of it, and that it was for earlier."""
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: ["armed", "other"])
    sid = _add(minutes_ago=40)
    with active_user_profile_context(A):
        schedules.arm("armed", [sid])
    assert _tick()["fired"] == 1 and _get(sid)["status"] == "sent"
    [(token, body, _data)] = push["sent"]
    assert token == "other" and body.startswith("دوا (كان موعده ") and W.said(NOW - timedelta(minutes=40)) in body


def test_in_a_focus_session_only_an_alarm_let_through_it_sounds_on_the_robot(brain_db, robot):  # noqa: F811
    from app.features import focus_store
    with active_user_profile_context(A):
        focus_store._coll().insert_one({"_id": "f", "state": "active", "phase": "focus"})
    _add(text="الدوا")
    _tick()
    assert robot["sent"] == [("n1/screen", "text:الدوا")]
    robot["sent"].clear()
    _add(text="المي", payload={"important": True, "break_focus": True})
    _tick()
    assert ("n1/buzzer", "alert") in robot["sent"]


def test_a_push_nobody_took_is_marked_failed(brain_db, push):  # noqa: F811
    push["state"].update(ok=False, status="gone")
    sid = _add()
    assert _tick() == {"fired": 0, "failed": 1}
    row = _get(sid)
    assert row["status"] == "failed" and row["last_error"]
    assert push["gone"] == ["tok-userA"]
    assert _tick() == {"fired": 0, "failed": 0}


def test_a_failed_recurring_push_stays_armed(brain_db, push):  # noqa: F811
    push["state"].update(ok=False, status="http_500")
    sid = _add(recurrence="FREQ=DAILY")
    _tick()
    row = _get(sid)
    assert row["status"] == "pending" and row["last_error"]


def test_a_crash_while_firing_is_marked_failed(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(R, "_fire", lambda *a: 1 / 0)
    sid = _add()
    assert _tick() == {"fired": 0, "failed": 1}
    assert _get(sid)["status"] == "failed"


# ── nudges ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["daily_nudge", "summary_nudge"])
def test_a_nudge_is_push_text(brain_db, push, kind):  # noqa: F811
    sid = _add(kind, "صباح الخير")
    assert _tick()["fired"] == 1
    assert _get(sid)["status"] == "sent" and push["sent"][0][1] == "صباح الخير"


def test_a_nudge_without_apns_or_devices_fails(brain_db, monkeypatch):  # noqa: F811
    sid = _add("daily_nudge", "صباح")
    _tick()
    assert _get(sid)["status"] == "failed"
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [])
    sid = _add("summary_nudge", "ملخص")
    _tick()
    assert _get(sid)["status"] == "failed"


# ── scenes ───────────────────────────────────────────────────────────────────

def test_a_scene_revert_is_applied_through_the_scene_actuator(brain_db, monkeypatch):  # noqa: F811
    from app.features import scene_store
    applied = []
    monkeypatch.setattr(scene_store, "_actuate",
                        lambda actions: applied.extend(actions) or {"sent": 1, "missed": [], "offline": [], "skipped": []})
    sid = _add("scene", "light → on", payload={"device": "light", "value": "on"})
    assert _tick()["fired"] == 1
    assert applied == [{"device": "light", "value": "on"}]
    assert _get(sid)["status"] == "sent"


def test_a_missed_scene_retries_then_fails_and_he_is_told(brain_db, push, monkeypatch):  # noqa: F811
    from app.features import scene_store
    monkeypatch.setattr(scene_store, "_actuate", lambda actions: {"sent": 0, "missed": ["light"], "offline": [], "skipped": []})
    sid = _add("scene", "light → on", payload={"device": "light", "value": "on"})
    now = NOW
    for attempt in range(1, scene_store.MAX_TIMER_TRIES):
        _tick(now=now)
        row = _get(sid)
        assert row["status"] == "pending" and row["payload"]["tries"] == attempt
        now = now + timedelta(minutes=1)
    assert push["sent"] == []
    _tick(now=now)
    assert _get(sid)["status"] == "failed"
    [(_token, body, _data)] = push["sent"]
    assert "light → on" in body and "ما وصل" in body


# ── what the runner leaves alone ─────────────────────────────────────────────

def test_future_self_messages_and_cancelled_rows_are_not_fired(brain_db, push):  # noqa: F811
    future = _add("message_to_future_self", "إلك")
    cancelled = _add(status="cancelled")
    assert _tick() == {"fired": 0, "failed": 0}
    assert R.users_with_due(brain_db, NOW) == []
    assert [_get(s)["status"] for s in (future, cancelled)] == ["pending", "cancelled"]
    assert push["sent"] == []


def test_the_tick_runs_each_tenant_in_its_own_scope(brain_db, push):  # noqa: F811
    a, b = _add(text="أ"), _add(text="ب", profile=B)
    assert sorted(R.users_with_due(brain_db)) == ["userA", "userB"]
    assert R.run_all_due(brain_db) == 2
    assert _get(a)["status"] == "sent" and _get(b, B)["status"] == "sent"
    assert sorted((t, body) for t, body, _ in push["sent"]) == [("tok-userA", "أ"), ("tok-userB", "ب")]


# ── future self, in the brain's turn ─────────────────────────────────────────

def _turn(model, message="شو الأخبار"):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA",
                             complete=model)


def test_a_future_message_is_delivered_into_the_next_reply_once(brain_db):  # noqa: F811
    sid = _add("message_to_future_self", "لا تنسى تتصل بأمك")
    later = _add("message_to_future_self", "بعدين", minutes_ago=-60 * 24)
    first = _turn(ScriptedModel(text_reply("أهلين")))["final_response"]
    assert "لا تنسى تتصل بأمك" in first and "بعدين" not in first
    row = _get(sid)
    assert row["status"] == "sent" and row["payload"]["delivered_at"]
    second = _turn(ScriptedModel(text_reply("أهلين")))["final_response"]
    assert "لا تنسى تتصل بأمك" not in second
    assert _get(later)["status"] == "pending"


def test_a_failed_turn_delivers_nothing(brain_db):  # noqa: F811
    sid = _add("message_to_future_self", "رسالة")
    state = _turn(lambda *a, **k: None)
    assert state["error"]
    assert _get(sid)["status"] == "pending"


def test_another_tenants_message_never_reaches_this_turn(brain_db):  # noqa: F811
    _add("message_to_future_self", "سر ب", profile=B)
    assert "سر ب" not in _turn(ScriptedModel(text_reply("أهلين")))["final_response"]


# ── mood entry (the old emotional moment) ────────────────────────────────────

def test_a_mood_is_the_users_words_sealed_once_per_turn(brain_db, monkeypatch):  # noqa: F811
    from cryptography.fernet import Fernet

    from app.utils import ltm_crypto
    monkeypatch.setattr(ltm_crypto, "_fernet", Fernet(Fernet.generate_key()))
    monkeypatch.setattr(ltm_crypto, "_init_attempted", True)
    monkeypatch.setattr(entries, "embed_text", lambda t: pytest.fail("embedded a mood"))
    ctx = TurnCtx(user_id="userA", message="اليوم كان صعب كثير بالشغل")
    with active_user_profile_context(A):
        first = tools.execute("remember", {"kind": "mood", "text": "متوتر",
                                           "data": {"mood": "stressed"}}, ctx)
        again = tools.execute("remember", {"kind": "mood", "text": "متوتر",
                                           "data": {"mood": "sad"}}, ctx)
        rows = entries.list_entries("mood")
    assert first["ok"] and again["id"] == first["id"] and len(rows) == 1
    assert rows[0]["data"] == {"mood": "stressed", "encrypted": True}
    assert ltm_crypto.decrypt_field(rows[0]["text"]) == "اليوم كان صعب كثير بالشغل"


@pytest.mark.parametrize("data", [{}, {"mood": "neutral"}, {"mood": "bored"}])
def test_a_mood_the_old_turn_would_not_keep_is_refused(brain_db, data):  # noqa: F811
    with active_user_profile_context(A):
        out = tools.execute("remember", {"kind": "mood", "text": "x", "data": data},
                            TurnCtx(user_id="userA", message="x"))
        assert out["ok"] is False and entries.list_entries("mood") == []


def test_the_turn_writes_a_mood_when_the_model_records_one(brain_db):  # noqa: F811
    from brain_fakes import tools_reply
    model = ScriptedModel(tools_reply(call("remember", kind="mood", text="زعلان",
                                           data={"mood": "sad"})),
                          text_reply("سلامتك"))
    _turn(model, "زعلان كثير اليوم")
    with active_user_profile_context(A):
        (row,) = entries.list_entries("mood")
    assert row["data"]["mood"] == "sad" and row["source"] == "chat"
    assert "mood" in model.seen[0][0]["content"]


# ── speaker gate on the brain's tools ────────────────────────────────────────

@pytest.mark.parametrize("name, args, sensitive", [
    ("list_delete", {"match_text": "حليب"}, True),
    ("list_update", {"match_text": "حليب", "all_matching": True, "done": True}, True),
    ("list_update", {"match_text": "حليب", "done": True}, False),
    ("schedule_cancel", {"match_text": "دوا"}, True),
    ("log_delete", {"kind": "expense"}, True),
    ("undo", {}, True),
    ("log_update", {"kind": "expense", "amount": 4}, False),
    ("schedule_update", {"match_text": "دوا", "all_matching": True, "when": "بكرا"}, True),
    ("schedule_update", {"match_text": "دوا", "when": "بكرا"}, False),
    ("schedule", {"kind": "message_to_future_self", "text": "x", "when": "بكرا"}, True),
    ("schedule", {"kind": "reminder", "text": "x", "when": "بكرا"}, False),
    ("confirm", {}, True),
    ("recall", {}, False),
    ("list_add", {"list": "shopping", "text": "x"}, False),
])
def test_the_speaker_gate_covers_the_brains_destructive_calls(name, args, sensitive):
    from app.api.voice_ws.speaker import _is_sensitive_call
    assert _is_sensitive_call(name, args) is sensitive


def test_the_voice_loop_asks_the_gate_with_the_call_args():
    import inspect

    from app.api.voice_ws import tool_rounds
    src = inspect.getsource(tool_rounds)
    assert "gate_on and _is_sensitive_call(fc.name, dict(fc.args or {}))" in src


def test_the_due_scan_has_an_index_that_leads_with_status(brain_db):  # noqa: F811
    """The tick reads every tenant: an index led by the tenant cannot serve it."""
    keys = [list(ix["key"]) for ix in brain_db[R._base.SCHEDULES].index_information().values()]
    assert [("status", 1), ("fire_at", 1)] in keys


# ── the robot rings too ──────────────────────────────────────────────────────

@pytest.fixture
def robot(monkeypatch):
    """One paired robot with a buzzer and a screen; records what is sent to it."""
    from app.features import device_store
    from app.integrations import robot_link
    state = {"online": True}
    sent = []

    def on_output(output):
        if output not in ("buzzer", "screen"):
            return []
        return [{"name": f"sandy_{output}", "control_type": "enum" if output == "buzzer" else "text",
                 "meta": {"max_bytes": 255} if output == "screen" else {"values": ["alert"]},
                 "transport": {"kind": "node", "node_id": "n1", "output": output},
                 "online": state["online"], "board_gone": not state["online"]}]

    class Client:
        def send_to_device(self, address, payload):
            sent.append((address, payload))
            return Sent(True)

        def send_service(self, address, payload):
            sent.append((address, payload[:8]))
            return Sent(True)

    monkeypatch.setattr(device_store, "devices_on_output", on_output)
    monkeypatch.setattr(robot_link, "get_robot_link", lambda: Client())
    return {"sent": sent, "state": state}


def test_a_reminder_rings_on_the_robot_when_it_is_on(brain_db, robot):  # noqa: F811
    _add(text="الدوا")
    assert _tick()["fired"] == 1
    assert robot["sent"] == [("n1/buzzer", "alert"), ("n1/screen", "text:الدوا")]


def test_a_robot_that_is_off_is_left_alone(brain_db, robot):  # noqa: F811
    robot["state"]["online"] = False
    _add()
    assert _tick()["fired"] == 1 and robot["sent"] == []


def test_the_robot_keeps_the_users_switches(brain_db, robot):  # noqa: F811
    from app.features import notify_prefs
    brain_db["sandy_users"].insert_one({"_id": "userA"})
    notify_prefs.save("userA", {"quiet_start": "00:00", "quiet_end": "23:59"})
    _add(text="الدوا")
    _tick()
    assert robot["sent"] == [("n1/screen", "text:الدوا")]   # quiet hours: no sound
    robot["sent"].clear()
    notify_prefs.save("userA", {"reminders": False})
    _add(text="المي")
    _tick()
    assert robot["sent"] == []


def test_a_stale_reminder_does_not_ring_the_robot(brain_db, robot):  # noqa: F811
    _add(minutes_ago=R.LOOKBACK_MIN + 5)
    _tick()
    assert robot["sent"] == []


def _font_ranges(name="sandy_font_ar_24.c"):
    """The code points the robot's screen font draws, read from the generated file's own
    `--range` line, so the test follows the font if it is generated again."""
    import pathlib
    import re
    src = pathlib.Path(__file__).resolve().parents[1] / "firmware/brain-core/main/fonts" / name
    spec = re.search(r"--range (\S+)", src.read_text(encoding="utf-8")).group(1)
    spans = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        spans.append((int(lo, 16), int(hi or lo, 16)))
    return spans


def test_the_robot_face_text_has_only_characters_her_font_draws():
    """«⏰» is not in her font: on 16 Dec 2026 it showed as an empty box before every reminder."""
    spans = _font_ranges()
    shown = R._face_text("خدي الدوا 10:30")
    missing = [c for c in shown if not any(lo <= ord(c) <= hi for lo, hi in spans)]
    assert missing == []


# ── a reminder rings on time ─────────────────────────────────────────────────

def test_a_reminder_rings_within_seconds_of_its_time_not_at_the_next_minute(brain_db, robot):  # noqa: F811
    """The minute tick counts from the boot, not the clock: a reminder at 10:00:00 rang on the
    robot up to a minute late. The reminders' own tick runs every few seconds."""
    with active_user_profile_context(A):
        schedules.add("reminder", "الدوا", NOW - timedelta(seconds=2))
        schedules.add("task", "شوف الطقس", NOW - timedelta(seconds=2))
    assert R.run_due_reminders(brain_db, NOW) == 1
    assert ("n1/screen", "text:الدوا") in robot["sent"]
    with active_user_profile_context(A):
        left = schedules.list_schedules("task", status="pending")
    assert [r["text"] for r in left] == ["شوف الطقس"]   # the rest waits for the minute tick


def test_the_runner_looks_at_reminders_every_few_seconds(brain_db, monkeypatch):  # noqa: F811
    import apscheduler.schedulers.background as bg
    jobs = {}

    class Sched:
        def __init__(self, **kw):
            pass

        def add_job(self, fn, trigger, **kw):
            jobs[kw["id"]] = (fn, trigger, kw)

        def start(self):
            pass

    monkeypatch.setattr(bg, "BackgroundScheduler", Sched)
    monkeypatch.setattr(R, "_started", False)
    monkeypatch.setattr(R, "_scheduler", None)
    assert R.start_schedule_runner(brain_db)
    fn, trigger, kw = jobs["reminders_on_time"]
    assert fn is R.run_due_reminders and trigger == "interval" and kw["seconds"] <= 5


# ── a reminder comes off her face by itself ─────────────────────────────────

@pytest.fixture
def later(monkeypatch):
    """The runner's scheduler, holding the one-off jobs it is given so a test runs them."""
    jobs = []

    class Sched:
        def add_job(self, fn, trigger, run_date=None, args=(), **kw):
            jobs.append((fn, trigger, run_date, args))

    monkeypatch.setattr(R, "_scheduler", Sched())
    return jobs


@pytest.fixture
def screen_state(monkeypatch):
    """The screen device's recorded state, as `device_store.set_state` keeps it."""
    from app.features import device_store
    state = {}
    monkeypatch.setattr(device_store, "set_state", lambda name, payload: state.__setitem__(name, payload))
    monkeypatch.setattr(device_store, "get_device", lambda name: (
        {"name": name, "state": state.get(name, ""), "online": True,
         "transport": {"kind": "node", "node_id": "n1", "output": "screen"}}))
    return state


def test_a_reminder_on_her_face_is_taken_down_after_thirty_seconds(brain_db, robot, later, screen_state):  # noqa: F811
    """Plain text has no expiry on the board: a reminder stayed on her face until something
    else cleared it."""
    _add(text="الدوا")
    _tick()
    [(fn, trigger, run_date, args)] = later
    assert trigger == "date" and run_date == NOW + timedelta(seconds=R.FACE_HOLD_S)
    assert 20 <= R.FACE_HOLD_S <= 40
    robot["sent"].clear()
    fn(*args)
    assert robot["sent"] == [("n1/screen", "dismiss")]


def test_something_else_on_her_face_is_not_taken_down(brain_db, robot, later, screen_state):  # noqa: F811
    _add(text="الدوا")
    _tick()
    screen_state["sandy_screen"] = "text:أهلا"   # he put a line up after it
    robot["sent"].clear()
    fn, _, _, args = later[0]
    fn(*args)
    assert robot["sent"] == []


@pytest.mark.parametrize("card", [
    {"kind": "number", "title": "الحرارة", "value": "21"},
    {"kind": "image", "image_id": "pic1"},
])
def test_a_card_or_picture_shown_after_the_reminder_is_not_taken_down(brain_db, robot, later,  # noqa: F811
                                                                      screen_state, monkeypatch, card):
    """The board's dismiss takes cards and pictures down too: one shown within the thirty
    seconds is recorded as the screen's state, so the reminder's dismiss leaves it."""
    from app.features import face_cards, node_store, screen_sender
    monkeypatch.setattr(node_store, "get_node", lambda node_id: {"capabilities": ["screen_card"]})
    monkeypatch.setattr(face_cards, "_picture", lambda image_id: b"x")
    monkeypatch.setattr(screen_sender, "to_rgb565", lambda data: b"\0" * 64)
    _add(text="الدوا")
    _tick()
    with active_user_profile_context(A):
        assert face_cards.send(card) == 1
    robot["sent"].clear()
    fn, _, _, args = later[0]
    fn(*args)
    assert ("n1/screen", "dismiss") not in robot["sent"]


# ── a note on a board that draws one (firmware 0.13.11) ─────────────────────────

@pytest.fixture
def note_board(monkeypatch):
    """The robot's board says it draws notes."""
    from app.features import node_store
    monkeypatch.setattr(node_store, "get_node",
                        lambda node_id: {"capabilities": ["screen_card", "screen_note", "mood_hold"]})


def _note(payload: str) -> dict:
    assert payload.startswith("note:"), payload
    return json.loads(payload[5:])


def test_a_board_that_draws_notes_gets_the_reminder_with_its_time(brain_db, robot, note_board):  # noqa: F811
    """Her small face stays on top and the reminder sits in a bubble under it, its time over it."""
    from app.brain import lang
    from app.utils.time import zone_for
    sid = _add(text="الدوا")
    _tick()
    [(address, payload)] = [s for s in robot["sent"] if s[0].endswith("/screen")]
    note = _note(payload)
    at = _get(sid)["fire_at"]
    at = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(zone_for(A["chat_id"]))
    with lang.using(lang.for_user(A["chat_id"])):
        assert note == {"text": "الدوا", "time": lang.clock(at.hour, at.minute),
                        "hold": R.FACE_HOLD_S, "id": sid}
    assert ("n1/buzzer", "alert") in robot["sent"]


def test_an_older_board_still_gets_the_line(brain_db, robot):  # noqa: F811
    _add(text="الدوا")
    _tick()
    assert ("n1/screen", "text:الدوا") in robot["sent"]


def test_a_note_leaves_by_itself_and_the_server_only_tidies_up_after(brain_db, robot, note_board,  # noqa: F811
                                                                     later, screen_state):
    """The board takes the note down with its own animation at its hold; the server's dismiss
    comes a little later, so it never cuts that short, and only if the note is still shown."""
    _add(text="الدوا")
    _tick()
    [(fn, trigger, run_date, args)] = later
    assert run_date == NOW + timedelta(seconds=R.FACE_HOLD_S + R.NOTE_GRACE_S)
    assert screen_state["sandy_screen"].startswith("note:")
    robot["sent"].clear()
    fn(*args)
    assert robot["sent"] == [("n1/screen", "dismiss")]


def test_done_or_snoozed_on_the_phone_takes_the_note_off_her_face(brain_db, robot, note_board,  # noqa: F811
                                                                  later, screen_state):
    sid = _add(text="الدوا")
    _tick()
    robot["sent"].clear()
    with active_user_profile_context(A):
        R.take_off_face("another")
        assert robot["sent"] == []
        R.take_off_face(sid)
    assert robot["sent"] == [("n1/screen", "dismiss")]
    assert screen_state["sandy_screen"] == "dismiss"


def test_a_note_she_no_longer_shows_is_left_alone(brain_db, robot, note_board, later, screen_state):  # noqa: F811
    sid = _add(text="الدوا")
    _tick()
    screen_state["sandy_screen"] = "text:أهلا"
    robot["sent"].clear()
    with active_user_profile_context(A):
        R.take_off_face(sid)
    assert robot["sent"] == []


def test_the_board_reporting_notes_is_kept():
    from app.features import node_store
    assert node_store._clean_caps(["screen_note", "nonsense"]) == ["screen_note"]


# ── a new time given while, or after, the old one rings ─────────────────────

def test_a_snooze_while_the_reminder_still_rings_is_kept(brain_db, push, monkeypatch):  # noqa: F811
    """The push takes seconds and a task minutes: a new time given meanwhile was settled over
    as «sent», and the snooze never rang."""
    sid = _add()
    ring = R._fire

    def snoozed_meanwhile(doc, uid, now):
        got = ring(doc, uid, now)
        schedules.snooze(schedules.get(sid), NOW + timedelta(minutes=10))
        return got

    monkeypatch.setattr(R, "_fire", snoozed_meanwhile)
    _tick()
    row = _get(sid)
    assert row["status"] == "pending" and W.aware_utc(row["fire_at"]) == NOW + timedelta(minutes=10)
    monkeypatch.setattr(R, "_fire", ring)
    assert _tick(now=NOW + timedelta(minutes=10)) == {"fired": 1, "failed": 0}


def test_a_repeat_set_while_the_reminder_rings_is_kept(brain_db, push, monkeypatch):  # noqa: F811
    sid = _add()
    ring = R._fire

    def repeated_meanwhile(doc, uid, now):
        got = ring(doc, uid, now)
        schedules.update(sid, recurrence="FREQ=DAILY")
        return got

    monkeypatch.setattr(R, "_fire", repeated_meanwhile)
    _tick()
    row = _get(sid)
    assert row["status"] == "pending" and W.aware_utc(row["fire_at"]) > NOW


@pytest.mark.parametrize("payload", [None, {"important": True}])
def test_a_snooze_after_a_push_tried_twice_rings_on_the_robot_too(brain_db, push, monkeypatch,  # noqa: F811
                                                                  payload):
    """The count of the old ring's tries stayed on the row, and the robot took the snooze for one
    more try of a ring it had made."""
    rang = []
    monkeypatch.setattr(R, "_ring_robot", lambda *a, **k: rang.append(a))
    sid = _add(minutes_ago=0, payload=payload)
    push["state"].update(ok=False, status="http_503")
    _tick()
    push["state"].update(ok=True, status="ok")
    _tick(now=NOW + timedelta(minutes=1))
    assert len(rang) == 1 and _get(sid)["status"] == "sent"
    later = NOW + timedelta(minutes=10)
    with active_user_profile_context(A):
        row = schedules.get(sid)
        schedules.update(sid, fire_at=later, status="pending", payload=row["payload"] if payload else None)
    _tick(now=later)
    assert len(rang) == 2
