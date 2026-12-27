"""His tables in the app, behind the `tables` switch (404 without it, like no such screen).

  GET    /api/tables                          {tables: [{id, name, fields, key_field, rows, rev,
                                               version, updated_at}]}
  POST   /api/tables                          {id?, name, fields, key_field?}: made from the app's
                                               screen (the screen is his yes); the same id again
                                               gives back the table it made. 201 {table}
  GET    /api/tables/deleted                  {tables: [{id, name, rows, deleted_at, until}]}: those
                                               that can still come back, newest first
  POST   /api/tables/<id>/undelete            {table}: back with its rows; the same again changes
                                               nothing; 409 when its name was taken since
  GET    /api/tables/<id>                     {table} with its `rev` (what a page asks in phase four)
  PATCH  /api/tables/<id>                     {rename?, add_fields?, rename_fields?, drop_fields?,
                                               options?, key_field?}: the version before is kept
  DELETE /api/tables/<id>                     soft: back within seven days by an undo
  GET    /api/tables/<id>/rows                ?where=&sort= (JSON, as `table_query`) &limit=&cursor=:
                                               {rows: [{id, text, values}], count, next?}
  POST   /api/tables/<id>/rows                {id?, values: {field id: value}}: 201 {row}; the
                                               same id again gives back the row it made
  PATCH  /api/tables/<id>/rows/<rid>          {set?: {field id: value}, add?: {field id: number}}
  DELETE /api/tables/<id>/rows/<rid>          the row (kept seven days for an undo)
  POST   /api/tables/<id>/query               `table_query` itself: {where, sort, limit, columns,
                                               aggregate}
  GET    /api/tables/<id>/export?format=csv   the file, named after the table
  GET    /api/tables/<id>/versions            {fields: [version], rows: [change]}
  POST   /api/tables/<id>/restore             {steps}: back that many requests, each whole (the app asks first)

A refused value is 400 {error: its code, message: its sentence in his language}; another user's
table or row is 404, since every read is his own (`scoped`).
"""

from __future__ import annotations

import functools
import json
import re
from datetime import date, datetime, timezone
from typing import Any, Dict, Mapping, Optional
from urllib.parse import quote

from flask import Response, jsonify, request

from app.api._common import flagged
from app.blocks import table_query, table_versions, tables
from app.blocks.table_fields import TableError
from app.brain import lang

_CLIENT_ID = re.compile(r"^[0-9a-f]{32}$")
_STATUS = {"not_found": 404, "busy": 503, "exists": 409}
_PAGE = 100


def _switched(view):
    """Runs in the caller's tenant, only for an account with the switch on."""
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        try:
            return view(*args, claims=claims, **kwargs)
        except TableError as exc:
            return jsonify({"error": exc.code, "message": exc.message()}), _STATUS.get(exc.kind, 400)
    return flagged(tables.SWITCH)(wrapped)


def _json(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json(v) for v in value]
    return value


def _shown(t: Mapping[str, Any]) -> Dict[str, Any]:
    return _json({k: t.get(k) for k in ("id", "name", "fields", "key_field", "pinned", "rows", "rev",
                                        "version", "updated_at")})


def _table(table_id: str) -> Dict[str, Any]:
    t = tables.get(table_id)
    if t is None:
        raise TableError("missing", said="", tables="")
    return t


def _row_of(t: Mapping[str, Any], row_id: str) -> Dict[str, Any]:
    r = tables.row(t, row_id)
    if r is None:
        raise TableError("no_row", said="")
    return r


def _body() -> Dict[str, Any]:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _shaped(body: Mapping[str, Any], lists=(), maps=()) -> Mapping[str, Any]:
    """``body``, its ``lists`` lists of objects and its ``maps`` objects when they are given."""
    for key in lists:
        given = body.get(key)
        if given and not (isinstance(given, list) and all(isinstance(one, dict) for one in given)):
            raise TableError("bad_request")
    for key in maps:
        if body.get(key) and not isinstance(body[key], dict):
            raise TableError("bad_request")
    return body


def _client_id(body: Mapping[str, Any]) -> Optional[str]:
    value = body.get("id")
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not _CLIENT_ID.match(value):
        raise TableError("bad_request")
    return value


def _arg(name: str) -> Any:
    raw = request.args.get(name)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise TableError("bad_request") from None


def _changed(table_id: str, wanted: Dict[str, Any]) -> Dict[str, Any]:
    """The table after the change. The same change sent twice at once: the second finds it made."""
    try:
        return tables.change(table_id, **wanted)
    except TableError as exc:
        now = tables.get(table_id)
        if exc.code != "busy" or now is None or wanted.get("add_fields"):
            raise
        plan = tables.plan_change(now, **wanted)
        if any(plan[k] != now.get(k) for k in ("name", "fields", "key_field", "pinned")):
            raise
        return now


def _whole_number(raw: Any, default: int) -> int:
    try:
        return max(0, int(raw)) if raw not in (None, "") else default
    except (TypeError, ValueError):
        raise TableError("bad_request") from None


def register_tables_api(app):
    @app.route("/api/tables", methods=["GET"])
    @_switched
    def api_tables_list(claims):
        return jsonify({"tables": [_shown(t) for t in tables.all_tables()]}), 200

    @app.route("/api/tables", methods=["POST"])
    @_switched
    def api_table_create(claims):
        body = _body()
        made = tables.create(body.get("name"), body.get("fields"), body.get("key_field"),
                             doc_id=_client_id(body), language=lang.current(), pinned=body.get("pinned"))
        return jsonify({"table": _shown(made)}), 201

    @app.route("/api/tables/deleted", methods=["GET"])
    @_switched
    def api_tables_deleted(claims):
        return jsonify({"tables": [_json({"id": t["id"], "name": t["name"], "rows": t["rows"],
                                          "deleted_at": t["deleted_at"], "until": t["expire_at"]})
                                   for t in tables.dropped()]}), 200

    @app.route("/api/tables/<table_id>/undelete", methods=["POST"])
    @_switched
    def api_table_undelete(claims, table_id):
        return jsonify({"table": _shown(table_versions.undrop(table_id))}), 200

    @app.route("/api/tables/<table_id>", methods=["GET"])
    @_switched
    def api_table_get(claims, table_id):
        return jsonify({"table": _shown(_table(table_id))}), 200

    @app.route("/api/tables/<table_id>", methods=["PATCH"])
    @_switched
    def api_table_change(claims, table_id):
        _table(table_id)
        body = _shaped(_body(), lists=("add_fields", "rename_fields", "options"))
        if not isinstance(body.get("drop_fields") or [], list):
            raise TableError("bad_request")
        keys = ("rename", "add_fields", "rename_fields", "drop_fields", "options", "key_field", "pinned")
        if not any(body.get(k) for k in keys):
            raise TableError("bad_request")
        return jsonify({"table": _shown(_changed(table_id, {k: body.get(k) for k in keys}))}), 200

    @app.route("/api/tables/<table_id>", methods=["DELETE"])
    @_switched
    def api_table_drop(claims, table_id):
        _table(table_id)
        tables.drop(table_id)
        return jsonify({"ok": True}), 200

    @app.route("/api/tables/<table_id>/rows", methods=["GET"])
    @_switched
    def api_table_rows(claims, table_id):
        t = _table(table_id)
        found = table_query.select(t, _shaped({"where": _arg("where") or [], "sort": _arg("sort") or []},
                                              lists=("where", "sort")))
        start = _whole_number(request.args.get("cursor"), 0)
        limit = min(_whole_number(request.args.get("limit"), _PAGE) or _PAGE, _PAGE)
        out: Dict[str, Any] = {"rows": found["rows"][start:start + limit], "count": found["count"]}
        if start + limit < found["count"]:
            out["next"] = str(start + limit)
        return jsonify(_json(out)), 200

    @app.route("/api/tables/<table_id>/rows", methods=["POST"])
    @_switched
    def api_table_row_add(claims, table_id):
        t = _table(table_id)
        body = _shaped(_body(), maps=("values",))
        row_id = _client_id(body)
        try:
            done = tables.add_rows(t, [body.get("values") or {}], ids=[row_id], anyway=True)
        except TableError:
            # The same row sent twice at once: the other one made it.
            made = tables.row(t, row_id) if row_id else None
            if made is None:
                raise
            done = {"added": [], "existing": [made]}
        made = (done["added"] or done["existing"])[0]
        return jsonify({"row": _json(made)}), 201 if done["added"] else 200

    @app.route("/api/tables/<table_id>/rows/<row_id>", methods=["PATCH"])
    @_switched
    def api_table_row_change(claims, table_id, row_id):
        t = _table(table_id)
        _row_of(t, row_id)
        body = _shaped(_body(), maps=("set", "add"))
        if not body.get("set") and not body.get("add"):
            raise TableError("bad_request")
        after = tables.update_rows(t, [row_id], set_values=body.get("set"), add_values=body.get("add"))
        return jsonify({"row": _json(after[0])}), 200

    @app.route("/api/tables/<table_id>/rows/<row_id>", methods=["DELETE"])
    @_switched
    def api_table_row_delete(claims, table_id, row_id):
        t = _table(table_id)
        _row_of(t, row_id)
        tables.delete_rows(t, [row_id])
        return jsonify({"ok": True}), 200

    @app.route("/api/tables/<table_id>/query", methods=["POST"])
    @_switched
    def api_table_query(claims, table_id):
        t = _table(table_id)
        body = _shaped(_body(), lists=("where", "sort"))
        spec = {k: body[k] for k in ("where", "sort", "limit", "columns", "aggregate") if body.get(k)}
        return jsonify(_json(table_query.select(t, spec))), 200

    @app.route("/api/tables/<table_id>/export", methods=["GET"])
    @_switched
    def api_table_export(claims, table_id):
        t = _table(table_id)
        if (request.args.get("format") or "csv") != "csv":
            raise TableError("bad_request")
        name = quote(f"{t['name']}.csv")
        return Response(tables.export_csv(t), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=\"table.csv\"; "
                                                        f"filename*=UTF-8''{name}"})

    @app.route("/api/tables/<table_id>/versions", methods=["GET"])
    @_switched
    def api_table_versions(claims, table_id):
        return jsonify(_json(table_versions.versions(_table(table_id)))), 200

    @app.route("/api/tables/<table_id>/restore", methods=["POST"])
    @_switched
    def api_table_restore(claims, table_id):
        # A dropped table is found by its id here too: a step back is how it comes back.
        if not table_versions.restore_plan(table_id, 1):
            raise TableError("no_old_version")
        steps = min(_whole_number(_body().get("steps"), 1) or 1, 20)
        back = table_versions.restore(table_id, steps)
        return jsonify({"restored": len(back), "table": _shown(tables.get(table_id) or {"id": table_id})}), 200
