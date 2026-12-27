"""His tables, the fourth block (`blocks/tables.py`): values are kept as their field's type or
refused with a sentence, a field's id never moves, every write moves the table's `rev`, and the
limits refuse before anything is written. In both languages where something is said."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app import config
from app.blocks import events, table_query, table_versions, tables, table_fields
from app.blocks.table_fields import TableError, clean_value
from app.brain import lang
from app.utils.user_profiles import active_user_profile_context

NUM = {"id": "f2", "name": "الكمية", "type": "number", "unit": "كيلو"}
STOCK = [{"name": "الصنف", "type": "text"}, {"name": "الكمية", "type": "number", "unit": "كيلو"},
         {"name": "الحد الأدنى", "type": "number"}, {"name": "آخر شرا", "type": "date"}]


@pytest.fixture
def mine(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        yield brain_db


def test_a_number_takes_arabic_digits_and_its_unit():
    assert clean_value(NUM, "١٢٫٥") == 12.5
    assert clean_value(NUM, "١٢٬٠٠٠") == 12000
    assert clean_value(NUM, "10 كيلو") == 10
    assert clean_value(NUM, 7) == 7
    with pytest.raises(TableError):
        clean_value(NUM, "10 لتر")
    # A field with no unit takes the number before his word for one («عشرة كيلو» said as «10 كيلو»).
    bare = {**NUM, "unit": ""}
    assert clean_value(bare, "10 كيلو") == 10 and clean_value(bare, "3 bags") == 3
    for said in ("10 من 20", "كتير"):
        with pytest.raises(TableError):
            clean_value(bare, said)


@pytest.mark.parametrize("language, said", [("ar", "«الكمية» لازم يكون رقم، ووصلني «كتير»"),
                                            ("en", "«الكمية» needs a number, and I got «كتير»")])
def test_a_word_is_no_number_and_says_so(language, said):
    with pytest.raises(TableError) as refused:
        clean_value(NUM, "كتير")
    assert refused.value.code == "bad_number" and refused.value.kind == "bad_type"
    with lang.using(language):
        assert said in refused.value.message()


def test_true_is_no_number():
    with pytest.raises(TableError):
        clean_value(NUM, True)


def test_a_date_reads_words_on_his_clock():
    from datetime import date, datetime, timedelta

    from app.utils.time import USER_TZ
    today = datetime.now(USER_TZ).date()
    field = {"id": "f4", "name": "آخر شرا", "type": "date"}
    assert clean_value(field, "2026-12-01") == "2026-12-01"
    assert clean_value(field, "امبارح") == (today - timedelta(days=1)).isoformat()
    assert clean_value(field, "tomorrow") == (today + timedelta(days=1)).isoformat()
    assert clean_value(field, "بعد يومين") == (today + timedelta(days=2)).isoformat()
    assert clean_value(field, date(2026, 1, 3)) == "2026-01-03"
    with pytest.raises(TableError) as refused:
        clean_value(field, "بعدين")
    assert refused.value.code == "bad_date"
    with pytest.raises(TableError):
        clean_value(field, "2090-01-01")


def test_a_choice_outside_its_options_is_refused_with_the_nearest():
    field = {"id": "f3", "name": "الحالة", "type": "choice", "options": ["مدفوع", "مفتوح", "ملغي"]}
    assert clean_value(field, "مفتوح") == "مفتوح"
    assert clean_value(field, "المدفوع") == "مدفوع"
    with pytest.raises(TableError) as refused:
        clean_value(field, "مدفوعة")
    assert refused.value.code == "bad_choice" and refused.value.slots["closest"] == "مدفوع"
    with pytest.raises(TableError) as none:
        clean_value(field, "مؤجل")
    assert none.value.code == "bad_choice_none"


def test_a_rating_out_of_range_is_refused():
    field = {"id": "f5", "name": "تقييم", "type": "rating", "max": 5}
    assert clean_value(field, "⭐⭐⭐") == 3
    assert clean_value(field, "٤") == 4
    for bad in (7, "2.5", 0, "كتير"):
        with pytest.raises(TableError) as refused:
            clean_value(field, bad)
        assert refused.value.code == "bad_rating"


def test_renaming_a_field_touches_no_row(mine):
    t = tables.create("المخزون", STOCK, rows=[[{"field": "الصنف", "value": "برازيلي"},
                                               {"field": "الكمية", "value": "12"}]])
    before = list(mine[tables.ROWS].find({}, {"_id": 0}))
    t2 = tables.change(t["id"], rename_fields=[{"field": "الكمية", "name": "الوزن"}])
    assert [f["id"] for f in t2["fields"]] == ["f1", "f2", "f3", "f4"]
    assert table_fields.field_of(t2, "الوزن")["id"] == "f2"
    assert list(mine[tables.ROWS].find({}, {"_id": 0})) == before


def test_a_dropped_field_comes_back_with_its_values(mine):
    t = tables.create("المخزون", STOCK, rows=[[{"field": "الصنف", "value": "برازيلي"},
                                               {"field": "الحد الأدنى", "value": "5"}]])
    t = tables.change(t["id"], drop_fields=["الحد الأدنى"])
    assert "f3" not in {f["id"] for f in t["fields"]}
    assert table_query.select(t, {})["rows"][0]["values"] == {"f1": "برازيلي"}
    assert len(t["history"]) == 1 and t["version"] == 2
    table_versions.restore(t["id"])
    back = tables.get(t["id"])
    assert "f3" in {f["id"] for f in back["fields"]}
    assert table_query.select(back, {})["rows"][0]["values"]["f3"] == 5
    # A new field never takes a dropped one's id.
    again = tables.change(back["id"], add_fields=[{"name": "السعر", "type": "number"}])
    assert again["fields"][-1]["id"] == "f5"


def test_two_field_changes_at_once_never_hand_out_the_same_id(mine, monkeypatch):
    t = tables.create("المخزون", STOCK)
    planned = tables.plan_change

    def meanwhile(table, **kw):
        out = planned(table, **kw)       # read before the other change is written
        monkeypatch.setattr(tables, "plan_change", planned)
        tables.change(t["id"], add_fields=[{"name": "المورد"}])
        return out

    monkeypatch.setattr(tables, "plan_change", meanwhile)
    with pytest.raises(TableError) as e:
        tables.change(t["id"], add_fields=[{"name": "السعر", "type": "number"}])
    assert e.value.code == "busy"
    fields = tables.get(t["id"])["fields"]
    assert [f["name"] for f in fields][-1] == "المورد" and len({f["id"] for f in fields}) == len(fields)
    assert tables.change(t["id"], add_fields=[{"name": "السعر"}])["fields"][-1]["id"] == "f6"


def test_each_write_bumps_the_tables_rev(mine):
    t = tables.create("المخزون", STOCK)
    revs = [tables.get(t["id"])["rev"]]
    added = tables.add_rows(t, [[{"field": "الصنف", "value": "برازيلي"}]])["added"][0]
    revs.append(tables.get(t["id"])["rev"])
    tables.update_rows(t, [added["id"]], add_values=[{"field": "الكمية", "value": "10"}])
    revs.append(tables.get(t["id"])["rev"])
    tables.change(t["id"], rename="المخزن")
    revs.append(tables.get(t["id"])["rev"])
    tables.delete_rows(t, [added["id"]])
    revs.append(tables.get(t["id"])["rev"])
    assert revs == sorted(set(revs)) and len(revs) == 5
    assert tables.get(t["id"])["rows"] == 0
    # Every change is in the log, the row's with its table.
    log = events.since(0)
    assert [e["op"] for e in log if e["coll"] == tables.ROWS] == ["added", "edited", "removed"]
    assert all(e["table"] == t["id"] for e in log if e["coll"] == tables.ROWS)


def test_an_increment_is_added_by_the_database(mine):
    t = tables.create("المخزون", STOCK)
    r = tables.add_rows(t, [[{"field": "الصنف", "value": "برازيلي"}, {"field": "الكمية", "value": 12}]])["added"][0]
    tables.update_rows(t, [r["id"]], add_values=[{"field": "الكمية", "value": "10"}])
    tables.update_rows(t, [r["id"]], add_values=[{"field": "الكمية", "value": "-3"}])
    assert tables.row(t, r["id"])["values"]["f2"] == 19


def test_adding_to_a_blank_number_starts_from_nothing(mine):
    t = tables.create("المخزون", STOCK)
    r = tables.add_rows(t, [[{"field": "الصنف", "value": "برازيلي"}, {"field": "الكمية", "value": ""}]])["added"][0]
    assert r["values"]["f2"] is None
    tables.update_rows(t, [r["id"]], add_values=[{"field": "الكمية", "value": "10"}])
    assert tables.row(t, r["id"])["values"]["f2"] == 10
    blank = tables.add_rows(t, [[{"field": "الصنف", "value": "كولومبي"}]])["added"][0]
    tables.update_rows(t, [r["id"], blank["id"]], add_values=[{"field": "الكمية", "value": "-3"}])
    assert [tables.row(t, i)["values"]["f2"] for i in (r["id"], blank["id"])] == [7, -3]


def test_the_same_row_is_not_added_twice(mine):
    t = tables.create("المخزون", STOCK)
    first = tables.add_rows(t, [[{"field": "الصنف", "value": "برازيلي"}]], ids=["a" * 32])
    again = tables.add_rows(t, [[{"field": "الصنف", "value": "البرازيلي"}]])
    resent = tables.add_rows(t, [[{"field": "الصنف", "value": "كولومبي"}]], ids=["a" * 32])
    assert len(first["added"]) == 1 and again["added"] == [] and len(again["existing"]) == 1
    assert resent["added"] == [] and resent["existing"][0]["id"] == "a" * 32
    assert tables.get(t["id"])["rows"] == 1


SPEND = [{"name": "البيان", "type": "text"}, {"name": "المبلغ", "type": "number", "unit": "جنيه"},
         {"name": "التاريخ", "type": "date"}]


def _spent(note, amount, day):
    return [{"field": "البيان", "value": note}, {"field": "المبلغ", "value": amount},
            {"field": "التاريخ", "value": day}]


# 9 Dec 2026, the owner's rule: «صرفت ٢٥ جنيه» at the pharmacy is a new row, not yesterday's 75
# changed. Only a row of the same day and about the same amount is «the same one».
def test_a_spending_row_is_the_same_only_on_the_same_day_with_about_the_same_amount(mine):
    t = tables.create("المصاريف", SPEND)
    tables.add_rows(t, [_spent("صيدلية", "75", "yesterday")])
    other_day = tables.add_rows(t, [_spent("صيدلية", "75", "today")])
    other_amount = tables.add_rows(t, [_spent("صيدلية", "25", "today")])
    no_day = tables.add_rows(t, [[{"field": "البيان", "value": "صيدلية"}, {"field": "المبلغ", "value": "40"}]])
    assert len(other_day["added"]) == 1 and len(other_amount["added"]) == 1 and len(no_day["added"]) == 1
    same = tables.add_rows(t, [_spent("صيدلية", "26", "today")])
    assert same["added"] == [] and same["existing"][0]["values"]["f2"] == 25
    # Left without a day, the new row is today's.
    today = tables.add_rows(t, [[{"field": "البيان", "value": "صيدلية"}, {"field": "المبلغ", "value": "75"}]])
    assert today["added"] == [] and today["existing"][0]["values"]["f3"] == other_day["added"][0]["values"]["f3"]
    # He said it is another one.
    assert len(tables.add_rows(t, [_spent("صيدلية", "25", "today")], anyway=True)["added"]) == 1
    assert tables.get(t["id"])["rows"] == 5


def test_two_rows_of_one_call_are_one_only_when_they_are_the_same(mine):
    t = tables.create("المصاريف", SPEND)
    two = tables.add_rows(t, [_spent("قهوة", "10", "today"), _spent("قهوة", "30", "today")])
    one = tables.add_rows(t, [_spent("شاي", "5", "today"), _spent("شاي", "5", "today")])
    assert len(two["added"]) == 2 and len(one["added"]) == 1
    # The one left out is told, never dropped in silence.
    assert [r["text"] for r in one["existing"]] == ["شاي"]


def test_rows_of_one_name_with_other_values_are_all_kept(mine):
    stock = [{"name": "الصنف", "type": "text"}, {"name": "الكمية", "type": "number"}]
    given = [[{"field": "الصنف", "value": n}, {"field": "الكمية", "value": q}]
             for n, q in (("رز", 5), ("رز", 7), ("سكر", 2))]
    made = tables.create("المخزن", stock, rows=given)
    assert made["rows"] == 3
    empty = tables.create("مخزن تاني", stock)
    assert len(tables.add_rows(empty, given)["added"]) == 3


# 9 Dec 2026, the owner: the grid's fixed column is the row's number unless he pins a field, or the
# naming field is plainly the row's name or title.
def test_the_pinned_column_is_the_row_number_unless_a_name_or_his_word(mine):
    spend = tables.create("المصاريف", SPEND)
    people = tables.create("الزبائن", [{"name": "الاسم", "type": "text"}, {"name": "الهاتف", "type": "text"}])
    books = tables.create("Books", [{"name": "Title", "type": "text"}, {"name": "Pages", "type": "number"}])
    assert (spend["pinned"], people["pinned"], books["pinned"]) == ("", "f1", "f1")
    assert tables.create("المشاريع", SPEND, pinned="التاريخ")["pinned"] == "f3"
    after = tables.change(spend["id"], pinned="التاريخ")
    assert after["pinned"] == "f3" and tables.get(spend["id"])["pinned"] == "f3"
    assert tables.change(spend["id"], pinned=tables.ROW_NUMBER)["pinned"] == ""
    tables.change(spend["id"], pinned="المبلغ")
    # A pinned field dropped leaves the row's number; another change keeps what he pinned.
    assert tables.change(spend["id"], rename="مصاريفي")["pinned"] == "f2"
    assert tables.change(spend["id"], drop_fields=["المبلغ"])["pinned"] == ""
    with pytest.raises(TableError):
        tables.change(people["id"], pinned="العمر")


def test_a_table_made_before_the_pin_reads_it_from_its_naming_field(mine):
    people = tables.create("الزبائن", [{"name": "الاسم", "type": "text"}])
    spend = tables.create("المصاريف", SPEND)
    mine[tables.TABLES].update_many({}, {"$unset": {"pinned": ""}})
    assert tables.get(people["id"])["pinned"] == "f1" and tables.get(spend["id"])["pinned"] == ""


def test_the_limits_refuse_before_writing(mine, monkeypatch):
    monkeypatch.setattr(config, "TABLES_MAX", 2)
    monkeypatch.setattr(config, "TABLE_FIELDS_MAX", 3)
    monkeypatch.setattr(config, "TABLE_ROWS_MAX", 3)
    monkeypatch.setattr(config, "TABLE_ROWS_TOTAL_MAX", 4)
    monkeypatch.setattr(config, "TABLE_ROWS_PER_CALL", 2)
    one = [{"name": "الاسم", "type": "text"}]

    def refused(code, fn, *a, **k):
        with pytest.raises(TableError) as e:
            fn(*a, **k)
        assert e.value.code == code

    refused("limit_fields", tables.create, "كبير", one * 1 + [{"name": f"ح{n}"} for n in range(3)])
    a = tables.create("أ", one)
    b = tables.create("ب", one)
    refused("limit_tables", tables.create, "ج", one)
    rows = [[{"field": "الاسم", "value": str(n)}] for n in range(3)]
    refused("limit_call", tables.add_rows, a, rows)
    tables.add_rows(a, rows[:2])
    tables.add_rows(a, rows[2:])
    refused("limit_rows", tables.add_rows, a, [[{"field": "الاسم", "value": "x"}]])
    tables.add_rows(b, [[{"field": "الاسم", "value": "y"}]])
    refused("limit_total", tables.add_rows, b, [[{"field": "الاسم", "value": "z"}]])
    assert mine[tables.TABLES].count_documents({}) == 2
    assert mine[tables.ROWS].count_documents({}) == 4
    # A table deleted and waiting its seven days is not counted.
    tables.drop(b["id"])
    tables.create("ج", one)


def test_a_table_by_name_is_found_and_a_near_one_is_not_guessed(mine):
    t = tables.create("المخزون", STOCK)
    assert tables.find("مخزون")["id"] == t["id"]
    assert tables.find(t["id"])["id"] == t["id"]
    with pytest.raises(TableError) as refused:
        tables.find("الزباين")
    assert refused.value.code == "missing" and "«المخزون»" in refused.value.message()
    with pytest.raises(TableError) as exists:
        tables.create("المخزون", STOCK)
    assert exists.value.code == "exists"


def test_a_dropped_table_and_its_rows_come_back_on_undo(mine):
    from app.blocks import _base, changes
    t = tables.create("المخزون", STOCK, rows=[[{"field": "الصنف", "value": "برازيلي"}]])
    with changes.recording("turn-1"):
        tables.drop(t["id"])
    assert tables.get(t["id"]) is None
    assert mine[tables.ROWS].find_one({})["expire_at"] is not None
    changes.undo(changes.of_turn("turn-1"))
    back = tables.get(t["id"])
    assert back is not None and back["rows"] == 1
    assert mine[tables.ROWS].find_one({}).get("expire_at") is None
    assert _base.TABLES == tables.TABLES


def test_a_key_field_taken_back_names_the_rows_by_it_again(mine):
    from app.blocks import changes
    fields = [{"name": "الاسم", "type": "text"}, {"name": "المدينة", "type": "text"}]
    t = tables.create("الزباين", fields, rows=[[{"field": "الاسم", "value": "سامي"},
                                               {"field": "المدينة", "value": "رام الله"}]])
    with changes.recording("turn-1"):
        tables.change(t["id"], key_field="المدينة")
    assert [r["text"] for r in tables.by_text(t, "رام الله")] == ["رام الله"]
    changes.undo(changes.of_turn("turn-1"))
    assert tables.get(t["id"])["key_field"] == "f1"
    assert [r["text"] for r in tables.by_text(t, "سامي")] == ["سامي"]
    tables.change(t["id"], key_field="المدينة")
    table_versions.restore(t["id"])
    assert tables.get(t["id"])["key_field"] == "f1"
    assert [r["text"] for r in tables.by_text(t, "سامي")] == ["سامي"]


ONE = [{"name": "الاسم", "type": "text"}]


def _rows(t, *names):
    tables.add_rows(tables.get(t["id"]), [[{"field": "الاسم", "value": n}] for n in names])


def _refused(code, fn, *a):
    with pytest.raises(TableError) as e:
        fn(*a)
    assert e.value.code == code and e.value.kind == "limit"
    return e.value


@pytest.fixture
def small(mine, monkeypatch):
    monkeypatch.setattr(config, "TABLES_MAX", 2)
    monkeypatch.setattr(config, "TABLE_ROWS_MAX", 3)
    monkeypatch.setattr(config, "TABLE_ROWS_TOTAL_MAX", 4)
    return mine


def test_a_step_back_never_brings_back_more_tables_than_his_limit(small):
    t = tables.create("أ", ONE)
    tables.drop(t["id"])
    tables.create("ب", ONE)
    tables.create("ج", ONE)
    _refused("limit_tables", table_versions.restore, t["id"], 1)
    assert tables.get(t["id"]) is None and len(tables.all_tables()) == 2


def test_a_step_back_never_brings_back_more_rows_than_his_limit(small):
    t = tables.create("أ", ONE)
    _rows(t, "1", "2", "3")
    tables.drop(t["id"])
    other = tables.create("ب", ONE)
    _rows(other, "4", "5")
    _refused("limit_total", table_versions.restore, t["id"], 1)
    assert tables.get(t["id"]) is None
    # A row taken away, and others added elsewhere since: it does not come back past the total.
    _rows(other, "6")
    gone = table_query.select(tables.get(other["id"]), {})["rows"][0]["id"]
    tables.delete_rows(tables.get(other["id"]), [gone])
    third = tables.create("ج", ONE)
    _rows(third, "7", "8")
    _refused("limit_total", table_versions.restore, other["id"], 1)
    assert tables.get(other["id"])["rows"] == 2
    assert small[tables.ROWS].count_documents({"expire_at": None}) == 4


@pytest.mark.parametrize("language, said", [("ar", "وصلت لـ2 جدول"), ("en", "reached 2 tables")])
def test_an_undo_never_brings_back_more_tables_than_his_limit(small, language, said):
    from app.blocks import changes
    t = tables.create("أ", ONE)
    with changes.recording("turn-1"):
        tables.drop(t["id"])
    tables.create("ب", ONE)
    tables.create("ج", ONE)
    with lang.using(language):
        assert said in _refused("limit_tables", changes.undo, changes.of_turn("turn-1")).message()
    assert tables.get(t["id"]) is None and changes.of_turn("turn-1")


def test_an_undo_never_brings_back_more_rows_than_his_limit(small):
    from app.blocks import _base
    t = tables.create("أ", ONE)
    _rows(t, "1", "2", "3")
    with _base.journal() as taken:
        tables.delete_rows(t, [table_query.select(t, {})["rows"][0]["id"]])
    _rows(t, "4")
    _refused("limit_rows", _base.undo, taken)
    assert tables.get(t["id"])["rows"] == 3


@pytest.mark.parametrize("language, said", [("ar", "عندك جدول اسمه «أ»"),
                                            ("en", "You already have a table called «أ»")])
def test_a_table_back_under_a_name_a_newer_one_took_is_refused_as_taken(mine, language, said):
    from app.blocks import changes
    old = tables.create("أ", ONE)
    with changes.recording("turn-1"):
        tables.drop(old["id"])
    newer = tables.create("أ", ONE)
    for back in (lambda: table_versions.restore(old["id"], 1), lambda: changes.undo(changes.of_turn("turn-1"))):
        with pytest.raises(TableError) as e:
            back()
        assert e.value.code == "exists" and e.value.kind == "exists"
        with lang.using(language):
            assert said in e.value.message()
    assert tables.get(old["id"]) is None and tables.find("أ")["id"] == newer["id"]
    # A name stepped back to that another table took since.
    other = tables.create("ب", ONE)
    tables.change(other["id"], rename="ج")
    tables.create("ب", ONE)
    with pytest.raises(TableError) as e:
        table_versions.restore(other["id"], 1)
    assert e.value.code == "exists" and tables.get(other["id"])["name"] == "ج"


def test_a_cell_a_spreadsheet_would_run_is_exported_as_text(mine):
    import csv
    import io
    t = tables.create("المخزون", STOCK)
    said = ['=HYPERLINK("http://x","y")', "+1+1", "-2+3", "@SUM(A1)", "a\t=1"]
    for n, text in enumerate(said):
        tables.add_rows(tables.get(t["id"]), [[{"field": "الصنف", "value": text},
                                               {"field": "الكمية", "value": -n - 1}]])
    # A tab or a carriage return in front is cut by the text field; written straight, it is kept.
    mine[tables.ROWS].update_one({"text": "a\t=1"}, {"$set": {"values.f1": "\t=1", "text": "\r"}})
    out = tables.export_csv(tables.get(t["id"])).decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(out)))[1:]
    assert [r[0] for r in rows] == ["'" + s for s in said[:4]] + ["'\t=1"]
    # His negative numbers stay numbers.
    assert [r[1] for r in rows] == [str(-n - 1) for n in range(len(said))]


def test_a_rating_out_of_reach_a_pair_with_no_value_and_a_condition_with_no_op_are_refused(mine):
    def no(code, fn, *a, **kw):
        with pytest.raises(TableError) as e:
            fn(*a, **kw)
        assert e.value.code == code and e.value.message()

    rate = {"name": "التقييم", "type": "rating"}
    for top in (100, "كتير", 1):
        no("bad_rating_max", tables.create, "كتب", [{"name": "الاسم"}, {**rate, "max": top}])
    t = tables.create("كتب", [{"name": "الاسم"}, {**rate, "max": "١٠"}, {"name": "السعر", "type": "number"}])
    assert t["fields"][1]["max"] == 10
    row = tables.add_rows(t, [[{"field": "الاسم", "value": "رواية"}, {"field": "السعر", "value": 9}]])["added"][0]
    no("no_value", tables.update_rows, t, [row["id"]], set_values=[{"field": "السعر"}])
    assert tables.row(t, row["id"])["values"]["f3"] == 9
    tables.update_rows(t, [row["id"]], set_values=[{"field": "السعر", "value": ""}])
    assert tables.row(t, row["id"])["values"]["f3"] is None
    no("bad_query", table_query.select, t, {"where": [{"field": "السعر", "value": 9}]})
