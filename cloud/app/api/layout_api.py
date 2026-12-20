"""How he arranged the app: his pages and the components on them (`features/screen_layout`).

  GET /api/layout   his document as it is drawn, with `rev`, `can_undo`, `can_redo`
  PUT /api/layout   {doc, base_rev}: the editor's whole document; 409 {error: "stale", doc} when
                    it began from a revision that is no longer the stored one

The editor undoes, redoes and resets on its own draft and saves the result, so these two routes
are the app's whole surface. Talk changes the same document with every verb, its undo and redo
included (`brain/tools_layout.py`), and every write tells the phone (`{"sync": "layout"}`). A
guest sees each built-in page as it starts and keeps nothing.
"""

from __future__ import annotations

from flask import jsonify, request

from app.api.auth_handlers import require_auth
from app.features import screen_layout
from app.utils.user_profiles import active_user_profile_context, build_user_profile


def register_layout_api(app):
    @app.route("/api/layout", methods=["GET", "PUT"])
    @require_auth
    def api_layout(claims):
        if claims.get("role") == "guest":
            if request.method == "GET":
                return jsonify(screen_layout.guest()), 200
            return jsonify({"error": "guest"}), 403
        uid = claims.get("user_id") or ""
        # Scoped to him: a device on his pages is checked against his own devices.
        with active_user_profile_context(build_user_profile(claims)):
            if request.method == "GET":
                return jsonify(screen_layout.get(uid)), 200
            body = request.get_json(silent=True) or {}
            doc, base = body.get("doc"), body.get("base_rev")
            if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list) \
                    or isinstance(base, bool) or not isinstance(base, int):
                return jsonify({"error": "doc_required"}), 400
            try:
                return jsonify(screen_layout.save(uid, doc, base)), 200
            except screen_layout.Stale as stale:
                return jsonify({"error": "stale", "doc": stale.current}), 409
