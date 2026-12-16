"""The weekly summary (`features/weekly_summary.py`, phase five, behind the `routines` switch): one
row an account, on the day and at the hour he chose, from the Suggestions screen or by talk;
never made by the schedule tool or route; in both languages, each account seeing only its own."""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import schedules
from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.features import weekly_summary as W
from app.notify import mail as mail_module
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context

# A Wednesday morning, on his clock.
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def on(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA", "userB"]}')
    for uid in ("userA", "userB"):
        brain_db["sandy_users"].insert_one({"_id": uid, "language": "ar"})
    return brain_db


def _set(weekday, at, profile=A, now=NOW):
    with active_user_profile_context(profile):
        return W.set_to(weekday, at, now=now)


def _setting(profile=A):
    with active_user_profile_context(profile):
        return W.setting()


def _rows(db):
    return list(db["sandy_schedules"].find({"kind": W.KIND}))


# ── his choice of day and time ──────────────────────────────────────────────

def test_one_row_an_account_on_the_day_and_hour_he_chose(on):
    assert _setting() == {"on": False, "weekday": None, "at": None}
    assert _set(6, "18:00") == {"on": True, "weekday": 6, "at": "18:00"}
    assert _set(1, "09:30") == {"on": True, "weekday": 1, "at": "09:30"}
    rows = _rows(on)
    assert len(rows) == 1 and rows[0]["recurrence"] == "FREQ=WEEKLY"
    with active_user_profile_context(A):
        local = schedules.get(rows[0]["_id"])["fire_at"].replace(tzinfo=timezone.utc).astimezone(USER_TZ)
    assert local > NOW and local.isoweekday() % 7 + 1 == 1 and (local.hour, local.minute) == (9, 30)


def test_off_takes_it_away(on):
    _set(6, "18:00")
    with active_user_profile_context(A):
        assert W.turn_off() == {"on": False, "weekday": None, "at": None}
    assert _rows(on) == []


@pytest.mark.parametrize("weekday,at,code", [(0, "18:00", "bad_day"), (8, "18:00", "bad_day"),
                                             (3, "25:00", "bad_time"), (3, "6pm", "bad_time")])
def test_a_day_or_time_that_is_none_is_refused(on, weekday, at, code):
    with pytest.raises(W.Refused) as caught:
        _set(weekday, at)
    assert caught.value.code == code and _rows(on) == []


def test_each_account_has_its_own(on):
    _set(6, "18:00")
    assert _setting(B)["on"] is False
    _set(2, "07:00", profile=B)
    assert _setting() == {"on": True, "weekday": 6, "at": "18:00"}
    assert len(_rows(on)) == 2


def test_the_schedule_tool_never_makes_one(on):
    names = [t["function"]["name"] for t in tools.openai_tools("userA")]
    schedule = next(t["function"] for t in tools.openai_tools("userA") if t["function"]["name"] == "schedule")
    assert W.KIND not in schedule["parameters"]["properties"]["kind"]["enum"] and names
    with active_user_profile_context(A):
        out = tools.execute("schedule", {"kind": W.KIND, "text": "x", "when": "بكرا الساعة ٦"},
                            TurnCtx(user_id="userA"))
    assert not out.get("ok") and _rows(on) == []


# ── by talk ─────────────────────────────────────────────────────────────────

def _talk(language="ar", profile=A, **args):
    with active_user_profile_context(profile), lang.using(language):
        return tools.execute("weekly_summary_set", args, TurnCtx(user_id=profile["chat_id"]))


@pytest.mark.parametrize("language", ["ar", "en"])
def test_by_talk_he_sets_it_moves_it_and_turns_it_off(on, language):
    out = _talk(language, weekday=6, at="١٨:٠٠")
    with lang.using(language):
        said = lang.say("weekly_on", day=lang.say("routine_day_6"), time=lang.clock(18, 0))
    assert out["ok"] and out["reply"] == said
    assert _setting() == {"on": True, "weekday": 6, "at": "18:00"}
    assert _talk(language, at="9")["ok"]                       # the day he had stays
    assert _setting() == {"on": True, "weekday": 6, "at": "09:00"}
    out = _talk(language, off=True)
    assert out["ok"] and out["reply"] == lang.PHRASES["weekly_off"][language]
    assert _setting()["on"] is False


@pytest.mark.parametrize("language", ["ar", "en"])
def test_by_talk_without_a_day_or_a_time_she_asks(on, language):
    out = _talk(language, at="18:00")
    assert not out.get("ok") and out["reply"] == lang.PHRASES["weekly_ask"][language]
    out = _talk(language, weekday=6, at="six")
    assert not out.get("ok") and out["reply"] == lang.PHRASES["weekly_bad_time"][language]
    assert _rows(on) == []


def test_by_talk_only_with_the_switch(on, monkeypatch):
    assert "weekly_summary_set" in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert "weekly_summary_set" in {d["name"] for d in tools.declarations("userA")}
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert "weekly_summary_set" not in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert not _talk(weekday=6, at="18:00").get("ok") and _rows(on) == []


# ── the week told ───────────────────────────────────────────────────────────

SMTP = {"SANDY_SMTP_HOST": "smtp.gmail.com", "SANDY_SMTP_USER": "sandy@gmail.com",
        "SANDY_SMTP_PASSWORD": "app-password", "SANDY_PUBLIC_URL": "https://sandy.example"}
PROPOSAL = {"tool": "schedule", "args": {"kind": "reminder", "text": "«خبز»؟"}}
WROTE = {"ar": "أسبوعك كان مليان وخلّصت كتير.", "en": "A full week, and you got a lot done."}


@pytest.fixture
def week(on, monkeypatch):
    """Two accounts with the switch and his rules on, an address confirmed each, a phone each;
    every email, push and model call kept, none made."""
    from app import notify
    from app.brain import background
    from app.features import push_tokens_store, suggestions_store, users_store
    from app.notify import mail
    from app.services import apns
    for k, v in SMTP.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA", "userB"], "rules": ["userA", "userB"]}')
    suggestions_store.init_suggestions_store(on)
    mails, pushes, calls, reply = [], [], [], [WROTE["ar"]]
    monkeypatch.setattr(mail, "_post", lambda to, subject, body, html="": mails.append(
        NS(to=to, subject=subject, body=body, html=html)))
    monkeypatch.setattr(notify, "CHANNELS", [])        # a task's own result is not emailed here
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(apns, "send_background", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [f"tok-{uid}"])
    monkeypatch.setattr(apns, "send", lambda token, title, body, data=None, silent=False, category=None:
                        pushes.append(NS(token=token, title=title, body=body, data=data)) or (True, "ok"))

    def model(what, messages, *, priority, user_id=None, **kw):
        calls.append(NS(what=what, messages=messages, priority=priority, user_id=user_id))
        if isinstance(reply[0], Exception):
            raise reply[0]
        return reply[0]

    monkeypatch.setattr(background, "call", model)
    for uid in ("userA", "userB"):
        users_store.set_notify_email(uid, {"address": f"{uid}@example.com", "confirmed": True})
    return NS(db=on, mails=mails, pushes=pushes, calls=calls, reply=reply)


def _his_week(profile=A, word="خبز"):
    """One thing done, one late, what a task found, and a routine to suggest, all named ``word``."""
    from app import notify
    from app.blocks import items
    from app.features import suggestions_store
    now = datetime.now(timezone.utc)
    with active_user_profile_context(profile):
        items.add("shopping", f"{word} done", done=True, done_at=now - timedelta(days=2))
        items.add("tasks", f"{word} late", due=now - timedelta(days=1))
        notify.deliver("t1", f"{word} watch", f"{word} found", "ar")
        # Found an hour ago: a date is kept to the millisecond, so a result found in the same
        # millisecond as the summary's own now fell outside its [start, now) (a flake, 16 Dec).
        from app.blocks import _base
        _base.coll(notify.RESULTS).update_many({"title": f"{word} watch"},
                                              {"$set": {"at": now - timedelta(hours=1)}})
        suggestions_store.note({"key": f"k-{word}", "source": "event", "what": {"name": "add", "args": {}},
                                "said": f"{word} routine", "cadence": "daily", "weekday": None,
                                "at": "07:45", "seen": [now - timedelta(days=d) for d in range(1, 4)]},
                               PROPOSAL)
        return suggestions_store.listed()[0]


def _due(db, profile=A):
    """His summary set, and its time come."""
    _set(6, "18:00", profile=profile, now=datetime.now(timezone.utc))
    db["sandy_schedules"].update_one({"_id": f"{W.KIND}:{profile['chat_id']}"},
                                     {"$set": {"fire_at": datetime.now(timezone.utc) - timedelta(minutes=1)}})


def _fire(profile=A):
    from app.services import schedule_runner
    with active_user_profile_context(profile):
        return schedule_runner.run_due(profile["chat_id"])


@pytest.mark.parametrize("language", ["ar", "en"])
def test_on_its_hour_his_week_goes_by_email_and_push_in_his_language(week, language):
    from app.features import rules_store, suggestions_store
    week.db["sandy_users"].update_one({"_id": "userA"}, {"$set": {"language": language}})
    week.reply[0] = WROTE[language]
    offer = _his_week()
    with active_user_profile_context(A):
        rules_store.add("اكتبي الأرقام بالكلمات", language="ar", source="chat")
    _due(week.db)
    assert _fire() == {"fired": 1, "failed": 0}
    [asked] = week.calls
    assert asked.what == "weekly_summary" and asked.priority == "background" and asked.user_id == "userA"
    system, user = asked.messages[0]["content"], asked.messages[1]["content"]
    assert W.WEEK_PROMPT in system and "اكتبي الأرقام بالكلمات" in system
    assert lang.PHRASES["nudge_write_in"][language] in system
    assert all(w in user for w in ("خبز done", "خبز late", "خبز watch", "خبز found"))
    assert "خبز routine" not in user                           # an offer is the code's words, not the model's
    [mail] = week.mails
    assert mail.to == "userA@example.com" and mail.subject == lang.PHRASES["weekly_subject"][language]
    with active_user_profile_context(A), lang.using(language):
        offered = suggestions_store.get(offer["id"])
        assert mail_module._isolated(suggestions_store.text(offered)) in mail.body  # its name isolated
    assert WROTE[language] in mail.body and WROTE[language] in mail.html
    assert "https://sandy.example/api/notify/suggestions/open" in mail.body
    assert lang.PHRASES["weekly_offers_head"][language] in mail.body
    [push] = week.pushes
    assert push.token == "tok-userA" and push.data["kind"] == W.KIND and WROTE[language] in push.body
    assert offered["status"] == "offered" and offered["offers"][-1]["channel"] == "weekly"
    with active_user_profile_context(A):
        row = schedules.get(f"{W.KIND}:userA")
    assert row["status"] == "pending" and row["fire_at"].replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)
    assert _setting() == {"on": True, "weekday": 6, "at": "18:00"}


def test_another_accounts_week_never_reaches_his(week):
    _his_week(profile=B, word="سرّB")
    _his_week(profile=A, word="خبز")
    _due(week.db)
    _fire()
    seen = " ".join(m["content"] for m in week.calls[0].messages)
    told = week.mails[0].body + week.mails[0].html + week.pushes[0].body
    assert "سرّB" not in seen and "سرّB" not in told and "خبز" in seen
    with active_user_profile_context(B):
        from app.features import suggestions_store
        assert suggestions_store.listed()[0]["status"] == "new"


def test_a_quiet_week_calls_no_model_and_sends_nothing(week):
    _due(week.db)
    assert _fire() == {"fired": 1, "failed": 0}
    assert week.calls == [] and week.mails == [] and week.pushes == []


def test_with_the_switch_off_nothing_is_told(week, monkeypatch):
    _his_week()
    _due(week.db)
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert _fire() == {"fired": 1, "failed": 0}
    assert week.calls == [] and week.mails == [] and week.pushes == []


def test_with_her_nudges_off_no_suggestion_rides_on_it(week):
    from app.features import notify_prefs, suggestions_store
    offer = _his_week()
    notify_prefs.save("userA", {"proactive": False})
    _due(week.db)
    _fire()
    assert "خبز routine" not in week.mails[0].body
    assert lang.PHRASES["weekly_offers_head"]["ar"] not in week.mails[0].body
    with active_user_profile_context(A):
        assert suggestions_store.get(offer["id"])["status"] == "new"


def test_no_more_than_three_suggestions(week):
    from app.features import suggestions_store
    for n in range(5):
        _his_week(word=f"w{n}")
    _due(week.db)
    _fire()
    with active_user_profile_context(A):
        offered = [r for r in suggestions_store.listed() if r["status"] == "offered"]
    assert len(offered) == W.OFFERS == 3
    assert week.mails[0].body.count("/api/notify/suggestions/open") == 3


def test_a_failed_model_still_tells_the_week_in_the_codes_words(week):
    week.reply[0] = OSError("down")
    _his_week()
    _due(week.db)
    assert _fire() == {"fired": 1, "failed": 0}
    with lang.using("ar"):
        said = lang.say("weekly_fallback", done=lang.number(1), late=lang.number(1), found=lang.number(1))
    assert said in week.mails[0].body and said in week.pushes[0].body


def test_with_neither_an_address_nor_a_phone_it_waits_a_week_and_offers_nothing(week, monkeypatch):
    from app.features import push_tokens_store, suggestions_store, users_store
    offer = _his_week()
    users_store.set_notify_email("userA", None)
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [])
    _due(week.db)
    assert _fire() == {"fired": 0, "failed": 1}
    with active_user_profile_context(A):
        row = schedules.get(f"{W.KIND}:userA")
        assert suggestions_store.get(offer["id"])["status"] == "new"
    assert row["status"] == "pending" and row["last_error"]
    assert row["fire_at"].replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)
    # A phone alone is enough.
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [f"tok-{uid}"])
    _due(week.db)
    assert _fire() == {"fired": 1, "failed": 0}
    assert week.mails == [] and len(week.pushes) == 1
    with active_user_profile_context(A):
        assert suggestions_store.get(offer["id"])["offers"][-1]["channel"] == "weekly"


def test_the_emails_link_opens_the_suggestions_screen_and_answers_nothing(week):
    from app.api.server import create_app
    client = create_app(mongo_db=week.db).test_client()
    for language in ("ar", "en"):
        page = client.get(f"/api/notify/suggestions/open?lang={language}")
        assert page.status_code == 200 and "sandy://suggestions" in page.get_data(as_text=True)
        assert html.escape(lang.PHRASES["weekly_open_page"][language]) in page.get_data(as_text=True)
