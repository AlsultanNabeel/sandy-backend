"""POST /api/voice/tts: Sandy's Gemini voice as WAV, for the app's lip-synced playback.
GET/POST /api/voice/enroll: whether she knows the owner's voice; start learning it from
the robot's next turns (the print must come from the mic it is checked against)."""

from __future__ import annotations

from flask import Response, jsonify, request

from app.api.auth_handlers import require_auth, require_tenant
from app.brain import lang
from app.utils.user_profiles import active_user_profile_context, as_user


def _wav_seconds(audio: bytes) -> float:
    """How long a WAV plays (0 when it does not read as one)."""
    import io
    import wave

    try:
        with wave.open(io.BytesIO(audio)) as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except (wave.Error, EOFError):
        return 0.0


# About how fast she reads, to take a read-aloud's seconds before it is made.
_CHARS_PER_S = 14


def register_voice_api(app) -> None:

    @app.route("/api/voice/tts", methods=["POST"])
    @require_auth
    def api_voice_tts(claims):
        body = request.get_json(silent=True) or {}
        from app.features.robot_voice import speakable

        text = speakable(str(body.get("text") or ""))
        mood = str(body.get("mood") or "neutral").strip() or "neutral"
        if not text:
            return jsonify({"error": "text_required"}), 400

        # حد أمان للطول: التطبيق بيبعت الرد الطويل على قطع أقصر من هيك.
        text = text[:1200]

        # Read aloud counts against the same minutes as a call.
        from app.api.metering import limit_response, take_voice_seconds
        from app.features import allowance
        from app.features.usage_store import add_voice_seconds

        uid = str(claims.get("user_id") or "")
        if allowance.over(uid):
            return jsonify(limit_response(allowance.CODE)), 429
        # Taken before the speech is made, and put right by its real length after.
        taken = len(text) / _CHARS_PER_S
        if uid and not take_voice_seconds(uid, taken):
            return jsonify(limit_response("call_minutes_exceeded")), 429

        from app.features import trace_store
        from app.integrations.gemini_tts import synthesize_voice_with_gemini

        audio = None
        try:
            # In his profile: she reads in his dialect's accent (`gemini_tts._style`).
            with active_user_profile_context(as_user(uid)), trace_store.background(uid, "read_aloud"):
                audio = synthesize_voice_with_gemini(text, mood=mood)
        finally:
            add_voice_seconds(uid, (_wav_seconds(audio) if audio else 0) - taken)
        if not audio:
            return jsonify({"error": "tts_unavailable", "message": lang.say("read_aloud_failed")}), 503

        return Response(audio, mimetype="audio/wav")

    @app.route("/api/voice/enroll", methods=["GET"])
    @require_tenant
    def api_voice_enroll_status(claims):
        from app.features import speaker_id

        uid = str(claims.get("user_id") or "")
        state = speaker_id.profile_state(uid)
        # A print that no longer reads is not «she knows you»: the app offers to learn it again.
        return jsonify({"enrolled": state in ("ok", "error"),
                        "needs_relearn": state == "unreadable",
                        "collecting": speaker_id.enrollment_progress(uid),
                        "needed": speaker_id.ENROLL_CLIPS}), 200

    @app.route("/api/voice/enroll", methods=["POST"])
    @require_tenant
    def api_voice_enroll_start(claims):
        from app.features import speaker_id

        if not speaker_id.is_available():
            return jsonify({"error": "unavailable",
                            "message": lang.say("voice_id_off")}), 503
        if not speaker_id.start_enrollment(str(claims.get("user_id") or "")):
            return jsonify({"error": "not_saved"}), 503
        return jsonify({"ok": True, "needed": speaker_id.ENROLL_CLIPS}), 200
