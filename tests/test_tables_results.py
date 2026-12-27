"""Twenty cases with results known in advance (the phase's first condition): a table made with
the five types, rows added once and fifty at a time, set and add, a search by every operation,
the five sums and one split by a choice, and a sort with a limit. One `select` answers them all."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import table_query, tables, table_fields
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context

FIELDS = [{"name": "الاسم", "type": "text"}, {"name": "المبلغ", "type": "number"},
          {"name": "الموعد", "type": "date"},
          {"name": "الحالة", "type": "choice", "options": ["مفتوح", "مدفوع"]},
          {"name": "تقييم", "type": "rating"}, {"name": "الحد", "type": "number"}]


def _day(n: int) -> str:
    return (datetime.now(USER_TZ).date() + timedelta(days=n)).isoformat()


def _row(name, amount, due, status, stars, floor):
    return [{"field": "الاسم", "value": name}, {"field": "المبلغ", "value": amount},
            {"field": "الموعد", "value": due}, {"field": "الحالة", "value": status},
            {"field": "تقييم", "value": stars}, {"field": "الحد", "value": floor}]


def _names(found):
    return sorted(r["text"] for r in found["rows"])


def test_twenty_cases_give_their_known_results(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        # 1–3: five types, its naming field, and first rows with it.
        t = tables.create("الزبائن", FIELDS, key_field="الاسم", rows=[
            _row("مَحمود", "100", _day(0), "مفتوح", 5, 150), _row("سارة", 250, _day(1), "مدفوع", 4, 100)])
        assert [f["type"] for f in t["fields"]] == ["text", "number", "date", "choice", "rating", "number"]
        assert t["key_field"] == "f1" and t["rows"] == 2
        # 4–6: an add, the same row again, fifty at once.
        tables.add_rows(t, [_row("رامي", "٣٠٠", _day(5), "مفتوح", "⭐⭐", 300)])
        # The same one: its day and about its numbers (a row of another day or amount is a new one).
        assert tables.add_rows(t, [_row("رامي", 300, _day(5), "مفتوح", 1, 310)])["added"] == []
        many = tables.add_rows(t, [[{"field": "الاسم", "value": f"ز{n}"}] for n in range(50)])
        assert len(many["added"]) == 50 and tables.get(t["id"])["rows"] == 53
        # 7–8: set and add.
        sara = tables.by_text(t, "سارة")[0]
        tables.update_rows(t, [sara["id"]], set_values=[{"field": "الحالة", "value": "مفتوح"}])
        rami = tables.by_text(t, "رامي")[0]
        tables.update_rows(t, [rami["id"]], add_values=[{"field": "المبلغ", "value": "-50"}])
        assert tables.row(t, rami["id"])["values"]["f2"] == 250

        def q(**spec):
            return table_query.select(t, spec)

        # 9–14: every kind of search.
        assert _names(q(where=[{"field": "المبلغ", "op": "gt", "value": "200"}])) == ["رامي", "سارة"]
        assert _names(q(where=[{"field": "المبلغ", "op": "lte", "than_field": "الحد"}])) == ["رامي", "مَحمود"]
        # Another field named as the value is that field, not a word to compare with.
        assert _names(q(where=[{"field": "المبلغ", "op": "lte", "value": "الحد"}])) == ["رامي", "مَحمود"]
        assert _names(q(where=[{"field": "الموعد", "op": "between", "value": "today", "to": _day(2)}])) == [
            "سارة", "مَحمود"]
        assert _names(q(where=[{"field": "الاسم", "op": "contains", "value": "محمود"}])) == ["مَحمود"]
        assert _names(q(where=[{"field": "الحالة", "op": "in", "value": "مدفوع، مفتوح"},
                               {"field": "تقييم", "op": "gte", "value": 4}])) == ["سارة", "مَحمود"]
        assert q(where=[{"field": "المبلغ", "op": "empty"}])["count"] == 50
        # 15–19: sum, average, count, min, max, and split by a choice.
        open_ = [{"field": "الحالة", "op": "eq", "value": "مفتوح"}]
        assert q(where=open_, aggregate={"op": "sum", "field": "المبلغ"})["value"] == 600
        assert q(aggregate={"op": "avg", "field": "المبلغ"})["value"] == 200
        assert q(aggregate={"op": "count"})["value"] == 53
        assert q(aggregate={"op": "min", "field": "المبلغ"})["value"] == 100
        assert q(aggregate={"op": "max", "field": "الموعد"})["value"] == _day(5)
        split = q(aggregate={"op": "sum", "field": "المبلغ", "group_by": "تقييم"})["groups"]
        assert [(g["key"], g["value"]) for g in split[:3]] == [(2, 250), (4, 250), (5, 100)]
        # 20: a sort and a limit.
        top = q(where=[{"field": "المبلغ", "op": "not_empty"}], sort=[{"field": "المبلغ", "desc": True}],
                limit=2)
        assert [r["text"] for r in top["rows"]] == ["رامي", "سارة"] or [r["text"] for r in top["rows"]] == [
            "سارة", "رامي"]
        assert top["count"] == 3 and len(top["rows"]) == 2


def test_a_bad_query_is_refused_before_reading(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        t = tables.create("الزبائن", FIELDS)
        for spec in ({"where": [{"field": "السعر", "op": "eq", "value": 1}]},
                     {"where": [{"field": "المبلغ", "op": "like", "value": 1}]},
                     {"where": [{"field": "المبلغ", "op": "gt", "value": "كتير"}]},
                     {"aggregate": {"op": "sum", "field": "الاسم"}}):
            with pytest.raises(table_fields.TableError):
                table_query.clean_query(t, spec)
