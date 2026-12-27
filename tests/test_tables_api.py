"""His tables in the app (`api/tables_api.py`): behind the `tables` switch, the screen's own
writes (its id sent again gives back what it made), a refused value in his language, the
rows page by page, the query, the file, the versions and a step back; and the account's
delete and reset take them."""
from __future__ import annotations

from datetime import datetime

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import tables, table_fields
from app.brain import lang
from app.utils.user_profiles import active_user_profile_context

FIELDS = [{"name": "الصنف", "type": "text"}, {"name": "الكمية", "type": "number"},
          {"name": "الحالة", "type": "choice", "options": ["متوفر", "ناقص"]}]
TID = "a" * 32
RID = "b" * 32


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA", "userB"]}')
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid="userA", language="ar"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}", "X-Lang": language}


def _made(c):
    r = c.post("/api/tables", json={"id": TID, "name": "المخزون", "fields": FIELDS}, headers=_h())
    assert r.status_code == 201
    return r.get_json()["table"]


def _row(c, name, qty, rid=None):
    body = {"values": {"f1": name, "f2": qty}}
    if rid:
        body["id"] = rid
    return c.post(f"/api/tables/{TID}/rows", json=body, headers=_h())


ROUTES = [("GET", "/api/tables"), ("POST", "/api/tables"), ("GET", f"/api/tables/{TID}"),
          ("PATCH", f"/api/tables/{TID}"), ("DELETE", f"/api/tables/{TID}"),
          ("GET", f"/api/tables/{TID}/rows"), ("POST", f"/api/tables/{TID}/rows"),
          ("PATCH", f"/api/tables/{TID}/rows/{RID}"), ("DELETE", f"/api/tables/{TID}/rows/{RID}"),
          ("POST", f"/api/tables/{TID}/query"), ("GET", f"/api/tables/{TID}/export"),
          ("GET", f"/api/tables/{TID}/versions"), ("POST", f"/api/tables/{TID}/restore"),
          ("GET", "/api/tables/deleted"), ("POST", f"/api/tables/{TID}/undelete")]


@pytest.mark.parametrize("method,path", ROUTES)
def test_without_the_switch_there_is_no_such_screen(c, monkeypatch, method, path):
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userB"]}')
    r = c.open(path, method=method, headers=_h(), json={})
    assert r.status_code == 404 and r.get_json() == {"error": "not_found"}


@pytest.mark.parametrize("method,path", ROUTES)
def test_signed_out_is_refused(c, method, path):
    assert c.open(path, method=method, json={}).status_code == 401


def test_a_table_made_twice_by_its_id_is_one_table(c):
    first = _made(c)
    again = c.post("/api/tables", json={"id": TID, "name": "المخزون", "fields": FIELDS}, headers=_h())
    assert again.status_code == 201 and again.get_json()["table"]["id"] == first["id"] == TID
    listed = c.get("/api/tables", headers=_h()).get_json()["tables"]
    assert [t["name"] for t in listed] == ["المخزون"]
    assert set(listed[0]) == {"id", "name", "fields", "key_field", "pinned", "rows", "rev", "version", "updated_at"}


def test_a_row_sent_twice_by_its_id_is_one_row_and_bumps_the_rev(c):
    rev = _made(c)["rev"]
    assert _row(c, "برازيلي", 12, RID).status_code == 201
    assert _row(c, "برازيلي", 12, RID).status_code == 200
    t = c.get(f"/api/tables/{TID}", headers=_h()).get_json()["table"]
    assert t["rows"] == 1 and t["rev"] == rev + 1


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_bad_value_is_400_with_its_sentence_in_his_language(c, language):
    _made(c)
    r = c.post(f"/api/tables/{TID}/rows", json={"values": {"f1": "رز", "f2": "كتير"}},
               headers=_h(language=language))
    assert r.status_code == 400
    body = r.get_json()
    assert body["error"] == "bad_number"
    with lang.using(language):
        assert body["message"] == lang.say("table_bad_number", field="الكمية", got="كتير")
    assert c.get(f"/api/tables/{TID}", headers=_h()).get_json()["table"]["rows"] == 0


def test_a_change_of_its_fields_keeps_the_version_before(c):
    _made(c)
    r = c.patch(f"/api/tables/{TID}", json={"rename_fields": [{"field": "f2", "name": "العدد"}],
                                            "add_fields": [{"name": "السعر", "type": "number"}]},
                headers=_h())
    t = r.get_json()["table"]
    assert [f["name"] for f in t["fields"]] == ["الصنف", "العدد", "الحالة", "السعر"] and t["version"] == 2
    kept = c.get(f"/api/tables/{TID}/versions", headers=_h()).get_json()["fields"]
    assert kept[0]["version"] == 1 and [f["name"] for f in kept[0]["fields"]][1] == "الكمية"
    assert c.patch(f"/api/tables/{TID}", json={}, headers=_h()).status_code == 400


def test_rows_page_by_page_with_a_where_and_a_sort(c):
    _made(c)
    for n in range(5):
        _row(c, f"صنف {n}", n)
    page = c.get(f"/api/tables/{TID}/rows?limit=2&sort=" + '[{"field":"f2","desc":true}]',
                 headers=_h()).get_json()
    assert [r["values"]["f2"] for r in page["rows"]] == [4, 3] and page["count"] == 5 and page["next"] == "2"
    rest = c.get(f"/api/tables/{TID}/rows?limit=2&cursor=4&sort=" + '[{"field":"f2","desc":true}]',
                 headers=_h()).get_json()
    assert [r["values"]["f2"] for r in rest["rows"]] == [0] and "next" not in rest
    low = c.get(f"/api/tables/{TID}/rows?where=" + '[{"field":"f2","op":"lt","value":2}]',
                headers=_h()).get_json()
    assert low["count"] == 2
    assert c.get(f"/api/tables/{TID}/rows?where=nope", headers=_h()).status_code == 400


def test_a_row_is_changed_added_to_and_deleted(c):
    _made(c)
    _row(c, "رز", 9, RID)
    r = c.patch(f"/api/tables/{TID}/rows/{RID}", json={"add": {"f2": -4}, "set": {"f3": "ناقص"}},
                headers=_h())
    assert r.get_json()["row"]["values"] == {"f1": "رز", "f2": 5, "f3": "ناقص"}
    assert c.delete(f"/api/tables/{TID}/rows/{RID}", headers=_h()).status_code == 200
    assert c.delete(f"/api/tables/{TID}/rows/{RID}", headers=_h()).status_code == 404


def test_the_query_is_table_query_itself(c):
    _made(c)
    for name, qty in (("رز", 9), ("سكر", 3), ("شاي", 2)):
        _row(c, name, qty)
    r = c.post(f"/api/tables/{TID}/query", json={"aggregate": {"op": "sum", "field": "f2"}}, headers=_h())
    assert r.get_json()["value"] == 14
    r = c.post(f"/api/tables/{TID}/query", json={"where": [{"field": "f2", "op": "lte", "value": 3}]},
               headers=_h())
    assert sorted(x["text"] for x in r.get_json()["rows"]) == ["سكر", "شاي"]


def test_the_export_is_a_csv_named_after_the_table(c):
    _made(c)
    _row(c, "رز", 9)
    r = c.get(f"/api/tables/{TID}/export?format=csv", headers=_h())
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert "filename*=UTF-8''" in r.headers["Content-Disposition"]
    text = r.data.decode("utf-8")
    assert text.startswith("﻿") and "الصنف" in text and "رز" in text


def test_a_dropped_table_comes_back_by_a_step_back(c):
    _made(c)
    _row(c, "رز", 9)
    assert c.delete(f"/api/tables/{TID}", headers=_h()).status_code == 200
    assert c.get(f"/api/tables/{TID}", headers=_h()).status_code == 404
    r = c.post(f"/api/tables/{TID}/restore", json={"steps": 1}, headers=_h())
    assert r.status_code == 200 and r.get_json()["table"]["rows"] == 1
    assert c.get(f"/api/tables/{TID}", headers=_h()).status_code == 200


@pytest.mark.parametrize("language, said", [("ar", "وصلت لـ1 جدول"), ("en", "reached 1 tables")])
def test_a_step_back_or_an_undo_past_his_limit_is_refused_in_his_language(c, monkeypatch, language, said):
    from app import config
    from app.blocks import changes
    _made(c)
    with active_user_profile_context(A), changes.recording("turn-1"):
        tables.drop(TID)
    monkeypatch.setattr(config, "TABLES_MAX", 1)
    assert c.post("/api/tables", json={"name": "الزباين", "fields": FIELDS}, headers=_h()).status_code == 201
    r = c.post(f"/api/tables/{TID}/restore", json={"steps": 1}, headers=_h(language=language))
    assert r.status_code == 400 and r.get_json()["error"] == "limit_tables"
    assert said in r.get_json()["message"]
    r = c.post("/api/undo", json={"turn": "turn-1"}, headers=_h(language=language))
    assert r.status_code == 409 and r.get_json()["error"] == "limit_tables"
    assert said in r.get_json()["message"]
    assert c.get(f"/api/tables/{TID}", headers=_h()).status_code == 404


def test_a_dropped_table_whose_name_was_taken_since_answers_409(c):
    _made(c)
    assert c.delete(f"/api/tables/{TID}", headers=_h()).status_code == 200
    assert c.post("/api/tables", json={"name": "المخزون", "fields": FIELDS}, headers=_h()).status_code == 201
    r = c.post(f"/api/tables/{TID}/restore", json={"steps": 1}, headers=_h())
    assert r.status_code == 409 and r.get_json()["error"] == "exists"
    assert "«المخزون»" in r.get_json()["message"]


@pytest.mark.parametrize("wipe", ["delete", "reset"])
def test_the_account_delete_and_reset_take_his_tables(c, brain_db, wipe):  # noqa: F811
    from app.features import account_delete
    _made(c)
    _row(c, "رز", 9)
    if wipe == "delete":
        account_delete.delete_account("userA")
    else:
        account_delete.wipe_account_data("userA")
    assert brain_db[tables.TABLES].count_documents({}) == 0
    assert brain_db[tables.ROWS].count_documents({}) == 0
    with active_user_profile_context(A):
        assert tables.all_tables() == []


def test_a_row_of_a_name_already_there_is_his_new_row(c):
    _made(c)
    assert _row(c, "برازيلي", 50, "1" * 32).status_code == 201
    second = _row(c, "برازيلي", 70, "2" * 32)
    assert second.status_code == 201 and second.get_json()["row"]["values"]["f2"] == 70
    # Sent again after a lost answer, it is the one it made.
    assert _row(c, "برازيلي", 70, "2" * 32).status_code == 200
    rows = c.get(f"/api/tables/{TID}/rows", headers=_h()).get_json()
    assert sorted(r["values"]["f2"] for r in rows["rows"]) == [50, 70]


def test_the_same_row_or_change_sent_twice_at_once_is_saved_and_says_so(c, monkeypatch):
    _made(c)
    real_row, real_change = tables.add_rows, tables.change

    def beaten(fn):
        # The other request is written first, so this one meets it and is refused.
        def run(*args, **kw):
            fn(*args, **kw)
            raise table_fields.TableError("busy")
        return run

    monkeypatch.setattr(tables, "add_rows", beaten(real_row))
    r = _row(c, "برازيلي", 50, RID)
    assert r.status_code == 200 and r.get_json()["row"]["id"] == RID
    monkeypatch.setattr(tables, "change", beaten(real_change))
    r = c.patch(f"/api/tables/{TID}", json={"rename": "المخزن"}, headers=_h())
    assert r.status_code == 200 and r.get_json()["table"]["name"] == "المخزن"
    # A change that was not made is still refused.
    monkeypatch.setattr(tables, "change", lambda *a, **k: (_ for _ in ()).throw(table_fields.TableError("busy")))
    assert c.patch(f"/api/tables/{TID}", json={"rename": "غيره"}, headers=_h()).status_code == 503


# ── the deleted ones ─────────────────────────────────────────────────────────

def test_a_deleted_table_is_listed_and_comes_back_with_its_rows(c):
    _made(c)
    for name in ("رز", "سكر"):
        _row(c, name, 3)
    c.delete(f"/api/tables/{TID}", headers=_h())
    [gone] = c.get("/api/tables/deleted", headers=_h()).get_json()["tables"]
    assert gone["id"] == TID and gone["name"] == "المخزون" and gone["rows"] == 2 and gone["until"] > gone["deleted_at"]
    assert c.get("/api/tables/deleted", headers=_h("userB")).get_json() == {"tables": []}
    assert c.post(f"/api/tables/{TID}/undelete", headers=_h("userB")).status_code == 404
    r = c.post(f"/api/tables/{TID}/undelete", headers=_h())
    assert r.status_code == 200 and r.get_json()["table"]["rows"] == 2
    assert c.get("/api/tables/deleted", headers=_h()).get_json() == {"tables": []}
    assert c.get(f"/api/tables/{TID}/rows", headers=_h()).get_json()["count"] == 2


def test_bringing_a_table_back_twice_steps_back_once(c):
    """The step back itself goes one further each time: a second tap undid a change of his."""
    _made(c)
    _row(c, "رز", 3)
    c.delete(f"/api/tables/{TID}", headers=_h())
    for _ in range(2):
        assert c.post(f"/api/tables/{TID}/undelete", headers=_h()).get_json()["table"]["rows"] == 1


def test_a_table_whose_name_was_taken_stays_deleted_and_says_so(c):
    _made(c)
    c.delete(f"/api/tables/{TID}", headers=_h())
    c.post("/api/tables", json={"name": "المخزون", "fields": FIELDS}, headers=_h())
    r = c.post(f"/api/tables/{TID}/undelete", headers=_h())
    assert r.status_code == 409 and r.get_json()["error"] == "name_taken" and "المخزون" in r.get_json()["message"]
    assert len(c.get("/api/tables/deleted", headers=_h()).get_json()["tables"]) == 1


def test_two_deleted_tables_of_one_name_are_both_listed(c):
    for _ in range(2):
        made = c.post("/api/tables", json={"name": "المخزون", "fields": FIELDS}, headers=_h()).get_json()["table"]
        c.delete(f"/api/tables/{made['id']}", headers=_h())
    assert len(c.get("/api/tables/deleted", headers=_h()).get_json()["tables"]) == 2


def test_a_table_past_its_days_is_neither_listed_nor_brought_back(c, brain_db):  # noqa: F811
    """The database takes a row a while after its time: until then it is gone all the same."""
    _made(c)
    c.delete(f"/api/tables/{TID}", headers=_h())
    brain_db["sandy_tables"].update_one({"_id": TID}, {"$set": {"expire_at": datetime(2026, 1, 1)}})
    assert c.get("/api/tables/deleted", headers=_h()).get_json() == {"tables": []}
    r = c.post(f"/api/tables/{TID}/undelete", headers=_h())
    assert r.status_code == 404 and r.get_json()["error"] == "gone_for_good"
