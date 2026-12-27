"""Profile › Notifications, Profile › Support, and the chat's «reply on the robot» button.

  GET/POST /api/notification-settings  {reminders, daily, proactive, quiet_start, quiet_end}
  POST     /api/feedback               {text, version, device, os}: a note to the team
  GET/POST /api/robot-voice            {on}: {on, ready, why}: her replies spoken by the robot
           (`features/robot_voice`); ``ready`` false with ``why`` (none|old|offline|on_call)
           when no robot can speak now, and the replies stay on the phone meanwhile

Feedback lands in `sandy_feedback` with who sent it and from which app and device.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask import jsonify, request

from app.api.auth_handlers import require_auth
from app.db import get_db
from app.features import notify_prefs, robot_voice
from app.brain import lang
from app.utils.tenant_db import scoped_for

_MAX_FEEDBACK_CHARS = 4000
_MAX_META_CHARS = 80


def register_settings_api(app):
    @app.route("/api/notification-settings", methods=["GET"])
    @require_auth
    def api_notification_settings(claims):
        return jsonify(notify_prefs.get(claims.get("user_id") or "")), 200

    @app.route("/api/notification-settings", methods=["POST"])
    @require_auth
    def api_notification_settings_save(claims):
        try:
            changes = notify_prefs.clean(request.get_json(silent=True) or {}, claims.get("user_id") or "")
        except ValueError as exc:
            why = str(exc)
            return jsonify({"error": "invalid_time" if why == "time_format" else why, "message": lang.say(why)}), 400
        return jsonify(notify_prefs.save(claims.get("user_id") or "", changes)), 200

    def _robot_voice(user_id: str):
        on = robot_voice.wanted(user_id)
        node_id, why = robot_voice.robot(user_id) if on else (None, "")
        return jsonify({"on": on, "ready": bool(node_id), "why": why}), 200

    @app.route("/api/robot-voice", methods=["GET"])
    @require_auth
    def api_robot_voice(claims):
        return _robot_voice(claims.get("user_id") or "")

    @app.route("/api/robot-voice", methods=["POST"])
    @require_auth
    def api_robot_voice_save(claims):
        user_id = claims.get("user_id") or ""
        on = (request.get_json(silent=True) or {}).get("on")
        if not isinstance(on, bool):
            return jsonify({"error": "bad_request"}), 400
        if not robot_voice.set_wanted(user_id, on):
            return jsonify({"error": "not_saved", "message": lang.say("not_saved")}), 503
        return _robot_voice(user_id)

    @app.route("/api/feedback", methods=["POST"])
    @require_auth
    def api_feedback(claims):
        body = request.get_json(silent=True) or {}
        text = str(body.get("text") or "").strip()
        if not text:
            return jsonify({"error": "empty", "message": lang.say("note_empty")}), 400
        if len(text) > _MAX_FEEDBACK_CHARS:
            return jsonify({"error": "too_long", "message": lang.say("note_too_long", n=_MAX_FEEDBACK_CHARS)}), 400
        notes = scoped_for(get_db(), claims.get("user_id"), "sandy_feedback")
        if notes is None:
            return jsonify({"error": "not_saved", "message": lang.say("not_saved")}), 503
        notes.insert_one({
            "text": text,
            "version": str(body.get("version") or "")[:_MAX_META_CHARS],
            "device": str(body.get("device") or "")[:_MAX_META_CHARS],
            "os": str(body.get("os") or "")[:_MAX_META_CHARS],
            "created_at": datetime.now(timezone.utc),
        })
        return jsonify({"ok": True}), 200
