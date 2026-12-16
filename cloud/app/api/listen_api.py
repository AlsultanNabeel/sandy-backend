"""The app's page of listening sessions (phase eight, `features/listen_store`), behind the
``listen`` switch (404 without it, like no such route). Until 16 Dec 2026 a session could only
be reached by talking to her; the page shows the same sessions and does the same three things
through the same functions as her tools:

  GET  /api/listen                {sessions: [session]} his ended and saved sessions, newest first
  GET  /api/listen/<id>           {session: {...session, lines: [...]}} with what was heard
  POST /api/listen/<id>/save      {ok, reply} kept as a note with its summary (`listen_save`)
  POST /api/listen/<id>/discard   {ok, reply} the words gone at once (`listen_discard`)
  POST /api/listen/<id>/tasks     {which?: [n]} {ok, reply} the suggested tasks added; the press is
                                  his yes, so nothing is asked again (`listen_tasks_add`)

A session: {id, status (ended | saved), channel (robot | app), started_at, minutes, title,
summary, points, tasks: [{n, text, due, added}]}. The summary is the one kept on the session;
the page never makes one, so a session with none shows its words only.
"""
from __future__ import annotations

import functools
from datetime import datetime
from typing import Any, Dict

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.blocks import events
from app.brain import tools_listen
from app.brain.ctx import TurnCtx
from app.brain.when import aware_utc
from app.features import listen_store as LS


def _switched(view):
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not LS.offered(claims.get("user_id") or ""):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def _iso(value: Any) -> str:
    return aware_utc(value).isoformat() if isinstance(value, datetime) else ""


def session_json(row: Dict[str, Any]) -> Dict[str, Any]:
    d = LS.digest(row) or {}
    added = set(row.get("tasks_added") or [])
    return {
        "id": str(row["_id"]),
        "status": row.get("status", ""),
        "channel": row.get("channel", ""),
        "started_at": _iso(row.get("started_at")),
        "minutes": max(1, round(float(row.get("listened_s") or 0) / 60)),
        "title": d.get("title", ""),
        "summary": d.get("summary", ""),
        "points": list(d.get("points") or []),
        "tasks": [{"n": i, "text": t.get("text", ""), "due": t.get("due", ""), "added": i in added}
                  for i, t in enumerate(d.get("tasks") or [], start=1)],
    }


def _run(name: str, claims: Dict[str, Any], args: Dict[str, Any], confirmed: bool = False):
    ctx = TurnCtx(user_id=str(claims.get("user_id") or ""), source="app")
    ctx.confirmed = confirmed
    with events.using_source("app"):
        out = tools_listen.HANDLERS[name](args, ctx)
    # A refusal is 200 too, with ok false and her words, as the radio bar's (`radio_api`).
    return jsonify({"ok": bool(out.get("ok")), "reply": out.get("reply", "")}), 200


def register_listen_api(app):
    @app.route("/api/listen", methods=["GET"])
    @_switched
    def api_listen_sessions(claims):
        return jsonify({"sessions": [session_json(r) for r in LS.recent()]}), 200

    @app.route("/api/listen/<listen_id>", methods=["GET"])
    @_switched
    def api_listen_session(claims, listen_id):
        row = LS.get(listen_id)
        if row is None or row.get("status") not in (LS.ENDED, LS.SAVED):
            return jsonify({"error": "not_found"}), 404
        return jsonify({"session": {**session_json(row), "lines": LS.lines(row)}}), 200

    @app.route("/api/listen/<listen_id>/save", methods=["POST"])
    @_switched
    def api_listen_save(claims, listen_id):
        return _run("listen_save", claims, {"listen_id": listen_id})

    @app.route("/api/listen/<listen_id>/discard", methods=["POST"])
    @_switched
    def api_listen_discard(claims, listen_id):
        return _run("listen_discard", claims, {"listen_id": listen_id})

    @app.route("/api/listen/<listen_id>/tasks", methods=["POST"])
    @_switched
    def api_listen_tasks(claims, listen_id):
        body = request.get_json(silent=True) or {}
        which = body.get("which") if isinstance(body.get("which"), list) else []
        return _run("listen_tasks_add", claims, {"listen_id": listen_id, "which": which}, confirmed=True)
