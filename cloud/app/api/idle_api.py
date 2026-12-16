"""The app's page for her moves between tasks (`features/idle_life`), behind the ``idle_life``
switch (404 without it, like no such route). The same settings the chat and the call reach
through `idle_moves`, `birthday_set` and `coming_home`, so every place shows the same thing:

  GET    /api/idle            {on, pace, paces, muted_until, birthday, coming, days, robot,
                               moves: [{name, label, day, unlocked}], moments}
  PATCH  /api/idle            {on?, pace?, mute_minutes?, unmute?, talk?}: the page as it stands now
  POST   /api/idle/play       {move?}: {ok, move, reply}; 400 {error: unknown|locked|no_robot}
  POST   /api/idle/try        {moment}: one of her moments now (`idle_life.MOMENTS`), to see it;
                              400 {error: unknown|empty|no_robot}
  PUT    /api/idle/birthday   {month, day}; DELETE forgets it
  POST   /api/idle/coming     {state: on_way|arrived|cancel, minutes?}
"""
from __future__ import annotations

import functools
from typing import Any, Dict

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.blocks import events
from app.brain import lang, tools_idle
from app.brain.ctx import TurnCtx
from app.features import idle_life


def _switched(view):
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not idle_life.offered(claims.get("user_id") or ""):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def _iso(dt) -> Any:
    return dt.isoformat() if dt else None


def _page(user_id: str) -> Dict[str, Any]:
    got = idle_life.settings(user_id)
    coming = got["coming"]
    return {**got, "muted_until": _iso(got["muted_until"]),
            "coming": {"at": _iso(coming["at"]), "eta": _iso(coming["eta"])} if coming else None,
            "moves": [{"name": m["name"], "label": lang.say(f"idle_move_{m['name']}"),
                       "day": m["day"], "unlocked": m["unlocked"]} for m in got["moves"]]}


def _tool(name: str, user_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
    with events.using_source("app"):
        return tools_idle.HANDLERS[name](args, TurnCtx(user_id=user_id, source="app"))


def _answer(out: Dict[str, Any]):
    if out.get("ok"):
        return jsonify(out), 200
    return jsonify({"ok": False, "error": out.get("error") or "bad_request"}), 400


def register_idle_api(app):
    @app.route("/api/idle", methods=["GET"])
    @_switched
    def api_idle(claims):
        return jsonify(_page(str(claims.get("user_id") or ""))), 200

    @app.route("/api/idle", methods=["PATCH"])
    @_switched
    def api_idle_set(claims):
        body = request.get_json(silent=True) or {}
        on = body.get("on")
        try:
            idle_life.configure(on=bool(on) if on is not None else None,
                                pace=body.get("pace") if body.get("pace") is not None else None,
                                mute_minutes=body.get("mute_minutes"),
                                unmute=bool(body.get("unmute")),
                                talk=bool(body["talk"]) if body.get("talk") is not None else None)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "bad_value"}), 400
        return jsonify(_page(str(claims.get("user_id") or ""))), 200

    @app.route("/api/idle/play", methods=["POST"])
    @_switched
    def api_idle_play(claims):
        body = request.get_json(silent=True) or {}
        args = {"action": "play", "move": str(body.get("move") or "")}
        return _answer(_tool("idle_moves", str(claims.get("user_id") or ""), args))

    @app.route("/api/idle/try", methods=["POST"])
    @_switched
    def api_idle_try(claims):
        body = request.get_json(silent=True) or {}
        args = {"action": "try", "moment": str(body.get("moment") or "")}
        return _answer(_tool("idle_moves", str(claims.get("user_id") or ""), args))

    @app.route("/api/idle/birthday", methods=["PUT"])
    @_switched
    def api_idle_birthday(claims):
        body = request.get_json(silent=True) or {}
        return _answer(_tool("birthday_set", str(claims.get("user_id") or ""),
                             {"month": body.get("month"), "day": body.get("day")}))

    @app.route("/api/idle/birthday", methods=["DELETE"])
    @_switched
    def api_idle_birthday_forget(claims):
        return _answer(_tool("birthday_set", str(claims.get("user_id") or ""), {"clear": True}))

    @app.route("/api/idle/coming", methods=["POST"])
    @_switched
    def api_idle_coming(claims):
        body = request.get_json(silent=True) or {}
        return _answer(_tool("coming_home", str(claims.get("user_id") or ""),
                             {"state": body.get("state"), "minutes": body.get("minutes")}))
