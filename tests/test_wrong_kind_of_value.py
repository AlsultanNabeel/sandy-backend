"""A value of the wrong kind, or past what a database holds, is his request's fault: refused with
400, nothing written, never the server's error."""
from __future__ import annotations

import pytest
from brain_fakes import brain_db  # noqa: F401
from test_tables_api import TID, _h, _made, _row, c  # noqa: F401


@pytest.mark.parametrize("method, path, body", [
    ("PATCH", f"/api/tables/{TID}", {"add_fields": 5}), ("PATCH", f"/api/tables/{TID}", {"add_fields": "نص"}),
    ("PATCH", f"/api/tables/{TID}", {"add_fields": [1]}), ("PATCH", f"/api/tables/{TID}", {"rename_fields": [1]}),
    ("PATCH", f"/api/tables/{TID}", {"options": {"a": 1}}), ("PATCH", f"/api/tables/{TID}", {"drop_fields": 5}),
    ("POST", f"/api/tables/{TID}/rows", {"values": 5}), ("POST", f"/api/tables/{TID}/query", {"where": True}),
    ("POST", f"/api/tables/{TID}/query", {"sort": -1}), ("GET", f"/api/tables/{TID}/rows?where=5", None),
    ("POST", "/api/devices", {"name": 5}), ("POST", "/api/devices", {"name": "ضو", "label": [1]}),
    ("POST", "/api/devices", {"name": "ضو", "control_type": {"a": 1}}),
    ("POST", "/api/devices/tv/ir-learn", {"button": 5, "code": "x"}), ("PATCH", "/api/nodes/n1", {"label": True}),
    ("POST", "/api/life/scenes", {"name": "نوم", "actions": "نص"}),
    ("POST", "/api/life/scenes/actions", {"name": "نوم", "actions": [1]})])
def test_a_value_of_the_wrong_kind_is_refused(c, method, path, body):  # noqa: F811
    _made(c)
    r = c.open(path, method=method, json=body, headers=_h())
    assert r.status_code == 400 and r.get_json()["error"] != "server_error"


def test_a_row_is_added_to_by_numbers_only(c):  # noqa: F811
    _made(c)
    rid = _row(c, "حليب", 3).get_json()["row"]["id"]
    r = c.patch(f"/api/tables/{TID}/rows/{rid}", json={"add": 5}, headers=_h())
    assert r.status_code == 400


def test_a_scene_keeps_its_actions_when_what_came_is_no_list(c):  # noqa: F811
    actions = [{"device": "light", "value": "on"}]
    assert c.post("/api/life/scenes", json={"name": "نوم", "actions": actions}, headers=_h()).status_code == 200
    assert c.post("/api/life/scenes/actions", json={"name": "نوم", "actions": "نص"}, headers=_h()).status_code == 400
    [kept] = c.get("/api/life/scenes", headers=_h()).get_json()["items"]
    assert kept["actions"]


@pytest.mark.parametrize("raises", [OverflowError("8-byte ints"), RecursionError()])
def test_a_number_or_a_nesting_past_what_can_be_held_is_refused(c, monkeypatch, raises):  # noqa: F811
    from app.features import scene_store

    def past(*a, **kw):
        raise raises
    monkeypatch.setattr(scene_store, "add_scene", past)
    r = c.post("/api/life/scenes", json={"name": "نوم"}, headers=_h())
    assert r.status_code == 400 and r.get_json() == {"error": "invalid_request"}
