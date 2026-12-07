"""The app's Skills screen, behind the `skills` switch (404 without it, like no such screen).

  GET    /api/skills                     {skills: [{id, name, description, status, version,
                                          successes, last_used_at, tools, blocked}], auto}
  GET    /api/skills/<id>                the skill whole: its current words, each step with its
                                          tool in people's words and `blocked` here, and versions:
                                          [{version, at, author, reason, restored_from}]
  GET    /api/skills/<id>/versions/<n>   an older version's words, read only
  POST   /api/skills/<id>/activate       a draft turned on (his button is his yes): activated_by screen
  POST   /api/skills/<id>/pause | /resume
  POST   /api/skills/<id>/rollback       {version}: a new version copied from it
  DELETE /api/skills/<id>                the skill and every version of it
  PUT    /api/skills/settings            {auto}: a draft may turn on by itself after two clean trials

Every route is the caller's own tenant; another user's skill is 404. Editing the words is by
talk only for now (an on-screen editor is later). Every change tells his phones (`skills` sync).
"""

from __future__ import annotations

import functools
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.brain import lang, tools_skills
from app.features import skill_store as S

logger = logging.getLogger(__name__)


def _iso(value: Any) -> str:
    if not isinstance(value, datetime):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _switched(view):
    """Runs in the caller's tenant, only for an account with the switch on."""
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not tools_skills.offered(claims.get("user_id") or ""):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def _missing():
    return jsonify({"error": "not_found", "message": lang.say("skill_missing")}), 404


def _words(words: Dict[str, Any], allowed) -> Dict[str, Any]:
    steps = words.get("steps") or []
    stop = tools_skills.blocked(steps, allowed)
    return {"version": words.get("version"), "description": words.get("description", ""),
            "when_to_use": words.get("when_to_use", ""), "pitfalls": words.get("pitfalls") or [],
            "check": words.get("check", ""), "at": _iso(words.get("at")),
            "steps": [{"text": s["text"], "tool": s.get("tool"),
                       "tool_said": tools_skills.tool_said(s["tool"]) if s.get("tool") else "",
                       "blocked": i in stop} for i, s in enumerate(steps)]}


def _row(r: Dict[str, Any], allowed) -> Dict[str, Any]:
    words = S.version(r["_id"]) or {}
    return {"id": r["_id"], "name": r.get("name", ""), "description": r.get("description", ""),
            "status": r.get("status"), "version": r.get("current"), "successes": r.get("successes", 0),
            "last_used_at": _iso(r.get("last_used_at")), "activated_by": r.get("activated_by"),
            "tools": [tools_skills.tool_said(t) for t in r.get("tools") or []],
            "blocked": len(tools_skills.blocked(words.get("steps") or [], allowed))}


def _failed(exc: S.SkillError):
    slots = {k: lang.number(v) for k, v in exc.slots.items() if k != "field"}
    key = f"skill_{exc.code}" if exc.code in ("version_gone", "no_older", "is_current") else "skill_not_saved"
    return jsonify({"error": exc.code, "message": lang.say(key, **slots)}), 400


def register_skills_api(app):
    @app.route("/api/skills", methods=["GET"])
    @_switched
    def api_skills_list(claims):
        allowed = tools_skills.allowed_here(claims["user_id"])
        return jsonify({"skills": [_row(r, allowed) for r in S.all_skills()],
                        "auto": S.auto_allowed(claims["user_id"])}), 200

    @app.route("/api/skills/<skill_id>", methods=["GET"])
    @_switched
    def api_skill(claims, skill_id):
        row = S.get(skill_id)
        if not row:
            return _missing()
        allowed = tools_skills.allowed_here(claims["user_id"])
        return jsonify({**_row(row, allowed), **_words(S.version(skill_id) or {}, allowed),
                        "version": row.get("current"),
                        "versions": [{**v, "at": _iso(v.get("at"))} for v in S.versions(skill_id)]}), 200

    @app.route("/api/skills/<skill_id>/versions/<int:n>", methods=["GET"])
    @_switched
    def api_skill_version(claims, skill_id, n):
        words = S.version(skill_id, n) if S.get(skill_id) else None
        if not words:
            return _missing()
        return jsonify(_words(words, tools_skills.allowed_here(claims["user_id"]))), 200

    @app.route("/api/skills/<skill_id>/activate", methods=["POST"])
    @_switched
    def api_skill_activate(claims, skill_id):
        if not S.get(skill_id):
            return _missing()
        S.activate(skill_id, by_yes=True, via="screen")
        return jsonify({"ok": True}), 200

    @app.route("/api/skills/<skill_id>/pause", methods=["POST"])
    @_switched
    def api_skill_pause(claims, skill_id):
        return jsonify({"ok": True}) if S.set_status(skill_id, S.PAUSED) else _missing()

    @app.route("/api/skills/<skill_id>/resume", methods=["POST"])
    @_switched
    def api_skill_resume(claims, skill_id):
        row = S.get(skill_id)
        if not row:
            return _missing()
        S.set_status(skill_id, S.ACTIVE if row.get("activated_by") else S.DRAFT)
        return jsonify({"ok": True}), 200

    @app.route("/api/skills/<skill_id>/rollback", methods=["POST"])
    @_switched
    def api_skill_rollback(claims, skill_id):
        if not S.get(skill_id):
            return _missing()
        to = (request.get_json(silent=True) or {}).get("version")
        try:
            out = S.restore(skill_id, int(to) if to is not None else None, by_yes=True)
        except (TypeError, ValueError) as exc:
            if isinstance(exc, S.SkillError):
                return _failed(exc)
            return jsonify({"error": "bad_version", "message": lang.say("skill_not_saved")}), 400
        return jsonify({"ok": True, **out}), 200

    @app.route("/api/skills/<skill_id>", methods=["DELETE"])
    @_switched
    def api_skill_delete(claims, skill_id):
        return jsonify({"ok": True}) if S.remove(skill_id) else _missing()

    @app.route("/api/skills/settings", methods=["PUT"])
    @_switched
    def api_skills_settings(claims):
        auto = (request.get_json(silent=True) or {}).get("auto")
        if not isinstance(auto, bool):
            return jsonify({"error": "bad_auto", "message": lang.say("skill_bad_auto")}), 400
        S.set_auto(claims["user_id"], auto)
        return jsonify({"ok": True, "auto": auto}), 200
