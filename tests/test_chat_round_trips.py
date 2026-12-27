"""A chat turn waits on as few database round trips in a row as it can (`round_trips`).

On 20 Dec 2026 a «مرحبا» took eight seconds of which the model was two: the rest was some
twenty reads and writes one after another, each a quarter of a second away. Reads that need
nothing of one another go together; these tests pin how many trips each part waits on, so a
read added later in a row is caught here and not by a slower reply.
"""
from __future__ import annotations

import json

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from round_trips import in_a_row, slow_db

from app.blocks import items
from app.brain import context, context_memory
from app.features import people_store, users_store
from app.utils import request_cache
from app.utils.user_profiles import active_user_profile_context

_EVERY_SWITCH = ("boards brief browser chat_parts jobs listen people radio routines rules scenes "
                 "skills tables tasks idle_life").split()


@pytest.fixture
def every_switch(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({n: "all" for n in _EVERY_SWITCH}))


def test_the_prompt_waits_on_four_trips_at_most(brain_db, every_switch, monkeypatch):  # noqa: F811
    message = "شو بدي أحكي مع أحمد بكرة"
    with active_user_profile_context(A):
        items.add("tasks", "اشتري خبز")
        items.add("habits", "مشي نص ساعة")
        people_store.note("أحمد", relation="صاحبي")
        # As a chat request: his account row was read at sign-in and is kept for the request.
        with request_cache.scope(), slow_db(monkeypatch) as trips, \
                context_memory.lookup_ahead(message, "userA"):
            users_store.get_user("userA")
            # Every read of the prompt: the results, the steady blocks, what is open now
            # (the habits' progress among it), his memory and the person he named.
            built = []
            waited = in_a_row(trips, lambda: built.append(
                context.build_system("userA", message, [], thread_id="userA")))
    steady, changing = built[0]
    for wanted in ("اشتري خبز", "أحمد", "التزامه بالعادات"):
        assert wanted in changing, wanted
    # The steady blocks, then what is open now: its batch, then the habits' check-ins (the
    # progress reads its habits first). Everything else goes beside them. Ten before.
    assert waited < 4.5, (waited, trips.calls)


def test_metering_a_message_waits_on_one_trip(brain_db, monkeypatch):  # noqa: F811
    from app.features import usage_store
    with slow_db(monkeypatch) as trips:
        waited = in_a_row(trips, lambda: usage_store.check_and_record(
            "userA", daily_limit=40, per_min_limit=12))
    assert waited < 1.5, (waited, trips.calls)
    assert brain_db["sandy_usage_rl"].find_one()["count"] == 1
    assert brain_db["sandy_usage_daily"].find_one()["count"] == 1


def test_trips_in_a_row_are_counted_from_the_trips_not_the_clock(brain_db, monkeypatch):  # noqa: F811
    # The block's own work between its trips is no trip: a loaded machine (four test processes,
    # with coverage) made a recall that waits on one trip read as three and a half.
    import time

    from round_trips import LATENCY, Trips
    one = brain_db["sandy_entries"]
    with slow_db(monkeypatch) as trips:
        assert in_a_row(trips, lambda: (time.sleep(3 * LATENCY), one.find_one({}))) == 1
        assert in_a_row(trips, lambda: (one.find_one({}), one.find_one({}))) == 2
        # Work an earlier test left running is not the block's: its reads are not counted.
        import threading
        go, left_over = threading.Event(), threading.Thread(
            target=lambda: (go.wait(5), one.find_one({}), one.find_one({})))
        left_over.start()
        assert in_a_row(trips, lambda: (go.set(), time.sleep(3 * LATENCY), one.find_one({}))) == 1
        left_over.join()
    # Waits that overlap are side by side, one; each begun after the last ended is one more.
    waits = Trips()
    for began, ended in ((0.0, 1.0), (0.5, 1.5), (1.6, 2.6), (1.7, 2.7), (2.8, 3.8)):
        waits.waited(began, ended)
    assert waits.in_a_row() == 3


def test_a_message_over_the_minute_is_not_counted_for_the_day(brain_db):  # noqa: F811
    # The minute's window and the day's count go together now; a message the minute refuses
    # is still not one of the day's, as when the day was counted only after the minute passed.
    from app.features import usage_store
    for _ in range(3):
        usage_store.check_and_record("userA", daily_limit=40, per_min_limit=2)
    assert usage_store.check_and_record("userA", daily_limit=40, per_min_limit=2) == "rate_limited"
    assert brain_db["sandy_usage_daily"].find_one()["count"] == 2


def test_the_turns_steps_wait_on_no_read_of_the_stop(brain_db, monkeypatch):  # noqa: F811
    import time

    from brain_fakes import ScriptedModel, call, text_reply, tools_reply

    from app.brain import loop
    with slow_db(monkeypatch) as trips:
        model = ScriptedModel(tools_reply(call("recall", query="x"), call("weather", cid="c2")),
                              text_reply("خلص"))
        seen = []

        def timed(messages, tools, on_text=None):
            seen.append(time.perf_counter())
            trips.on = True  # from the first model call to the last: the steps between them
            return model(messages, tools, on_text=on_text)
        monkeypatch.setattr("app.brain.tools.execute", lambda name, args, ctx: {"ok": True})
        with active_user_profile_context(A), trips.measured():
            loop.run_turn("دوري", user_id="userA", chat_id="userA",
                          pending_state=None, complete=timed)
    # Two tools and a second model step: before, a read of the stop before each of the three.
    assert trips.in_a_row(seen[0], seen[1]) == 0, [c for c in trips.calls if c[0] == "turn_stops"]


def test_a_stop_another_worker_took_is_seen_within_a_poll(brain_db, monkeypatch):  # noqa: F811
    import time
    from datetime import datetime, timezone

    from brain_fakes import ScriptedModel, call, text_reply, tools_reply

    from app.brain import loop, stops
    monkeypatch.setattr(stops, "POLL_S", 0.05)
    scripted = ScriptedModel(tools_reply(call("list_add", list="shopping", text="حليب")),
                             text_reply("خلص"))

    def model(messages, tools, on_text=None):
        # Another worker took the stop: it is in the database only, not in this one's memory.
        brain_db["turn_stops"].replace_one(
            {"_id": "userA:userA"}, {"partial": "كنت", "at": datetime.now(timezone.utc)}, upsert=True)
        time.sleep(0.3)  # the model writes for a while after it
        return scripted(messages, tools, on_text=on_text)
    with active_user_profile_context(A):
        loop.run_turn("ضيفي حليب", user_id="userA", chat_id="userA",
                      pending_state=None, complete=model)
        assert items.list_items("shopping") == []


def test_recall_reads_the_log_the_lists_and_the_reminders_at_once(brain_db, monkeypatch):  # noqa: F811
    from app.blocks import entries
    from app.brain import tools_recall
    from app.brain.ctx import TurnCtx
    with active_user_profile_context(A):
        entries.add("expense", "غدا", {"amount": 40, "category": "food"})
        items.add("shopping", "حليب")
        with request_cache.scope(), slow_db(monkeypatch) as trips:
            users_store.get_user("userA")  # read at sign-in, kept for the request
            out = []
            # Every kind of his log, his lists, his reminders and the period's spending.
            waited = in_a_row(trips, lambda: out.append(tools_recall.recall(
                {"query": "غدا", "period": "this_month"}, TurnCtx(user_id="userA"))))
    assert out[0]["ok"] and out[0]["spending"]["total"] == 40
    # Before, one after another: a read for each kind of log, then the lists, the reminders
    # and the spending, ten in a row (20 Dec 2026).
    assert waited < 1.5, (waited, trips.calls)
