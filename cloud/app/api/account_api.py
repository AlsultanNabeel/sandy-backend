"""GET /api/account, POST /api/account/sign-out-others, POST /api/account/reset {confirm:"RESET"}, DELETE /api/account {confirm:"DELETE"}.

Delete is a real delete, and unpairs the user's robots so the hardware stays reusable.
"""

from __future__ import annotations

import logging
import time

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.brain import lang

logger = logging.getLogger(__name__)

# Shown by the app as they are. An erase is safe to ask again: it carries on from what is left.


def register_account_api(app):
    @app.route("/api/account", methods=["GET"])
    @require_tenant
    def api_account_get(claims):
        from app.features import users_store
        from app.features.node_store import list_nodes

        uid = str(claims.get("user_id") or "")
        user = users_store.get_user(uid) or {}
        return jsonify({
            "user_id": uid,
            "email": user.get("email") or "",
            "provider": user.get("provider") or "",
            "created_at": str(user.get("created_at") or ""),
            "nodes": [
                {"node_id": n.get("node_id"), "label": n.get("label"),
                 "online": n.get("online")}
                for n in (list_nodes() or [])
            ],
        }), 200

    @app.route("/api/account/sign-out-others", methods=["POST"])
    @require_tenant
    def api_account_sign_out_others(claims):
        """Every session of the account ends but the one asking ({push_token?}: its phone's), which
        gets its new token here."""
        from app.api.auth_handlers import make_token
        from app.features import push_tokens_store, users_store
        from app.features.account_delete import revoke_sessions

        uid = str(claims.get("user_id") or "")
        body = request.get_json(silent=True) or {}
        try:
            gen = users_store.token_generation(uid) if revoke_sessions(uid) else None
        except users_store.GenerationUnreadable:
            gen = None
        if gen is None:
            return jsonify({"error": "unavailable", "message": lang.say("not_saved")}), 503
        # The token he came with is one of the dead now: never renewed after this answer.
        claims.update(gen=gen, iat=time.time())
        keep = str(body.get("push_token") or "").strip()
        for token in push_tokens_store.tokens_for_user(uid):
            if token != keep:
                push_tokens_store.unregister_token(token, user_id=uid)
        return jsonify({"ok": True, "token": make_token(str(claims.get("role")), user_id=uid, gen=gen)}), 200

    @app.route("/api/account/reset", methods=["POST"])
    @require_tenant
    def api_account_reset(claims):
        """Clear everything the account holds but keep the account and its robots."""
        body = request.get_json(silent=True) or {}
        if str(body.get("confirm") or "") != "RESET":
            return jsonify({"error": "confirm_required"}), 400
        uid = str(claims.get("user_id") or "")
        if not uid:
            return jsonify({"error": "no_user"}), 400

        from app.features.account_delete import wipe_account_data
        r = wipe_account_data(uid)
        if not r.get("ok"):
            return jsonify({**r, "message": lang.say("account_partial_reset")}), 500
        return jsonify(r), 200

    @app.route("/api/account", methods=["DELETE"])
    @require_tenant
    def api_account_delete(claims):
        """Erase the account; the confirmation string guards the one call with no undo."""
        body = request.get_json(silent=True) or {}
        if str(body.get("confirm") or "") != "DELETE":
            return jsonify({"error": "confirm_required"}), 400

        uid = str(claims.get("user_id") or "")
        if not uid:
            return jsonify({"error": "no_user"}), 400

        # Every token of the account dies before anything is touched.
        from app.features.account_delete import delete_account, revoke_sessions
        if not revoke_sessions(uid):
            return jsonify({"error": "unavailable", "message": lang.say("account_unavailable")}), 503

        # Release the hardware next: a half-deleted account must not keep a robot claimed.
        # One that could not be released would keep its key and his Wi-Fi with no row left to
        # try again with: the account stays, and asking again finishes it.
        from app.features.node_store import list_nodes, unpair_node
        for n in list_nodes() or []:
            released = unpair_node(str(n.get("node_id") or ""))
            if not released.get("ok") and released.get("error") != "not_found":
                return jsonify({"ok": False, "error": "partial",
                                "message": lang.say("account_partial_delete")}), 500

        r = delete_account(uid)
        if not r.get("ok"):
            return jsonify({**r, "message": lang.say("account_partial_delete")}), 500
        return jsonify(r), 200
