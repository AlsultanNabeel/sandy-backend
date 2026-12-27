"""Many rows of a table changed or deleted at once: a handful of trips, not seven a row (B6-02)."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from round_trips import slow_db

from app.blocks import _base, changes, events, table_query, tables, table_fields
from app.utils.user_profiles import active_user_profile_context

FIELDS = [{"name": "Item", "type": "text"}, {"name": "Amount", "type": "number"}]


@pytest.fixture
def table(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        t = tables.create("Spending", FIELDS)
        for start in range(0, 120, 40):
            tables.add_rows(t, [[{"field": "Item", "value": f"thing {n}"}, {"field": "Amount", "value": n}]
                                for n in range(start, start + 40)])
        yield tables.find("Spending")


def _ids(t):
    return [r["id"] for r in table_query.select(t, {})["rows"]]


def _calls(monkeypatch, run):
    with slow_db(monkeypatch) as trips:
        monkeypatch.setattr("round_trips.time.sleep", lambda s: None)
        trips.on = True
        run()
        trips.on = False
    return len(trips.calls)


def test_the_trips_do_not_grow_with_the_rows(table, monkeypatch):
    ids = _ids(table)
    assert len(ids) == 120
    few = _calls(monkeypatch, lambda: tables.update_rows(table, ids[:3], add_values=[{"field": "Amount", "value": 1}]))
    many = _calls(monkeypatch, lambda: tables.update_rows(table, ids, add_values=[{"field": "Amount", "value": 1}]))
    assert many == few < 20
    assert _calls(monkeypatch, lambda: tables.delete_rows(table, ids)) < 20


def test_a_bulk_edit_is_logged_counted_and_undone_as_one_by_one_was(table):
    ids = _ids(table)
    before = {i: tables.row(table, i)["values"] for i in ids}
    rev, seq = tables.find("Spending")["rev"], max(e["seq"] for e in events.since(0))
    with changes.recording("t1"):
        after = tables.update_rows(table, ids, set_values=[{"field": "Item", "value": "same"}],
                                   add_values=[{"field": "Amount", "value": 5}])
    assert [r["id"] for r in after] == ids and {r["text"] for r in after} == {"same"}
    told = events.since(seq)
    assert [e["row"] for e in told] == ids and {e["op"] for e in told} == {"edited"}
    assert [e["seq"] for e in told] == list(range(seq + 1, seq + 121))
    assert tables.find("Spending")["rev"] == rev + 120
    assert changes.undo(changes.of_turn("t1")) == 120
    assert {i: tables.row(table, i)["values"] for i in ids} == before
    assert tables.row(table, ids[0])["text"] != "same"


def test_a_bulk_delete_empties_the_count_and_comes_back(table):
    ids = _ids(table)
    with changes.recording("t2"), _base.journal() as journal:
        assert len(tables.delete_rows(table, ids + ["not there"])) == 120
        assert len(journal) == 120
    assert tables.find("Spending")["rows"] == 0 and _ids(table) == []
    assert changes.undo(changes.of_turn("t2")) == 120
    assert tables.find("Spending")["rows"] == 120 and sorted(_ids(table)) == sorted(ids)


def test_another_accounts_rows_are_not_touched(table):
    ids = _ids(table)
    with active_user_profile_context({**A, "chat_id": "userB"}):
        with pytest.raises(table_fields.TableError):
            tables.update_rows(table, ids, set_values=[{"field": "Item", "value": "x"}])
        assert tables.delete_rows(table, ids) == []
    assert len(_ids(table)) == 120
