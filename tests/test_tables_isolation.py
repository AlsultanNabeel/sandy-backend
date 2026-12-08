"""The phase's direct isolation test: user A makes a table and its rows; user B, by every tool
and every route, by its id and by its name, sees nothing of it and changes nothing of it (a
task of B's on A's table is refused too, by talk and from the Tasks screen)."""
from __future__ import annotations

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import tables, tasks
from app.brain import tools, tools_tasks
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context

FIELDS = [{"name": "الصنف", "type": "text"}, {"name": "الكمية", "type": "number"}]


@pytest.fixture()
def world(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA", "userB"], "tasks": ["userA", "userB"]}')
    with active_user_profile_context(A):
        t = tables.create("المخزون", FIELDS)
        r = tables.add_rows(t, [[{"field": "الصنف", "value": "رز"}, {"field": "الكمية", "value": 9}]])["added"][0]
    return t, r


def _as_b(name, confirmed=True, **args):
    with active_user_profile_context(B):
        ctx = TurnCtx(user_id="userB")
        ctx.confirmed = confirmed
        return tools.execute(name, args, ctx)


def _a_unchanged(t, r):
    with active_user_profile_context(A):
        now = tables.get(t["id"])
        assert now["name"] == "المخزون" and now["rows"] == 1 and now["fields"] == t["fields"]
        assert tables.row(now, r["id"])["values"] == r["values"]


@pytest.mark.parametrize("ref", ["id", "name"])
def test_b_reaches_nothing_of_as_table_by_any_tool(world, ref):
    t, r = world
    said = t["id"] if ref == "id" else "المخزون"
    assert "المخزون" not in str(_as_b("table_list"))
    calls = [("table_query", {"table": said}),
             ("table_query", {"table": said, "aggregate": {"op": "sum", "field": "الكمية"}}),
             ("table_rows_add", {"table": said, "rows": [[{"field": "الصنف", "value": "سكر"}]]}),
             ("table_rows_update", {"table": said, "row_ids": [r["id"]],
                                    "add": [{"field": "الكمية", "value": 1}]}),
             ("table_rows_delete", {"table": said, "row_ids": [r["id"]]}),
             ("table_change", {"table": said, "rename": "لي"}),
             ("table_change", {"table": said, "drop_table": True}),
             ("table_export", {"table": said}),
             ("table_restore", {"table": said})]
    for name, args in calls:
        out = _as_b(name, **args)
        assert not out.get("ok") and out.get("refused") == "not_found", (name, out)
        assert "رز" not in str(out)
    _a_unchanged(t, r)


@pytest.mark.parametrize("ref", ["id", "name"])
def test_b_cannot_bring_back_as_dropped_table(world, ref):
    t, _ = world
    with active_user_profile_context(A):
        tables.drop(t["id"])
    out = _as_b("table_restore", table=t["id"] if ref == "id" else "المخزون")
    assert not out.get("ok") and out.get("refused") == "not_found", out
    with active_user_profile_context(A):
        assert tables.get(t["id"]) is None


def test_b_cannot_set_a_task_on_as_table(world):
    t, r = world
    out = _as_b("task_create", title="مخزون", instructions="نبّهني", every_minutes=60,
                check_tool="table_query", check_args={"table": t["id"]}, notify_when="ينقص")
    assert not out.get("ok")
    with active_user_profile_context(B):
        assert tools_tasks.kept_check("table_query", {"table": t["id"]}, "userB") is None
    with active_user_profile_context(B):
        assert tasks.running() == []


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_b_reaches_nothing_of_as_table_by_any_route(world, brain_db):  # noqa: F811
    from app.api.server import create_app
    t, r = world
    c = create_app(mongo_db=brain_db).test_client()
    base = f"/api/tables/{t['id']}"
    assert c.get("/api/tables", headers=_h("userB")).get_json()["tables"] == []
    for method, path, body in [("GET", base, None), ("PATCH", base, {"rename": "لي"}),
                               ("DELETE", base, None), ("GET", f"{base}/rows", None),
                               ("POST", f"{base}/rows", {"values": {"f1": "سكر"}}),
                               ("PATCH", f"{base}/rows/{r['id']}", {"add": {"f2": 1}}),
                               ("DELETE", f"{base}/rows/{r['id']}", None),
                               ("POST", f"{base}/query", {"aggregate": {"op": "sum", "field": "f2"}}),
                               ("GET", f"{base}/export", None), ("GET", f"{base}/versions", None),
                               ("POST", f"{base}/restore", {"steps": 1})]:
        out = c.open(path, method=method, json=body, headers=_h("userB"))
        assert out.status_code == 404, (method, path, out.status_code)
        assert "رز" not in out.get_data(as_text=True)
    # B's own table of the same name is his, and A's stays A's.
    made = c.post("/api/tables", json={"name": "المخزون", "fields": FIELDS}, headers=_h("userB"))
    assert made.status_code == 201 and made.get_json()["table"]["id"] != t["id"]
    _a_unchanged(t, r)
