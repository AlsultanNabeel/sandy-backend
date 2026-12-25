"""The app's Services screen, behind the `connections` switch (404 without it, like no such screen).

  GET    /api/connections            {services: [{key, name, status, own, manage?}]}, the ones he connected
                                     (status on | expired); {groups: [{key, name, services: [{key, name,
                                     line, words, status}]}]}, the list he picks from (off | not_ready);
                                     {offered: [key]}, the ones she offered on a call
  POST   /api/connections/start      {service}: a key of the list, or any service's address → {url}, the
                                     page he signs in on, or {service} when it asks no sign-in
  POST   /api/connections/finish     {state, code, iss}: what the app was handed after the sign-in
                                     → {service}
  POST   /api/connections/dismiss    {service}: his no to one she offered on a call
  DELETE /api/connections/<key>      disconnected, and its sign-in ended there

Two routes have no session of his, for the services themselves:

  GET /api/connections/callback      where a service sends his browser back. It changes nothing: it
                                     hands the app the code, and only his own session finishes
                                     (`features/connections.finish`)
  GET /api/connections/client.json   who we are, for a service that has never met us
"""

from __future__ import annotations

from urllib.parse import urlencode

from flask import jsonify, redirect, request

from app.api._common import switched
from app.brain import lang
from app.features import connections as C
from app.integrations import mcp_auth
from app.integrations.mcp_client import McpError

_switched = switched(C.offered)
# What a service may hand back, and how much of it.
_BACK = ("state", "code", "iss", "error")
MAX_BACK = 4096
# The failure's phrase, where it is not `connect_<code>`.
_SAID = {"unsure": "unreachable", "busy": "unreachable", "refused": "protocol", "forbidden": "denied",
         "sign_in": "denied"}


def _failed(exc: McpError):
    code = _SAID.get(exc.code, exc.code)
    return jsonify({"error": code, "message": lang.say(f"connect_{code}")}), 503 if code == "no_store" else 400


def _asked(field: str) -> str:
    body = request.get_json(silent=True)
    value = body.get(field) if isinstance(body, dict) else None
    return value.strip()[:MAX_BACK] if isinstance(value, str) else ""


def register_connections_api(app):
    @app.route("/api/connections", methods=["GET"])
    @_switched
    def api_connections(claims):
        return jsonify(C.screen()), 200

    @app.route("/api/connections/start", methods=["POST"])
    @_switched
    def api_connection_start(claims):
        try:
            out = C.start(_asked("service"), lang.current())
        except McpError as exc:
            return _failed(exc)
        return jsonify({"service": out["connected"]} if "connected" in out else out), 200

    @app.route("/api/connections/finish", methods=["POST"])
    @_switched
    def api_connection_finish(claims):
        try:
            return jsonify({"service": C.finish(_asked("state"), _asked("code"), _asked("iss"), lang.current())}), 200
        except McpError as exc:
            return _failed(exc)

    @app.route("/api/connections/dismiss", methods=["POST"])
    @_switched
    def api_connection_dismiss(claims):
        try:
            C.dismiss(_asked("service"))
        except McpError as exc:
            return _failed(exc)
        return jsonify({"ok": True}), 200

    @app.route("/api/connections/<key>", methods=["DELETE"])
    @_switched
    def api_connection_remove(claims, key):
        try:
            gone = C.remove(key)
        except McpError as exc:
            return _failed(exc)
        return (jsonify({"ok": True}), 200) if gone else (jsonify({"error": "not_found"}), 404)

    @app.route("/api/connections/callback", methods=["GET"])
    def api_connection_back():
        handed = {k: request.args[k][:MAX_BACK] for k in _BACK if request.args.get(k)}
        out = redirect(f"sandy://connections/back?{urlencode(handed)}")
        # The code is in the address: kept nowhere, and told to no one.
        out.headers["Cache-Control"] = "no-store"
        out.headers["Referrer-Policy"] = "no-referrer"
        return out

    @app.route("/api/connections/client.json", methods=["GET"])
    def api_connection_client():
        return jsonify(mcp_auth.about_us(C.document_url(), C.back_url())), 200
