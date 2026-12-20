"""Profile › Notifications, Profile › Support, and how he arranged his screens.

  GET/POST /api/notification-settings  {reminders, daily, proactive, quiet_start, quiet_end}
  GET/POST/DELETE /api/layout/<screen> {items, hidden}: «اليوم» (today) or Home (home) as he
                                       arranged it (`features/screen_layout`); DELETE puts it back
  POST     /api/feedback               {text, version, device, os}: a note to the team

Feedback lands in `sandy_feedback` with who sent it and from which app and device.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask import jsonify, request

from app.api.auth_handlers import require_auth
from app.db import get_db
from app.features import notify_prefs, screen_layout
from app.utils.user_profiles import active_user_profile_context, build_user_profile
from app.brain import lang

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
            changes = notify_prefs.clean(request.get_json(silent=True) or {})
        except ValueError:
            return jsonify({"error": "invalid_time", "message": lang.say("time_format")}), 400
        return jsonify(notify_prefs.save(claims.get("user_id") or "", changes)), 200

    @app.route("/api/layout/<screen>", methods=["GET", "POST", "DELETE"])
    @require_auth
    def api_layout(claims, screen):
        if screen not in screen_layout.SCREENS:
            return jsonify({"error": "unknown_screen"}), 404
        uid = claims.get("user_id") or ""
        # A guest has no devices and keeps nothing: the screen's own order.
        if claims.get("role") == "guest":
            return jsonify({"screen": screen, "items": [screen_layout.item_id("section", s)
                                                         for s in screen_layout.SECTIONS[screen]],
                            "hidden": [], "arranged": False}), 200
        # Scoped to him: a device in his layout is checked against his own devices.
        with active_user_profile_context(build_user_profile(claims)):
            if request.method == "GET":
                return jsonify(screen_layout.get(uid, screen)), 200
            if request.method == "DELETE":
                return jsonify(screen_layout.reset(uid, screen)), 200
            body = request.get_json(silent=True) or {}
            if not isinstance(body.get("items"), list):
                return jsonify({"error": "items_required"}), 400
            return jsonify(screen_layout.save(uid, screen, body["items"], body.get("hidden"))), 200

    @app.route("/api/feedback", methods=["POST"])
    @require_auth
    def api_feedback(claims):
        body = request.get_json(silent=True) or {}
        text = str(body.get("text") or "").strip()
        if not text:
            return jsonify({"error": "empty", "message": lang.say("note_empty")}), 400
        db = get_db()
        if db is None:
            return jsonify({"error": "not_saved", "message": lang.say("not_saved")}), 503
        db["sandy_feedback"].insert_one({
            "user_id": claims.get("user_id") or "",
            "text": text[:_MAX_FEEDBACK_CHARS],
            "version": str(body.get("version") or "")[:_MAX_META_CHARS],
            "device": str(body.get("device") or "")[:_MAX_META_CHARS],
            "os": str(body.get("os") or "")[:_MAX_META_CHARS],
            "created_at": datetime.now(timezone.utc),
        })
        return jsonify({"ok": True}), 200
