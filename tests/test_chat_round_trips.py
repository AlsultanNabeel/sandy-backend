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
from app.brain import context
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
                context.lookup_ahead(message, "userA"):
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


def test_a_message_over_the_minute_is_not_counted_for_the_day(brain_db):  # noqa: F811
    # The minute's window and the day's count go together now; a message the minute refuses
    # is still not one of the day's, as when the day was counted only after the minute passed.
    from app.features import usage_store
    for _ in range(3):
        usage_store.check_and_record("userA", daily_limit=40, per_min_limit=2)
    assert usage_store.check_and_record("userA", daily_limit=40, per_min_limit=2) == "rate_limited"
    assert brain_db["sandy_usage_daily"].find_one()["count"] == 2
