"""Flask app factory: health, and every API module."""

import logging
import os
import time

from flask import Flask, jsonify, request
from flask_cors import CORS

from app.api.intake import JsonRequest, install_failures

logger = logging.getLogger(__name__)


# سقف جسم الطلب: يرفض الأجسام الضخمة (413) قبل ما تنقرا للذاكرة.
_MAX_CONTENT_LENGTH = 16 * 1024 * 1024


def create_app(*, mongo_db=None):
    app = Flask(__name__)
    app.request_class = JsonRequest
    app.config["MAX_CONTENT_LENGTH"] = _MAX_CONTENT_LENGTH
    from app.config import APP_ENV, RELEASE_ID
    _frontend = os.getenv("FRONTEND_URL", "").strip()
    if _frontend:
        _cors_origins = _frontend
    elif APP_ENV != "prod":
        _cors_origins = "*"            # dev only
    else:
        logger.error("[server] FRONTEND_URL not set in prod; CORS restricted to same-origin")
        _cors_origins = []
    CORS(app, resources={r"/api/*": {"origins": _cors_origins}})

    # What a request changes in his data is the app's doing (`blocks/events.py`); a chat
    # turn inside it says its own (`loop.run_turn`).
    from flask import g

    from app.blocks import events

    @app.before_request
    def _source_is_the_app():
        request.environ["sandy.source"] = held = events.using_source("app")
        held.__enter__()
        # When it arrived, for the chat's timing line (`utils/turn_timing`): its ``auth`` is
        # from here to the route, the token check and the account read included.
        g.arrived = time.perf_counter()

    from app.api import compat
    compat.install(app)

    @app.teardown_request
    def _source_done(_exc):
        held = request.environ.pop("sandy.source", None)
        if held is not None:
            held.__exit__(None, None, None)

    install_failures(app)

    @app.route("/health", methods=["GET"])
    def health():
        mongo_status = {"ok": False, "available": mongo_db is not None}
        if mongo_db is not None:
            try:
                mongo_db.command("ping")
                mongo_status.update(
                    {"ok": True, "database": getattr(mongo_db, "name", None)}
                )
            except Exception as exc:  # noqa: BLE001 — a health probe reports, never raises
                # Type only: this endpoint is public and driver errors name the host.
                logger.warning("[health] mongo ping failed: %s", exc)
                mongo_status["error"] = type(exc).__name__

        from app.services import schedule_runner
        ringing = schedule_runner.health()
        ok = bool(mongo_status.get("ok")) and ringing.get("ok", True)
        return jsonify({
            "ok": ok,
            # Which build is serving.
            "release": RELEASE_ID,
            "mongo": mongo_status,
            # The reminders' own ticks: a server that answers but rings nothing is not well.
            **({"schedules": ringing} if ringing else {}),
        }), (200 if ok else 503)

    from app.api.voice_ws import register_voice_ws
    register_voice_ws(app)

    from app.api.control_ws import register_control_ws
    register_control_ws(app)

    from app.api.driver_ws import register_driver_ws
    register_driver_ws(app)

    from app.api.voice_api import register_voice_api
    register_voice_api(app)

    from app.api.conversations_api import register_conversations_api
    register_conversations_api(app, mongo_db=mongo_db)

    from app.api.life_api import register_life_api
    register_life_api(app)

    from app.api.devices_api import register_devices_api
    register_devices_api(app)

    from app.api.onboarding_api import register_onboarding_api
    register_onboarding_api(app)

    from app.api.daily_nudge_api import register_daily_nudge_api
    register_daily_nudge_api(app, mongo_db=mongo_db)

    from app.api.push_api import register_push_api
    register_push_api(app)

    from app.api.features_api import register_features_api
    register_features_api(app)

    from app.api.owner_api import register_owner_api
    register_owner_api(app)
    from app.api.allowance_api import register_allowance_api
    register_allowance_api(app)

    from app.api.persona_api import register_persona_api
    register_persona_api(app)

    from app.api.subscriptions_api import register_subscriptions_api
    register_subscriptions_api(app)

    from app.api.social_auth_api import register_social_auth_api
    register_social_auth_api(app)

    from app.api.email_auth_api import register_email_auth_api
    register_email_auth_api(app)

    from app.api.account_api import register_account_api
    register_account_api(app)

    from app.api.photos_api import register_photos_api
    register_photos_api(app, mongo_db=mongo_db)

    from app.api.weather_api import register_weather_api
    register_weather_api(app)

    from app.api.firmware_api import register_firmware_api
    register_firmware_api(app)

    from app.api.blocks_api import register_blocks_api
    register_blocks_api(app)
    from app.api.attachments_api import register_attachments_api
    register_attachments_api(app)
    from app.api.settings_api import register_settings_api
    register_settings_api(app)
    from app.api.layout_api import register_layout_api
    register_layout_api(app)
    from app.api.tasks_api import register_tasks_api
    register_tasks_api(app)
    from app.api.tables_api import register_tables_api
    register_tables_api(app)
    from app.api.boards_api import register_boards_api
    register_boards_api(app)
    from app.api.browser_api import register_browser_api
    register_browser_api(app)
    from app.api.connections_api import register_connections_api
    register_connections_api(app)
    from app.api.skills_api import register_skills_api
    register_skills_api(app)
    from app.api.learning_api import register_learning_api
    register_learning_api(app)
    from app.api.jobs_api import register_jobs_api
    register_jobs_api(app)
    from app.api.people_api import register_people_api
    register_people_api(app)
    from app.api.hub_api import register_hub_api
    register_hub_api(app)
    from app.api.radio_api import register_radio_api
    register_radio_api(app)
    from app.api.listen_api import register_listen_api
    register_listen_api(app)
    from app.api.idle_api import register_idle_api
    register_idle_api(app)

    # Sign-in is Apple, Google or email (the shared owner-password /api/auth is gone).

    from app.api.agent_api import register_agent_api
    register_agent_api(app, mongo_db=mongo_db)
    from app.api.image_api import register_image_api
    register_image_api(app)

    @app.route('/')
    def index():
        from flask import redirect
        frontend = os.getenv('FRONTEND_URL', '').rstrip('/')
        if frontend:
            return redirect(frontend)
        return jsonify({'status': 'Sandy API running'}), 200

    return app
