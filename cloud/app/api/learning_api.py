"""The app's Rules and Suggestions screens (phase five), each behind its switch (404 without it,
like no such screen): `rules` for the rules, `routines` for the suggestions.

  GET    /api/rules                    {rules: [{id, text, lang, status, created_at, updated_at}], max}
  POST   /api/rules                    {text}: 201 {rule}; the same words again → 200 the one kept;
                                       400 empty | too_long; 409 full
  PATCH  /api/rules/<id>               {text?, status?: active | paused}: {rule}
  DELETE /api/rules/<id>               204
  GET    /api/suggestions              {suggestions: [{id, text, cadence, weekday, at, status, seen}],
                                        today: {offered, max}, weekly: {on, weekday, at}}
  POST   /api/suggestions/<id>/accept  {ok, id, made: {kind, id}, reply}: the same yes as in the chat
                                       (`tools_learning.suggestion_accept`); the day's cap untouched
  POST   /api/suggestions/<id>/refuse  {never?: bool}: {status}
  PUT    /api/suggestions/weekly       {on, weekday?: 1 Sunday … 7 Saturday, at?: "HH:MM"}: {weekly};
                                       400 bad_day | bad_time (`features/weekly_summary.py`)

The screen is his own: a rule added there needs no other yes. Every route is the caller's own
tenant; another user's rule or suggestion is 404. A refusal's message is `lang.say`, in his
language.
"""

from __future__ import annotations

import functools
from datetime import datetime, timezone
from typing import Any, Dict

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.brain import lang
from app.features import rules_store as R, suggestions_store as S, weekly_summary as W

_RULE_ERRORS = {"empty": 400, "too_long": 400, "full": 409, "not_saved": 503}


def _iso(value: Any) -> str:
    if not isinstance(value, datetime):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _switched(switch: str):
    """Runs in the caller's tenant, only for an account with ``switch`` on."""
    def wrap(view):
        @functools.wraps(view)
        def wrapped(*args, claims, **kwargs):
            from app.utils import flags
            if not flags.on(switch, claims.get("user_id") or ""):
                return jsonify({"error": "not_found"}), 404
            return view(*args, claims=claims, **kwargs)
        return require_tenant(wrapped)
    return wrap


def _error(code: str, phrase: str, status: int):
    return jsonify({"error": code, "message": lang.say(phrase)}), status


def _refused(exc: R.Refused):
    return _error(exc.code, f"rule_{exc.code}", _RULE_ERRORS.get(exc.code, 400))


def _rule(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], "text": row.get("text", ""), "lang": row.get("lang") or lang.AR,
            "status": row.get("status") or R.ACTIVE, "created_at": _iso(row.get("created_at")),
            "updated_at": _iso(row.get("updated_at"))}


def _suggestion(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], "text": S.text(row), "cadence": row.get("cadence"),
            "weekday": row.get("weekday"), "at": row.get("at"), "status": row.get("status"),
            "seen": len(row.get("seen") or [])}


def register_learning_api(app):
    @app.route("/api/rules", methods=["GET"])
    @_switched(R.SWITCH)
    def api_rules(claims):
        return jsonify({"rules": [_rule(r) for r in R.listed()], "max": R.MAX_RULES}), 200

    @app.route("/api/rules", methods=["POST"])
    @_switched(R.SWITCH)
    def api_rule_add(claims):
        body = request.get_json(silent=True) or {}
        try:
            saved = R.add(body.get("text"), language=lang.current(), source="app")
        except R.Refused as exc:
            return _refused(exc)
        return jsonify({"rule": _rule(saved["rule"])}), 200 if saved["exists"] else 201

    @app.route("/api/rules/<rule_id>", methods=["PATCH"])
    @_switched(R.SWITCH)
    def api_rule_change(claims, rule_id):
        if not R.get(rule_id):
            return _error("not_found", "rule_missing", 404)
        body = request.get_json(silent=True) or {}
        status = body.get("status")
        if status is not None and status not in (R.ACTIVE, R.PAUSED):
            return _error("bad_status", "rule_bad_status", 400)
        try:
            row = R.update(rule_id, text=body["text"] if "text" in body else None, status=status)
        except R.Refused as exc:
            return _refused(exc)
        if row is None:
            return _error("not_found", "rule_missing", 404)
        return jsonify({"rule": _rule(row)}), 200

    @app.route("/api/rules/<rule_id>", methods=["DELETE"])
    @_switched(R.SWITCH)
    def api_rule_delete(claims, rule_id):
        if not R.remove(rule_id):
            return _error("not_found", "rule_missing", 404)
        return "", 204

    @app.route("/api/suggestions", methods=["GET"])
    @_switched(S.SWITCH)
    def api_suggestions(claims):
        return jsonify({"suggestions": [_suggestion(r) for r in S.listed()],
                        "today": {"offered": S.offered_today(), "max": S.SUGGESTIONS_A_DAY},
                        "weekly": W.setting()}), 200

    @app.route("/api/suggestions/weekly", methods=["PUT"])
    @_switched(S.SWITCH)
    def api_weekly_summary(claims):
        body = request.get_json(silent=True) or {}
        if body.get("on") is not True:
            return jsonify({"weekly": W.turn_off()}), 200
        try:
            return jsonify({"weekly": W.set_to(body.get("weekday"), body.get("at"))}), 200
        except W.Refused as exc:
            return _error(exc.code, f"weekly_{exc.code}", 400)

    @app.route("/api/suggestions/<suggestion_id>/accept", methods=["POST"])
    @_switched(S.SWITCH)
    def api_suggestion_accept(claims, suggestion_id):
        if not S.get(suggestion_id):
            return _error("not_found", "suggestion_gone", 404)
        out = S.answer(suggestion_id, "yes")
        if not out.get("ok"):
            return jsonify({"error": "not_done", "message": out.get("reply") or lang.say("suggestion_failed")}), 409
        return jsonify({"ok": True, "id": out.get("id"), "made": out.get("made"), "reply": out.get("reply")}), 200

    @app.route("/api/suggestions/<suggestion_id>/refuse", methods=["POST"])
    @_switched(S.SWITCH)
    def api_suggestion_refuse(claims, suggestion_id):
        if not S.get(suggestion_id):
            return _error("not_found", "suggestion_gone", 404)
        never = (request.get_json(silent=True) or {}).get("never") is True
        out = S.answer(suggestion_id, "never" if never else "no")
        return jsonify({"status": out.get("status")}), 200
