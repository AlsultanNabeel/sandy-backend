"""The app's hub (phase nine, `features/hub`), behind the ``hub`` switch (404 without it):

  GET  /api/hub          {results, drafts, waiting, count}: items {kind, id, title, line, at,
                         actions, thread?, nonce?, expires_at?, destructive?}
  POST /api/hub/answer   {thread, nonce, said: yes | no}: {reply, pending}; 409 question_gone when
                         the question is no longer there (its ten minutes passed, it was answered,
                         or another one waits now), with the message in his language

A result, a draft or a suggestion is acted on through its own route (`/api/jobs/<id>/seen`,
`/api/skills/<id>/activate`, `/api/suggestions/<id>/accept`…). Every route is the caller's own.
"""
from __future__ import annotations

import functools

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.brain import lang
from app.features import hub


def _switched(view):
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not hub.offered(claims.get("user_id") or ""):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def register_hub_api(app):
    @app.route("/api/hub", methods=["GET"])
    @_switched
    def api_hub(claims):
        return jsonify(hub.read(claims["user_id"])), 200

    @app.route("/api/hub/answer", methods=["POST"])
    @_switched
    def api_hub_answer(claims):
        body = request.get_json(silent=True) or {}
        said = str(body.get("said") or "")
        thread, nonce = str(body.get("thread") or ""), str(body.get("nonce") or "")
        if said not in ("yes", "no") or not thread or not nonce:
            return jsonify({"error": "bad_answer"}), 400
        try:
            return jsonify(hub.answer(claims["user_id"], thread, nonce, said)), 200
        except hub.Gone:
            return jsonify({"error": "question_gone", "message": lang.say("hub_question_gone")}), 409
