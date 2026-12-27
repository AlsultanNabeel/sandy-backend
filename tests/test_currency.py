"""Every expense has a currency (`features/money`, `brain/currency`): his own is asked for before
the first is saved and kept until he changes it; one paid in another keeps both, at its day's rate,
and with no rate to be had it waits for one, never guessed."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import partial
from types import SimpleNamespace

import pytest
from accounts import agreed
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import entries
from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import money, rates, users_store
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def his(brain_db, monkeypatch):  # noqa: F811
    """His account, with the day's rates in `his.rates` and the background work done on the spot."""
    state = SimpleNamespace(db=brain_db, rates={}, asked=[])

    def rate(base, quote, day):
        state.asked.append((base, quote, day))
        return state.rates.get((base, quote, day), state.rates.get((base, quote)))

    monkeypatch.setattr(rates, "rate", rate)
    monkeypatch.setattr(money, "submit_background", lambda fn, *a, **k: fn(*a))
    monkeypatch.setattr(money, "_settled", {})
    monkeypatch.setattr("app.brain.currency._asked", {})
    monkeypatch.setattr("app.brain.tools_blocks.categorize_later", lambda *a: None)
    for u in ("userA", "userB"):
        brain_db["sandy_users"].insert_one(agreed(_id=u))
    with active_user_profile_context(A):
        yield state


@pytest.fixture
def client_for():
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    http = create_app().test_client()

    def client(uid):
        headers = {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}
        return SimpleNamespace(**{verb: partial(getattr(http, verb), headers=headers)
                                  for verb in ("get", "post", "patch")})
    return client


def _say(message, tool="remember", *, heard="", **args):
    return tools.execute(tool, args, TurnCtx(user_id="userA", message=message, heard=heard))


def _spent(message, amount, currency=None, **more):
    data = {"amount": amount, **({"currency": currency} if currency else {})}
    return _say(message, kind="expense", text="قهوة", data=data, **more)


def _data():
    return [r["data"] for r in entries.list_entries("expense")]


def test_the_first_expense_waits_for_his_currency_and_keeps_it(his, no_currency):
    out = _spent("صرفت 20 على قهوة", 20, "ILS")        # the model's own guess
    assert out["needs"] == "his_currency" and "عملة" in out["reply"] and _data() == []
    out = _spent("شيكل", 20, "ILS")
    assert out["ok"] and _data() == [{"amount": 20, "currency": "ILS"}]
    assert users_store.get_currency("userA") == "ILS" and "سافرت" in out["reply"]
    # Once: neither the question nor the word about travelling comes back.
    out = _spent("وعشرة على مي", 10)
    assert out["ok"] and "سافرت" not in out["reply"] and "١٠ شيكل" in out["reply"]


def test_his_answer_misspelt_or_said_in_the_call_is_still_his_answer(his, no_currency):
    _spent("صرفت 20 على قهوة", 20)
    assert _spent("شيكيل", 20, "ILS")["ok"]
    assert _spent("", 5, "USD", heard="دفعت خمسة دولار")["ok"]
    assert {"paid": 5, "paid_currency": "USD"} in _data()


def test_another_expense_in_place_of_an_answer_is_no_answer(his, no_currency):
    _spent("صرفت 20 على قهوة", 20)
    assert _spent("و 30 على غدا", 30, "ILS")["needs"] == "his_currency" and _data() == []


@pytest.mark.parametrize("words, code, yes", [
    ("دفعت ٢٠ بالشيكل", "ILS", True), ("٢٠ شواكل", "ILS", True), ("20₪", "ILS", True), ("عشرين جنيه", "EGP", True),
    ("بالمصري", "EGP", True), ("عشرين دينار", "JOD", True), ("20 bucks", "USD", True), ("$20", "USD", True),
    ("خمسين كرونة", "SEK", True), ("عشرين على قهوة", "ILS", False), ("عشرين دولار", "ILS", False)])
def test_a_currency_is_his_only_when_his_line_names_it(words, code, yes):
    from app.brain import currency
    assert currency.named(code, words) is yes


def test_an_expense_in_another_currency_is_kept_in_both(his):
    his.rates[("USD", "ILS")] = 3.6
    out = _spent("دفعت 20 دولار", 20, "USD")
    assert _data() == [{"paid": 20, "paid_currency": "USD", "amount": 72, "currency": "ILS", "rate": 3.6}]
    assert "٧٢ شيكل" in out["reply"] and "٢٠ دولار" in out["reply"]
    _spent("وثمانية شيكل", 8, "ILS")
    assert entries.stats(currency="ILS")["spent"] == 80


def test_the_model_can_set_no_value_or_rate_of_its_own(his):
    his.rates[("USD", "ILS")] = 3.6
    _say("دفعت 20 دولار", kind="expense", text="x",
         data={"amount": 20, "currency": "USD", "paid": 1, "paid_currency": "EUR", "rate": 9})
    assert _data()[0]["amount"] == 72 and _data()[0]["paid"] == 20


def test_with_no_rate_it_waits_outside_the_sums_and_is_filled_in_later(his):
    out = _spent("دفعت 20 دولار", 20, "USD")
    assert out["ok"] and "سعر التحويل" in out["reply"] and _data() == [{"paid": 20, "paid_currency": "USD"}]
    _spent("وثمانية", 8)
    told = _say("قديش صرفت", "summarize", period="month", focus="expense")
    assert "'waiting_for_a_rate': 1" in str(told) and "'total': 8" in str(told)
    his.rates[("USD", "ILS")] = 3.5
    assert money.settle("userA") == 1 and entries.stats(currency="ILS")["spent"] == 78


def test_a_new_currency_turns_every_expense_over_at_its_own_day(his):
    days = [date(2026, 11, 3), date(2026, 12, 3)]
    for i, day in enumerate(days):
        at = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)
        entries.add("expense", f"e{i}", {"amount": 10, "currency": "ILS"}, at=at)
        his.rates[("ILS", "EGP", day)] = 14 + i
    his.rates[("USD", "ILS")], his.rates[("USD", "EGP")] = 3.6, 50
    _spent("دفعت 20 دولار", 20, "USD")
    entries.add("expense", "own word", {"amount": 75, "currency": "ILS", "paid": 20, "paid_currency": "USD"})
    his.rates[("ILS", "EGP")] = 16
    entries.add("expense", "old", {"amount": 595})
    users_store.set_budget("userA", 3000)
    out = _say("عملتي صارت الجنيه", "settings", action="set", currency="EGP")
    assert "جنيه" in out["reply"] and "٣٠٠٠" in out["reply"].replace("٬", "") and users_store.get_budget("userA") == 3000
    by = {r["text"]: r["data"] for r in entries.list_entries("expense")}
    assert by["e0"] == {"amount": 140, "currency": "EGP", "paid": 10, "paid_currency": "ILS", "rate": 14}
    assert by["e1"]["amount"] == 150 and by["e1"]["paid"] == 10
    assert (by["قهوة"]["amount"], by["قهوة"]["paid"], by["قهوة"]["paid_currency"]) == (1000, 20, "USD")
    assert (by["own word"]["amount"], by["own word"]["paid"]) == (1200, 20)
    # One that named no currency was in the one he had.
    assert (by["old"]["amount"], by["old"]["paid"], by["old"]["paid_currency"]) == (9520, 595, "ILS")
    # Back again: what was paid in it is what it was, to the cent.
    money.choose("userA", "ILS")
    by = {r["text"]: r["data"] for r in entries.list_entries("expense")}
    assert by["e0"] == by["e1"] == {"amount": 10, "currency": "ILS"} and by["قهوة"]["amount"] == 72


def test_what_he_corrects_while_a_rate_is_on_its_way_is_not_written_over(his):
    _spent("دفعت 20 دولار", 20, "USD")
    [row] = entries.list_entries("expense")
    entries.update(row["id"], data={"amount": 50, "currency": "ILS"})
    assert not entries.revalue(row["id"], row["data"], {"amount": 72, "currency": "ILS"}, money.FIELDS)
    assert _data() == [{"amount": 50, "currency": "ILS"}]


def test_another_users_expenses_are_never_turned_over(his):
    with active_user_profile_context(B):
        entries.add("expense", "his", {"amount": 10, "currency": "ILS"})
    his.rates[("ILS", "EGP")] = 14
    money.choose("userA", "EGP")
    with active_user_profile_context(B):
        assert _data() == [{"amount": 10, "currency": "ILS"}]


@pytest.mark.parametrize("message, args, now", [
    ("لا قصدي 30 دولار", {"amount": 30, "data": {"currency": "USD"}}, {"paid": 30, "amount": 108}),
    ("لا 30", {"amount": 30}, {"paid": 30, "amount": 108}),
    ("كانت بالشيكل", {"data": {"currency": "ILS"}}, {"amount": 20, "currency": "ILS"}),
    ("طلعت علي 75 شيكل", {"amount": 75, "data": {"currency": "ILS"}}, {"amount": 75, "paid": 20}),
    ("صنفيها أكل", {"data": {"category": "food"}}, {"amount": 72, "paid": 20, "category": "food"})])
def test_a_correction_is_of_what_he_paid(his, message, args, now):
    his.rates[("USD", "ILS")] = 3.6
    eid = _spent("دفعت 20 دولار", 20, "USD")["id"]
    out = _say(message, "log_update", id=eid, **args)
    assert out["ok"] and ("شيكل" in out["reply"]) == ("category" not in now)
    [data] = _data()
    assert {k: data.get(k) for k in now} == now


def test_an_old_expense_with_no_currency_stays_as_it_is_until_he_names_one(his):
    eid = entries.add("expense", "قديم", {"amount": 595})
    assert _say("لا 600", "log_update", id=eid, amount=600)["ok"] and _data() == [{"amount": 600}]
    assert _say("كانت بالشيكل", "log_update", id=eid, data={"currency": "ILS"})["ok"]
    assert _data() == [{"amount": 600, "currency": "ILS"}]


def test_a_rate_is_the_days_own_and_anything_else_is_none(monkeypatch):
    day = date(2026, 12, 20)
    body = {"date": "2026-12-18", "base": "EGP", "quote": "ILS", "rate": 0.0614}
    answers = SimpleNamespace(status=200, body=body, calls=0)

    def call(method, url, **kw):
        answers.calls += 1
        assert url == "https://api.frankfurter.dev/v2/rate/EGP/ILS" and kw["params"] == {"date": "2026-12-20"}
        return SimpleNamespace(status_code=answers.status, json=lambda: answers.body)

    monkeypatch.setattr(rates.http_read, "call", call)
    for bad in ({**body, "date": "2026-11-01"}, {**body, "quote": "USD"}, {**body, "rate": 0}, {}, []):
        answers.body = bad
        assert rates.rate("EGP", "ILS", day) is None
    answers.body, answers.status = body, 503
    assert rates.rate("EGP", "ILS", day) is None
    answers.status, before = 200, answers.calls
    assert rates.rate("EGP", "ILS", day) == rates.rate("EGP", "ILS", day) == 0.0614
    assert answers.calls == before + 1 and rates.rate("ILS", "ILS", day) == 1


def test_the_app_logs_and_corrects_an_expense_by_the_same_rules(his, no_currency, client_for, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    app = client_for("userA")

    def log(**data):
        return app.post("/api/entries", json={"kind": "expense", "text": "تكسي", "data": data})

    refused = log(amount=20)
    assert refused.status_code == 400 and refused.get_json()["error"] == "currency_needed" and _data() == []
    assert log(amount=20, currency="ils").status_code == 400
    assert log(amount=20, currency="ILS").status_code == 200 and users_store.get_currency("userA") == "ILS"
    his.rates[("USD", "ILS")] = 3.6
    row = log(amount=10, currency="USD", paid=1, rate=9).get_json()["item"]
    assert row["data"] == {"paid": 10, "paid_currency": "USD", "amount": 36, "currency": "ILS", "rate": 3.6}
    stats = app.get("/api/stats").get_json()
    assert (stats["spent"], stats["currency"]) == (56, "ILS")
    # A card the phone still holds as it was logged.
    done = app.patch(f"/api/entries/{row['id']}", json={"data": {"amount": 20, "currency": "USD"}})
    assert entries.get(row["id"])["data"]["amount"] == 72
    app.patch(f"/api/entries/{row['id']}", json={"data": row["data"]})
    # The amount he writes over on the card is his own word: what he paid stays, and no rate made it.
    done = app.patch(f"/api/entries/{row['id']}", json={"data": {**row["data"], "amount": 40}})
    assert done.status_code == 200
    kept = entries.get(row["id"])["data"]
    assert (kept["amount"], kept["paid"]) == (40, 10) and "rate" not in kept
    assert money.settle("userA") == 0


def test_a_boards_spending_leaves_out_what_is_in_another_currency(his):
    from app.blocks import board_view
    _spent("ثمانية", 8)
    entries.add("expense", "waiting", {"amount": 500, "currency": "EGP"})
    out = board_view._spending_data({"type": "stat", "source": {"period": "month"}})
    assert out["data"]["value"] == 8


def test_settling_is_not_repeated_on_every_question(his):
    _spent("دفعت 20 دولار", 20, "USD")
    money._settled.clear()
    his.asked.clear()
    money.settle_later("userA")
    money.settle_later("userA")
    assert len(his.asked) == 1
    assert timedelta(seconds=money._EVERY_S) == timedelta(minutes=10)
