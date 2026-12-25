"""This month's allowance (`features/allowance.py`): his own page, and the owner's.

    GET  /api/usage              → {"state", "share", "renews_on", "by"}: shares, never dollars
    GET  /api/owner/allowances   → {"default_usd", "users"}: dollars, everyone with a cost this month
    POST /api/owner/allowances   {"user", "usd"}: his own limit (0 for none, null for the default)

The owner's two answer 404 to anyone else, as `owner_api` does.
"""

from __future__ import annotations

import logging
import math

from flask import jsonify, request

from app import config
from app.api.auth_handlers import require_auth
from app.api.metering import is_owner_account
from app.brain import lang
from app.features import allowance

logger = logging.getLogger(__name__)


def _amount(usd: object) -> bool:
    """A limit he may set: a number of dollars, or None for the default."""
    if usd is None:
        return True
    return isinstance(usd, (int, float)) and not isinstance(usd, bool) \
        and math.isfinite(usd) and 0 <= usd <= allowance.MAX_LIMIT_USD


def _everyone():
    return jsonify({"default_usd": config.SANDY_MONTHLY_LIMIT_USD, "users": allowance.everyone()}), 200


def register_allowance_api(app) -> None:
    @app.route("/api/usage", methods=["GET"])
    @require_auth
    def api_usage(claims):
        return jsonify(allowance.for_user(str(claims.get("user_id") or ""))), 200

    @app.route("/api/owner/allowances", methods=["GET", "POST"])
    @require_auth
    def api_owner_allowances(claims):
        if not is_owner_account(str(claims.get("user_id") or "")):
            return jsonify({"error": "not_found"}), 404
        if request.method == "GET":
            return _everyone()
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        if "usd" not in body or not _amount(body["usd"]):
            return jsonify({"error": "bad_request", "message": lang.say(
                "allowance_bad_limit", top=round(allowance.MAX_LIMIT_USD))}), 400
        if not allowance.set_limit(str(body.get("user") or ""), body["usd"]):
            return jsonify({"error": "not_found", "message": lang.say("allowance_no_user")}), 404
        logger.info("[allowance] the owner changed one user's limit")
        return _everyone()
