"""Working a page out (`board_view.resolve`, `board_view.stamp`): every number is the table's own
(`table_query.select`, as `table_query` gives it), a table is read once for all its pieces, a piece
whose field went fails alone, a task's piece shows his last result opened, and the stamp moves
only when what the page reads does (the ETag, 304 with no row read)."""
from __future__ import annotations

import json
import os

import pytest
from board_fixtures import FLAGS, HERE, NAMES, build, load
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import board_view, boards, table_query, tables
from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    return brain_db


def _data(board):
    return {d["id"]: d for d in board_view.resolve(board, "userA")}


def _normal(value):
    """The page as the app gets it, with what changes run to run (ids, times, stamps) blanked."""
    if isinstance(value, dict):
        return {k: ("<id>" if k in ("id", "stamp") and isinstance(v, str) and len(v) >= 20 else
                    "<at>" if k in ("at", "updated_at") else _normal(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_normal(v) for v in value]
    return value


@pytest.mark.parametrize("name", NAMES)
def test_the_ten_boards_are_valid_and_resolve(on, name):
    from app.api.boards_api import shown
    with active_user_profile_context(A), lang.using("ar"):
        board = build(name)
        data = _data(board)
        broken = set(load(name).get("broken") or [])
        for pid, d in data.items():
            assert ("error" in d) == (pid in broken), (name, pid, d)
        page = shown(board, "userA")
    target = HERE / "app" / f"{name}.json"
    if os.getenv("SANDY_WRITE_BOARD_FIXTURES") == "1":
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(_normal(page), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    kept = json.loads(target.read_text(encoding="utf-8"))
    # The app's copy has the same pieces of the same kinds, and the same keys in each.
    assert [(p["id"], p["type"], sorted(p)) for p in kept["pieces"]] == \
        [(p["id"], p["type"], sorted(p)) for p in _normal(page)["pieces"]]


def test_each_piece_gives_the_same_numbers_as_table_query(on):
    with active_user_profile_context(A), lang.using("ar"):
        board = build("01_stock")
        data = _data(board)
        ask = lambda **a: tools.execute("table_query", {"table": "المخزون", **a}, TurnCtx(user_id="userA"))  # noqa: E731
        total = ask(aggregate={"op": "sum", "field": "الكمية"})
        assert data["p1"]["data"]["value"] == total["value"] == 16
        assert data["p1"]["data"]["alert"] is False
        low = ask(where=[{"field": "الكمية", "op": "lte", "than_field": "الحد الأدنى"}])
        assert [i["title"] for i in data["p3"]["data"]["items"]] == [r["text"] for r in low["rows"]] == ["حبشي", "كولومبي"]
        groups = ask(aggregate={"op": "sum", "field": "الكمية", "group_by": "الصنف"})
        assert [(p["x"], p["y"]) for p in data["p4"]["data"]["points"]] == [(g["key"], g["value"]) for g in groups["groups"]]
        rows = data["p2"]["data"]
        assert [r["text"] for r in rows["rows"]] == ["برازيلي", "حبشي", "كولومبي"]
        assert rows["columns"][0]["name"] == "الصنف" and rows["count"] == 3


def test_a_table_is_read_once_for_all_its_pieces(on, monkeypatch):
    with active_user_profile_context(A):
        board = build("01_stock")
        reads = []
        real = table_query._read_all
        monkeypatch.setattr(table_query, "_read_all", lambda t: reads.append(t["id"]) or real(t))
        board_view.resolve(board, "userA")
    assert len(reads) == 1


def test_a_dropped_field_fails_its_piece_and_the_rest_draw(on):
    for language, said in (("ar", "«السعر» انشال"), ("en", "was removed")):
        with active_user_profile_context(A), lang.using(language):
            board = boards.find("الأسعار") if boards.all_boards() else build("10_dropped_field")
            data = _data(board)
        assert data["p1"]["error"]["code"] == "piece_gone"
        assert said.replace("«السعر» انشال", "الحقل «السعر» انشال") in data["p1"]["error"]["message"] or \
            said in data["p1"]["error"]["message"]
        assert data["p2"]["data"]["value"] == 16


def test_a_task_piece_shows_his_last_result_opened(on):
    with active_user_profile_context(A):
        board = build("04_task_results")
        data = _data(board)
    assert data["p3"]["data"]["text"] == "مشروعين جداد"
    items = data["p2"]["data"]["items"]
    assert items[0] == {"title": "تصميم شعار لمطعم", "at": items[0]["at"], "url": "https://mostaql.com/p/1"}
    assert items[-1]["title"] == "مستقل" and items[-1]["detail"] == "ولا جديد مهم"


def test_the_stamp_moves_on_a_row_write_and_a_task_result_and_not_otherwise(on):
    from app import notify
    with active_user_profile_context(A):
        stock = build("01_stock")
        first = board_view.stamp(stock, "userA", "ar")
        assert board_view.stamp(stock, "userA", "ar") == first
        tables.create("غيره", [{"name": "x", "type": "text"}])          # another table
        assert board_view.stamp(stock, "userA", "ar") == first
        t = tables.find("المخزون")
        row = table_query.select(t, {})["rows"][0]
        tables.update_rows(t, [row["id"]], add_values=[{"field": "الكمية", "value": 10}])
        moved = board_view.stamp(stock, "userA", "ar")
        assert moved != first
        assert board_view.stamp(stock, "userA", "en") != moved            # the words are in his language
        board = build("04_task_results")
        before = board_view.stamp(board, "userA", "ar")
        notify.deliver(board["sources"][0]["task"], "مستقل", "جديد", "ar")
        assert board_view.stamp(board, "userA", "ar") != before


@pytest.mark.parametrize("name", ["01_stock", "05_spending"])
def test_the_stamp_moves_at_his_midnight(on, monkeypatch, name):
    """«This month» reads other rows once his day changes; by London's the page stayed on
    yesterday's numbers for hours."""
    from datetime import datetime, timezone
    at = [datetime(2026, 12, 31, 21, 30, tzinfo=timezone.utc)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at[0].astimezone(tz)
    monkeypatch.setattr(board_view, "datetime", Clock)
    with active_user_profile_context(A):
        board = build(name)
        before = board_view.stamp(board, "userA", "ar")
        at[0] = at[0].replace(hour=22, minute=30)
        assert board_view.stamp(board, "userA", "ar") != before


def test_an_unchanged_stamp_answers_304_reading_no_row(on, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    c = create_app(mongo_db=on).test_client()
    with active_user_profile_context(A):
        board = build("01_stock")
    h = {"Authorization": f"Bearer {make_token('user', user_id='userA')}", "X-Lang": "ar"}
    first = c.get(f"/api/boards/{board['id']}", headers=h)
    assert first.status_code == 200 and first.headers["ETag"]
    monkeypatch.setattr(table_query, "_read_all", lambda t: pytest.fail("a row was read"))
    again = c.get(f"/api/boards/{board['id']}", headers={**h, "If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304 and not again.data
