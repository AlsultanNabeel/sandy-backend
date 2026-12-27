"""What she offers to do on her own (`features/suggestions_store.py`, phase five): one offer at
most, in the chat, after the reply that opens a conversation, in the code's own words; his yes
runs the ready call once, his no counts, «never» or a second no drops it for good, an unanswered
one is no no; never more than the day's cap, never in his quiet hours, in Focus, with «تنبيهات
ساندي» off, or on the call."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, text_reply  # noqa: F401

from app.blocks import schedules, tasks
from app.brain import lang, loop
from app.features import notify_prefs, suggestions_store as S, trace_store
from app.utils.user_profiles import active_user_profile_context

WEATHER = {"tool": "task_create", "args": {
    "title": "شو الطقس برام الله؟", "instructions": "شو الطقس برام الله؟", "every_minutes": 1440,
    "check_tool": "weather", "check_args": {"city": "رام الله"}, "tools": ["weather"]}}


@pytest.fixture
def db(brain_db, monkeypatch):  # noqa: F811
    S.init_suggestions_store(brain_db)
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA", "userB"], "tasks": ["userA", "userB"]}')
    for uid in ("userA", "userB"):
        brain_db["sandy_users"].insert_one({"_id": uid})
    # A task's first run reads the weather: a stand-in, nothing goes out.
    from app.brain import tools
    monkeypatch.setitem(tools.HANDLERS, "weather", lambda a, c: {"ok": True, "city": a.get("city"),
                                                                 "reply": "مشمس"})
    return brain_db


def _routine(key="k1", proposal=None, said="شو الطقس برام الله؟", name="weather", days=3, **over):
    now = datetime.now(timezone.utc)
    routine = {"key": key, "source": "tool", "what": {"name": name, "args": {"city": "رام الله"}},
               "said": said, "cadence": "daily", "weekday": None, "at": "07:45",
               "seen": [now - timedelta(days=d) for d in range(1, days + 1)], **over}
    S.note(routine, proposal or WEATHER)
    return routine


def _make(profile=A, **kw):
    with active_user_profile_context(profile):
        _routine(**kw)
        return S.listed()[0]


def _turn(message, pending=None, profile=A, reply="أهلين!"):
    with active_user_profile_context(profile):
        return loop.run_turn(message, user_id=profile["chat_id"], chat_id=profile["chat_id"], pending_state=pending,
                             complete=ScriptedModel(text_reply(reply)))


def _row(sid, profile=A):
    with active_user_profile_context(profile):
        return S.get(sid)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_question_is_the_suggestions_own_words(db, language):
    row = _make()
    state = _turn("مرحبا" if language == "ar" else "hello")
    with lang.using(language):
        asked = lang.PHRASES["routine_offer"][language].format(
            pattern=lang.PHRASES["pattern_daily"][language].format(time=lang.clock(7, 45)),
            said="شو الطقس برام الله؟",
            offer=lang.PHRASES["offer_task"][language].format(
                when=lang.PHRASES["when_daily"][language].format(time=lang.clock(7, 45))))
    assert state["final_response"].endswith(asked)
    assert lang.PHRASES["confirm_question"][language].split("{")[0] not in state["final_response"]
    assert state["pending_state"]["steps"][0]["tool"] == "suggestion_accept"
    assert _row(row["id"])["status"] == "offered"
    trace = db[trace_store.COLLECTION].find_one({"source": "chat"})
    assert trace["suggestion"] == {"id": row["id"], "did": "offered"}


def test_a_yes_runs_the_proposal_once_and_a_second_yes_does_nothing(db):
    row = _make()
    state = _turn("مرحبا")
    _turn("اه", state["pending_state"])
    with active_user_profile_context(A):
        running = tasks.running()
        assert len(running) == 1 and running[0]["payload"]["probe"] == {"tool": "weather",
                                                                        "args": {"city": "رام الله"}}
        assert S.get(row["id"])["status"] == "accepted" and S.get(row["id"])["made_id"] == running[0]["id"]
        again = S.answer(row["id"], "yes")
    assert again["ok"] and again["reply"] == lang.PHRASES["suggestion_done"]["ar"]
    with active_user_profile_context(A):
        assert len(tasks.running()) == 1


def test_an_add_is_set_as_a_repeating_reminder_on_yes(db):
    add = {"tool": "schedule", "args": {"kind": "reminder", "text": "«خبز»؟ عادةً بتضيفها هالوقت"}}
    with active_user_profile_context(A):
        _routine(key="r2", proposal=add, name="add", said=None, cadence="weekly", weekday=5)
        row = next(r for r in S.listed() if r["key"] == "r2")
        out = S.answer(row["id"], "yes")
        assert out["ok"]
        [made] = schedules.list_schedules("reminder", status="pending")
        assert made["recurrence"] and made["text"] == add["args"]["text"]
        assert S.next_time(row).weekday() == 3          # a Thursday


def test_a_no_counts_a_refusal_and_an_ignored_question_does_not(db):
    row = _make()
    state = _turn("مرحبا")
    # No answer twice (the question is asked once more, then let go): no refusal.
    again = _turn("ضيفي حليب للأغراض", state["pending_state"])
    assert again["pending_state"]["asked"] and again["final_response"].endswith(again["pending_state"]["asked"])
    assert _turn("وكمان خبز", again["pending_state"])["pending_state"] is None
    after = _row(row["id"])
    assert after["status"] == "new" and after["refusals"] == 0
    db["sandy_suggestions"].delete_many({"kind": "slot"})
    state = _turn("مرحبا")
    _turn("لأ", state["pending_state"])
    after = _row(row["id"])
    assert after["status"] == "refused" and after["refusals"] == 1
    with active_user_profile_context(A):
        assert tasks.running() == []


def test_refused_twice_never_comes_back_even_when_repeated_again(db):
    row = _make()
    with active_user_profile_context(A):
        S.refuse(row["id"])
        db["sandy_suggestions"].update_one({"_id": row["id"]}, {"$set": {
            "answered_at": datetime.now(timezone.utc) - timedelta(days=20)}})
        _routine()          # repeated three more times since
        assert [r["id"] for r in S.ready()] == [row["id"]]
        S.refuse(row["id"])
        assert S.get(row["id"])["status"] == "dropped"
        _routine()
        assert S.ready() == [] and len(S.listed()) == 1


def test_never_drops_it_at_once(db):
    row = _make()
    state = _turn("مرحبا")
    _turn("لا تقترحي هيك أبداً", state["pending_state"])
    assert _row(row["id"])["status"] == "dropped"


def test_refused_once_comes_back_only_after_new_repeats_and_two_weeks(db):
    row = _make()
    with active_user_profile_context(A):
        S.refuse(row["id"])
        assert S.ready() == []
        _routine()          # new repeats, but not two weeks yet
        assert S.ready() == []
        db["sandy_suggestions"].update_one({"_id": row["id"]}, {"$set": {
            "answered_at": datetime.now(timezone.utc) - timedelta(days=15),
            "seen": [datetime.now(timezone.utc) - timedelta(days=20)]}})
        assert S.ready() == []      # two weeks, but nothing repeated since
        _routine()
        assert [r["id"] for r in S.ready()] == [row["id"]]


def test_no_more_than_the_daily_cap_across_two_workers(db):
    with active_user_profile_context(A):
        for n in range(4):
            _routine(key=f"k{n}")
        rows = S.listed()
    got = []

    def worker(row):
        with active_user_profile_context(A):
            got.append(S.offer(row, "chat"))
    threads = [threading.Thread(target=worker, args=(r,)) for r in rows]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(1 for g in got if g) == S.SUGGESTIONS_A_DAY
    with active_user_profile_context(A):
        assert S.offered_today() == S.SUGGESTIONS_A_DAY
        assert not S.may_offer("userA")


def _quiet(start, end):
    notify_prefs.save("userA", {"quiet_start": start, "quiet_end": end})


@pytest.mark.parametrize("hours", [(-1, 1), (2, 1)])
def test_none_offered_inside_quiet_hours(db, hours):
    """Around his clock now, not fixed hours: those left one minute of the day out, and the
    test failed in it. The second window covers all the day but the hour after next."""
    from app.utils.time import USER_TZ
    _make()
    now = datetime.now(USER_TZ)
    _quiet(*((now + timedelta(hours=h)).strftime("%H:%M") for h in hours))
    state = _turn("مرحبا")
    assert state["pending_state"] is None and state["final_response"] == "أهلين!"


def test_none_offered_in_focus(db):
    from app.features import focus_store
    _make()
    with active_user_profile_context(A):
        assert focus_store.start_focus(25)["ok"] is not False
    assert _turn("مرحبا")["pending_state"] is None


def test_none_offered_with_sandys_nudges_off(db):
    _make()
    notify_prefs.save("userA", {"proactive": False})
    assert _turn("مرحبا")["pending_state"] is None


def test_none_in_the_chat_on_his_weekly_summarys_day(db):
    """The summary carries them that day (`features/weekly_summary.py`)."""
    from app.features import weekly_summary
    from app.utils.time import USER_TZ
    _make()
    today = weekly_summary.weekday_of(datetime.now(USER_TZ))
    with active_user_profile_context(A):
        weekly_summary.set_to(today, "23:59")
    assert _turn("مرحبا")["pending_state"] is None
    with active_user_profile_context(A):
        weekly_summary.set_to(today % 7 + 1, "23:59")
    assert _turn("مرحبا")["pending_state"]["steps"][0]["tool"] == "suggestion_accept"


def test_one_suggestion_a_turn_only_when_nothing_else_waits(db):
    from brain_fakes import call, tools_reply

    from app.blocks import items
    for n in range(2):
        _make(key=f"k{n}")
    state = _turn("مرحبا")
    assert len(state["pending_state"]["steps"]) == 1 and not state["pending_state"].get("then")
    with active_user_profile_context(A):
        for t in ("حليب", "خبز", "بيض"):
            items.add("shopping", t)
        db["sandy_suggestions"].delete_many({"kind": "slot"})
        # A turn whose own question waits: no offer behind it.
        busy = loop.run_turn("مرحبا، فضّيلي قائمة التسوق", user_id="userA", chat_id="userA2",
                             complete=ScriptedModel(tools_reply(call("list_delete", list="shopping", everything=True)),
                                                    text_reply("ok")))
    assert busy["pending_state"]["steps"][0]["tool"] == "list_delete"
    assert not busy["pending_state"].get("then")
    # In the middle of a conversation, not a greeting: none.
    db["sandy_suggestions"].delete_many({"kind": "slot"})
    _turn("كيفك؟", reply="منيحة")
    assert _turn("شو رأيك بالفيلم؟")["pending_state"] is None


def test_phase_nine_reads_ready_and_offer_under_the_same_cap(db):
    with active_user_profile_context(A):
        for n in range(3):
            _routine(key=f"k{n}")
        first = S.offer(S.ready(3)[0], "summary")
        assert first and first["asked"] == S.text(S.get(first["steps"][0]["args"]["id"]))
        assert S.get(first["steps"][0]["args"]["id"])["offers"][0]["channel"] == "summary"
    # The chat takes the second of the day; a third is no more.
    assert _turn("مرحبا")["pending_state"]
    with active_user_profile_context(A):
        assert S.offer(S.ready(3)[0], "summary") is None


def test_anothers_suggestion_is_none_of_his(db):
    theirs = _make(profile=B)
    with active_user_profile_context(A):
        assert S.get(theirs["id"]) is None and S.ready() == []
        out = S.answer(theirs["id"], "yes")
    assert not out["ok"] and _row(theirs["id"], B)["status"] == "new"


def test_the_model_calling_suggestion_accept_on_its_own_runs_nothing(db):
    """Only his yes runs it (a held question's, or the app's button): never the model's own call."""
    from brain_fakes import call, tools_reply
    row = _make()
    with active_user_profile_context(A):
        loop.run_turn("شو الأخبار؟", user_id="userA", chat_id="userA",
                      complete=ScriptedModel(tools_reply(call("suggestion_accept", id=row["id"])),
                                             text_reply("تمام")))
    assert _row(row["id"])["status"] != S.ACCEPTED


# ── with his day's brief on (phase nine): the suggestion is the brief's last line ───────────

@pytest.fixture
def briefed(db, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA", "userB"], "tasks": ["userA", "userB"], '
                                      '"brief": ["userA", "userB"]}')
    return db


def test_with_the_brief_it_is_offered_on_the_greeting_on_the_summary_channel(briefed):
    row = _make()
    state = _turn("صباح الخير")
    assert state["pending_state"] and _row(row["id"])["offers"][-1]["channel"] == "summary"


def test_with_the_brief_the_first_message_after_a_pause_offers_none(briefed):
    _make()
    assert _turn("ضيفي حليب")["pending_state"] is None


def test_the_call_points_to_the_hub_and_takes_nothing(briefed):
    from app.features import day_brief
    row = _make()
    with active_user_profile_context(A):
        block = day_brief.call_block(day_brief.call_brief("userA"))
        assert lang.PHRASES["brief_pointer"]["ar"] in block
        assert S.offered_today() == 0 and _row(row["id"])["status"] != S.OFFERED


def test_the_calls_pointer_respects_his_quiet(briefed, monkeypatch):
    from app.features import day_brief
    _make()
    monkeypatch.setattr(S, "may_offer", lambda uid, now=None: False)
    with active_user_profile_context(A):
        assert lang.PHRASES["brief_pointer"]["ar"] not in day_brief.call_block(day_brief.call_brief("userA"))


def test_two_yeses_at_the_same_moment_make_one(db, monkeypatch):
    from app.brain import tools
    row = _make()
    real, seen = tools.execute, []

    def slow(name, args, ctx):
        # The second yes comes while the first one's call is still running.
        if name != "suggestion_accept" and not seen:
            seen.append(S.answer(row["id"], "yes"))
        return real(name, args, ctx)

    monkeypatch.setattr(tools, "execute", slow)
    with active_user_profile_context(A):
        assert S.answer(row["id"], "yes")["ok"] and seen[0]["ok"]
        assert len(tasks.running()) == 1


def test_a_yes_whose_call_fails_leaves_the_offer_as_it_was(db, monkeypatch):
    from app.brain import tools
    row = _make()
    real = tools.execute
    monkeypatch.setattr(tools, "execute", lambda name, args, ctx: real(name, args, ctx)
                        if name == "suggestion_accept" else {"ok": False})
    with active_user_profile_context(A):
        before = S.get(row["id"])["status"]
        assert not S.answer(row["id"], "yes")["ok"] and S.get(row["id"])["status"] == before
