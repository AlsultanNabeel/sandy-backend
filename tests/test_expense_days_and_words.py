"""An expense told for another day is kept on it, by talk and by correction; a currency spelt wrong is
read or asked about, never taken for his own; and an amount that is none is not saved."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from test_currency import client_for, his  # noqa: F401
from brain_fakes import brain_db  # noqa: F401

from app.blocks import entries
from app.brain import currency, tools
from app.brain import when as W
from app.brain.ctx import TurnCtx
from app.features import money, users_store
from app.utils.time import USER_TZ

NOW = datetime(2026, 12, 23, 14, 0, tzinfo=USER_TZ)          # a Wednesday


def _run(name, message="", **args):
    return tools.execute(name, args, TurnCtx(user_id="userA", message=message))


def _spend(message, amount, code=None, text="المطعم", **more):
    return _run("remember", message, kind="expense", text=text,
                data={"amount": amount, **({"currency": code} if code else {})}, **more)


def _day(row_id):
    return W.aware_utc(entries.get(row_id)["at"]).astimezone(USER_TZ).date()


def _ago(n):
    return datetime.now(USER_TZ).date() - timedelta(days=n)


@pytest.mark.parametrize("text, want", [
    ("مبارح", "2026-12-22"), ("اول مبارح", "2026-12-21"), ("قبل 3 ايام", "2026-12-20"), ("قبل ٣ أيام", "2026-12-20"),
    ("قبل تلات ايام", "2026-12-20"), ("قبل يومين", "2026-12-21"), ("من اسبوع", "2026-12-16"), ("قبل اسبوعين", "2026-12-09"),
    ("3 days ago", "2026-12-20"), ("a week ago", "2026-12-16"), ("yesterday", "2026-12-22"), ("الاثنين", "2026-12-21"),
    ("الخميس", "2026-12-17"), ("الاربعا الماضي", "2026-12-16"), ("last monday", "2026-12-21"), ("يوم 20", "2026-12-20"),
    ("يوم 28", "2026-11-28"), ("20/12", "2026-12-20"), ("30/12", "2025-12-30"), ("5 ديسمبر", "2026-12-05"),
    ("2026-12-19", "2026-12-19"), ("اليوم", "2026-12-23"), ("today", "2026-12-23"),
    ("بكرا", None), ("2026-12-24", None), ("الخميس الجاي", None), ("شي يوم", None), ("قبل يومين من العيد", None)])
def test_the_day_something_was_on_is_never_ahead(text, want):
    assert W.past_day(text, NOW) == (date.fromisoformat(want) if want else None)


@pytest.mark.parametrize("line, want", [
    ("مبارح دفعت خمسين عالمطعم", 1), ("دفعت خمسين قبل 3 ايام", 3), ("دفعت خمسين عالمطعم", None),
    ("مبارح 50 واليوم 20", None), ("مبارح 50 واول مبارح 30", None), ("الخميس بدي ادفع", None)])
def test_a_line_of_one_past_day_tells_it(line, want):
    assert W.day_told(line, NOW) == (NOW.date() - timedelta(days=want) if want else None)


HIS = ("صرفت على مشروع ساندي 7 دولار سيرفر، و250 جنيه قطع إلكترونية، ومبارح 120 شيكل مواصلات للحاضنة. "
       "قديش صرفت على المشروع هالشهر؟")


@pytest.mark.parametrize("line, days", [
    (HIS, {7: None, 250: None, 120: 1}),
    ("مبارح 120 شيكل مواصلات، واليوم 7 دولار سيرفر و250 جنيه قطع", {120: 1, 7: None, 250: None}),
    ("مبارح دفعت 50 عالمطعم و20 تكسي", {50: 1, 20: 1}),
    ("دفعت 50 عالمطعم و20 تكسي مبارح", {50: 1, 20: 1}),
    ("دفعت ٥٠ عالمطعم مبارح، و٢٠ تكسي", {50: 1, 20: None}),
    ("مبارح 50 مطعم واول مبارح 30 تكسي واليوم 10 قهوة", {50: 1, 30: 2, 10: None}),
    ("اليوم 10 قهوة ومبارح 1,250 موبايل", {10: None, 1250: 1}),
    ("قبل 3 ايام 40 بنزين و3 قهوة، ومبارح 15 خبز", {40: 3, 3: 3, 15: 1}),
    ("I paid 7 dollars for the server, and yesterday 120 for the bus", {7: None, 120: 1}),
    ("صرفت 7 دولار سيرفر و250 جنيه قطع ومبارح 120 شيكل مواصلات", {7: None, 250: None, 120: 1}),
    ("دفعت 50 مبارح", {50: 1}), ("دفعت 50 عالمطعم", {50: None}), ("مبارح دفعت خمسين عالمطعم", {50: 1})])
def test_a_day_goes_with_what_it_was_said_for(line, days):
    """27 Dec: «ومبارح» of the last of three put all three on yesterday, at its rate."""
    for amount, want in days.items():
        assert W.day_of_thing(line, "", amount, NOW) == (NOW.date() - timedelta(days=want) if want else None), amount


def test_a_thing_whose_sum_is_not_in_the_line_is_found_by_its_words():
    assert W.day_of_thing(HIS, "مواصلات للحاضنة", None, NOW) == date(2026, 12, 22)
    assert W.day_of_thing(HIS, "قطع إلكترونية", None, NOW) is None
    assert W.day_of_thing(HIS, "شي تاني", 999, NOW) is None
    spoken = "صرفت سبعة دولار سيرفر، ومبارح مية وعشرين شيكل مواصلات"
    assert W.day_of_thing(spoken, "سيرفر", 7, NOW) is None
    after = "صرفت سبعة دولار سيرفر مبارح، وعشرين شيكل تكسي"
    assert W.day_of_thing(after, "سيرفر", 7, NOW) == date(2026, 12, 22)
    assert W.day_of_thing(after, "تكسي", 20, NOW) is None
    assert W.day_of_thing(spoken, "مواصلات", 120, NOW) == date(2026, 12, 22)


def test_three_expenses_of_two_days_each_at_its_own_rate(his):  # noqa: F811
    his.rates[("USD", "ILS", _ago(0))], his.rates[("USD", "ILS", _ago(1))] = 3.5, 3.0
    line = "صرفت 7 دولار سيرفر، و20 دولار قطع، ومبارح 10 دولار مواصلات"
    out = [_spend(line, n, "USD", text=t) for n, t in ((7, "سيرفر"), (20, "قطع"), (10, "مواصلات"))]
    assert [_day(o["id"]) for o in out] == [_ago(0), _ago(0), _ago(1)]
    assert [entries.get(o["id"])["data"]["amount"] for o in out] == [24.5, 70, 30]


def test_an_expense_of_yesterday_is_kept_on_yesterday(his):  # noqa: F811
    named = _spend("مبارح دفعت خمسين عالمطعم", 50, day="مبارح")
    left_out = _spend("مبارح دفعت خمسين عالمطعم", 50)
    for out in (named, left_out):
        assert out["ok"] and _day(out["id"]) == _ago(1) and "(مبارح)" in out["reply"]
    today = _spend("دفعت عشرين عالقهوة", 20)
    assert _day(today["id"]) == _ago(0) and "(" not in today["reply"]
    assert not _spend("دفعت عشرين", 20, day="بكرا")["ok"]


def test_an_expense_of_another_day_is_at_that_days_rate(his):  # noqa: F811
    his.rates[("USD", "ILS", _ago(3))], his.rates[("USD", "ILS", _ago(5))] = 3.5, 3.0
    out = _spend("قبل 3 ايام دفعت 20 دولار", 20, "USD", day="قبل 3 ايام")
    assert entries.get(out["id"])["data"]["amount"] == 70
    moved = _run("log_update", "لا كان قبل 5 ايام", id=out["id"], day="قبل 5 ايام")
    assert moved["ok"] and _day(out["id"]) == _ago(5)
    assert entries.get(out["id"])["data"]["amount"] == 60 and entries.get(out["id"])["data"]["paid"] == 20


def test_a_correction_moves_an_expense_to_its_day_and_keeps_the_rest(his):  # noqa: F811
    out = _spend("دفعت 55 عالمطعم", 55)
    moved = _run("log_update", "المطعم كان مبارح", match_text="المطعم", day="مبارح")
    row = entries.get(out["id"])
    assert moved["ok"] and "مبارح" in moved["reply"] and _day(out["id"]) == _ago(1)
    assert row["text"] == "المطعم" and row["data"]["amount"] == 55
    assert not _run("log_update", "", id=out["id"], day="بكرا")["ok"] and _day(out["id"]) == _ago(1)


@pytest.mark.parametrize("words, code", [
    ("صرفتت ٧ دولر ع قهوه", "USD"), ("دفعت 20 دلار تكسي", "USD"), ("20 يرو", "EUR"), ("خمسين دنار", "JOD"),
    ("20 dolar taxi", "USD"), ("50 شكل", "ILS"), ("ليرتين", "TRY"), ("5 جني", "EGP"), ("20دولار", "USD"),
    ("عشرين دولارات", "USD"), ("7 dollers", "USD")])
def test_a_currency_spelt_wrong_is_still_the_one_he_named(words, code):
    assert currency.named(code, words)
    assert code in currency._beside_a_number(words)


@pytest.mark.parametrize("words", [
    "عشرين على قهوة", "قهوة تركي بعشرين", "3 ليالي بفندق ب 200", "20 عند الدوار", "خمسين بجنين", "10 دقايق وصرفت 20",
    "2 dinners for 50", "20 for the pool", "شكله غالي دفعت 20"])
def test_a_word_that_is_no_currency_stops_nothing(words):
    assert currency._beside_a_number(words) == {}


def test_a_misspelt_currency_is_saved_in_it_and_never_as_his_own(his):  # noqa: F811
    his.rates[("USD", "ILS")] = 3.6
    out = _spend("صرفتت ٧ دولر ع قهوه", 7, "USD")
    assert entries.get(out["id"])["data"]["paid_currency"] == "USD"
    # Left out of the call: she is told of it, and nothing is saved in shekels.
    stopped = _spend("دفعت 20 دولر تكسي", 20)
    assert not stopped["ok"] and "USD" in stopped["error"] and "عملة" in stopped["reply"]
    assert len(entries.list_entries("expense")) == 1
    assert _spend("دفعت 20 دولر تكسي", 20, "ILS")["ok"]     # this amount was in his own
    assert _run("log_update", "لا 30 دولر", id=out["id"], amount=30, data={"currency": "USD"})["ok"]
    assert entries.get(out["id"])["data"]["paid"] == 30


def test_a_currency_the_code_could_not_read_is_not_passed_over_in_silence(his):  # noqa: F811
    out = _spend("دفعت 20 قطعة خضرا", 20, "USD")
    assert "USD" in out["check"] and entries.get(out["id"])["data"]["currency"] == "ILS"
    assert "check" not in _spend("دفعت 20", 20, "ILS")


@pytest.mark.parametrize("amount", [0, -20, 1e15, float("inf"), "عشرين", True])
def test_an_amount_that_is_none_is_not_saved(his, client_for, amount):  # noqa: F811
    out = _spend("دفعت على قهوة", amount)
    assert not out["ok"] and "قديش" in out["reply"] and entries.list_entries("expense") == []
    eid = _spend("دفعت 20", 20)["id"]
    assert not _run("log_update", "", id=eid, amount=amount)["ok"] and entries.get(eid)["data"]["amount"] == 20


def test_the_app_saves_no_such_amount_either(his, client_for):  # noqa: F811
    api = client_for("userA")
    for raw in ("0", "-20", "1e15", "1e400"):
        body = '{"kind": "expense", "text": "x", "data": {"amount": %s}}' % raw
        assert api.post("/api/entries", data=body, content_type="application/json").status_code == 400
    assert api.post("/api/budget", data='{"amount": 1e400}', content_type="application/json").status_code == 400
    assert api.post("/api/budget", json={"amount": 0}).status_code == 200
    eid = api.post("/api/entries", json={"kind": "expense", "text": "x", "data": {"amount": 5}}).get_json()["id"]
    assert api.patch(f"/api/entries/{eid}", json={"data": {"amount": -5}}).status_code == 400


def test_a_currency_with_no_rate_does_not_hold_up_the_others(his):  # noqa: F811
    old = datetime.now(timezone.utc) - timedelta(days=1)
    entries.add("expense", "غدا", {"paid": 5, "paid_currency": "JOD"}, at=old)
    for i in range(4):
        entries.add("expense", f"s{i}", {"paid": 1000, "paid_currency": "SYP"})
    his.rates[("JOD", "ILS")] = 5
    assert money.settle("userA") == 1
    assert [r["data"]["amount"] for r in entries.list_entries("expense") if r["text"] == "غدا"] == [25]


def test_the_currency_of_one_he_valued_himself_is_of_what_he_paid(his):  # noqa: F811
    his.rates[("USD", "ILS")], his.rates[("JOD", "ILS")] = 3.6, 5
    eid = _spend("دفعت 30 دولار", 30, "USD")["id"]
    out = _run("log_update", "طلعت علي 110 شيكل", id=eid, amount=110, data={"currency": "ILS"})
    assert "سعر يومها" not in out["reply"] and "١١٠" in out["reply"]
    _run("log_update", "بالدينار مش دولار", id=eid, data={"currency": "JOD"})
    data = entries.get(eid)["data"]
    assert (data["paid"], data["paid_currency"], data["amount"]) == (30, "JOD", 150)


def test_once_he_answered_a_guess_is_not_taken_for_his_word(his, no_currency):  # noqa: F811
    _spend("صرفت 20 على قهوة", 20)
    assert _spend("شيكل", 20, "ILS")["ok"] and users_store.get_currency("userA") == "ILS"
    out = _spend("اشتريت شاورما بعشرين", 20, "EGP")
    assert entries.get(out["id"])["data"] == {"amount": 20, "currency": "ILS"}


def test_an_emptied_text_changes_nothing(his):  # noqa: F811
    eid = _spend("دفعت 20", 20)["id"]
    assert not _run("log_update", "", id=eid, text=" ")["ok"] and entries.get(eid)["text"] == "المطعم"
