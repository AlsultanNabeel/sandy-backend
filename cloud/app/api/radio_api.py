"""The app's radio bar and the owner's radio page (phase six, `features/radio_store`), behind the
``radio`` switch (404 without it, like no such route):

  GET  /api/radio/now       {now: {station, where, gain, stop_at, state, rev} | null, favorite}
  POST /api/radio           {action: stop|next|louder|quieter|volume|sleep|sleep_cancel|
                             favorite_save|favorite_play, value?, minutes?}: {ok, reply, radio?}
                            through the same function as `radio_control`, not through the chat
  POST /api/radio/event     {event: "dead", uuid}: the phone found a station dead; marked on its
                            health row, and the next station handed back when its backups are spent

The owner's (accounts in SANDY_OWNER_ACCOUNTS; anyone else 404):

  GET  /api/owner/radio/health   {stations: [...]} the curated stations and their backups
  POST /api/owner/radio/check    202: the health check runs now, in the background
  POST /api/owner/radio/kill     the playing station dies, to watch it move on (``dev_tools`` too)
"""
from __future__ import annotations

import functools

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.api.metering import is_owner_account
from app.blocks import events
from app.brain import lang, tools_radio
from app.brain.ctx import TurnCtx
from app.features import radio_health
from app.features import radio_store as R
from app.utils import flags

_BAR = ("stop", "next", "louder", "quieter", "volume", "sleep", "sleep_cancel", "favorite_save",
        "favorite_play")


def _switched(view):
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not R.offered(claims.get("user_id") or ""):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def _owner(view):
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not is_owner_account(str(claims.get("user_id") or "")):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def _control(user_id: str, args: dict) -> dict:
    with events.using_source("app"):
        return tools_radio.radio_control(args, TurnCtx(user_id=user_id, source="app"))


def register_radio_api(app):
    @app.route("/api/radio/now", methods=["GET"])
    @_switched
    def api_radio_now(claims):
        row = R.row()
        now = R.playing(row)
        fav = row.get("favorite") or None
        return jsonify({"now": {**tools_radio.payload(row, "play"), "state": R.PLAYING} if now else None,
                        "favorite": {"name": fav.get("name", ""), "uuid": fav.get("uuid", "")} if fav else None}), 200

    @app.route("/api/radio", methods=["POST"])
    @_switched
    def api_radio(claims):
        body = request.get_json(silent=True) or {}
        action = str(body.get("action") or "")
        if action not in _BAR:
            return jsonify({"error": "bad_action", "message": lang.say("radio_bad_action")}), 400
        out = _control(str(claims.get("user_id") or ""), {"action": action, "value": body.get("value"),
                                                          "minutes": body.get("minutes")})
        return jsonify({k: out[k] for k in ("ok", "reply", "radio") if k in out}), 200

    @app.route("/api/radio/event", methods=["POST"])
    @_switched
    def api_radio_event(claims):
        body = request.get_json(silent=True) or {}
        if body.get("event") != "dead":
            return jsonify({"error": "bad_event"}), 400
        radio_health.note_phone_dead(str(body.get("uuid") or ""))
        playing = R.playing()
        if not playing or playing.get("where") != R.PHONE:
            return jsonify({"ok": True, "radio": None}), 200
        out = _control(str(claims.get("user_id") or ""), {"action": "next"})
        return jsonify({"ok": True, "radio": out.get("radio"), "reply": out.get("reply", "")}), 200

    @app.route("/api/owner/radio/health", methods=["GET"])
    @_owner
    def api_owner_radio_health(claims):
        return jsonify({"stations": radio_health.report()}), 200

    @app.route("/api/owner/radio/check", methods=["POST"])
    @_owner
    def api_owner_radio_check(claims):
        from app.utils.thread_pool import submit_background
        submit_background(radio_health.check_all, _label="radio_health")
        return jsonify({"ok": True}), 202

    @app.route("/api/owner/radio/kill", methods=["POST"])
    @_owner
    def api_owner_radio_kill(claims):
        uid = str(claims.get("user_id") or "")
        if not (flags.on("dev_tools", uid) and R.offered(uid)):
            return jsonify({"error": "not_found"}), 404
        playing = R.playing()
        if not playing:
            return jsonify({"ok": False, "error": "nothing"}), 409
        R.kill()
        return jsonify({"ok": True, "where": playing.get("where")}), 200
