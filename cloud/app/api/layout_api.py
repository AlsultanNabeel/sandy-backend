"""How he arranged the app: his pages and the components on them (`features/screen_layout`).

  GET    /api/layout                     his document as it is drawn, with can_undo / can_redo
  PUT    /api/layout                     {doc, base_rev}: the editor's whole document; 409
                                         {error: "stale", doc} when it began from an older revision
  DELETE /api/layout[?page=<id>]         every page, or one, back to how it starts
  POST   /api/layout/history/<step>      step = undo | redo; 409 when there is nothing to step to

A guest sees each built-in page as it starts and keeps nothing. Talk changes the same document
(`brain/tools_layout.py`), and every write tells the phone (`{"sync": "layout"}`).
"""

from __future__ import annotations

from flask import jsonify, request

from app.api.auth_handlers import require_auth
from app.features import screen_layout
from app.utils.user_profiles import active_user_profile_context, build_user_profile

_STEPS = {"undo": "back", "redo": "forward"}


def register_layout_api(app):
    @app.route("/api/layout", methods=["GET", "PUT", "DELETE"])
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
            try:
                if request.method == "DELETE":
                    page = (request.args.get("page") or "").strip() or None
                    try:
                        layout, _ = screen_layout.change(uid, lambda d: screen_layout.reset(d, page))
                    except LookupError:
                        return jsonify({"error": "unknown_page"}), 404
                    return jsonify(layout), 200
                body = request.get_json(silent=True) or {}
                doc, base = body.get("doc"), body.get("base_rev")
                if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list) \
                        or isinstance(base, bool) or not isinstance(base, int):
                    return jsonify({"error": "doc_required"}), 400
                return jsonify(screen_layout.save(uid, doc, base)), 200
            except screen_layout.Stale as stale:
                return jsonify({"error": "stale", "doc": stale.current}), 409

    @app.route("/api/layout/history/<step>", methods=["POST"])
    @require_auth
    def api_layout_step(claims, step):
        if step not in _STEPS:
            return jsonify({"error": "unknown_step"}), 404
        if claims.get("role") == "guest":
            return jsonify({"error": "guest"}), 403
        uid = claims.get("user_id") or ""
        with active_user_profile_context(build_user_profile(claims)):
            try:
                layout = screen_layout.step(uid, _STEPS[step])
            except screen_layout.Stale as stale:
                return jsonify({"error": "stale", "doc": stale.current}), 409
            if layout is None:
                return jsonify({"error": "nothing_to_" + step, "doc": screen_layout.get(uid)}), 409
            return jsonify(layout), 200
