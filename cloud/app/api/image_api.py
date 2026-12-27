"""The app's picture routes: draw one, change one, say what is in one. Each takes its unit before
the model runs and gives it back when nothing was billed."""

import base64
import logging

from flask import jsonify, request

from app.api import answer_places
from app.api.auth_handlers import require_auth
from app.brain import lang
from app.config import ROUTE_BUDGET_S
from app.features import picture_rules, trace_store

logger = logging.getLogger(__name__)

# سقف وصف الصورة: نرفض هون مجّاناً بدل ما ندفع نداء المزوّد بيرفضه.
_MAX_IMAGE_PROMPT_CHARS = 2000
# Under Heroku's 30 s for a route answering in one piece (`config.ROUTE_BUDGET_S`).
_ROUTE_BUDGET_S = ROUTE_BUDGET_S


def _prompt_too_long(code: str):
    return jsonify({"error": code,
                    "message": lang.say("image_prompt_too_long", n=_MAX_IMAGE_PROMPT_CHARS)}), 413


def _reserve_media(claims):
    """Take the unit for one image-model call before it runs, so parallel requests cannot
    all pass the limit (`_refund_media` gives it back when nothing was billed); a
    ``(body, status)`` refusal, or None."""
    from app.api.metering import limit_response as _limit_response, paid_extra_or_error
    if claims.get("role") not in ("owner", "user"):
        return {"error": "forbidden"}, 403
    over = paid_extra_or_error(claims.get("role", "user"), claims.get("user_id") or "")
    if over:
        return _limit_response(over), 429
    return None


def _refund_media(claims) -> None:
    from app.api.metering import refund
    refund(claims.get("user_id") or "")


def _decode_image(image_b64: str):
    """Client base64 → bytes, or None (→ 400)."""
    import binascii

    try:
        return base64.b64decode(image_b64, validate=True)
    except (binascii.Error, ValueError):
        return None


def register_image_api(app):
    @app.route("/api/image", methods=["POST"])
    @require_auth
    @answer_places.made
    def web_image(claims):
        body = request.get_json(silent=True) or {}

        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return jsonify({"error": "no prompt", "message": lang.say("image_no_prompt")}), 400
        if len(prompt) > _MAX_IMAGE_PROMPT_CHARS:
            return _prompt_too_long("prompt_too_long")
        if picture_rules.refused(prompt):
            return jsonify({"error": "image_refused", "message": lang.say("image_refused")}), 400

        gate = _reserve_media(claims)
        if gate is not None:
            err_body, code = gate
            return jsonify(err_body), code

        from app.integrations.azure_flux import FluxTimedOut
        failed = {"error": "image_failed", "message": lang.say("image_failed")}
        try:
            from app.features.vision import generate_image_with_azure
            with trace_store.background(str(claims.get("user_id") or ""), "image"):
                img_bytes = generate_image_with_azure(prompt, budget_s=_ROUTE_BUDGET_S)
        except FluxTimedOut:
            return jsonify(failed), 500   # still drawing there, and billed: the unit stays
        except Exception:
            _refund_media(claims)
            logger.exception("[web_image] image generation failed")
            return jsonify({"error": "internal_error"}), 500
        if not img_bytes:
            _refund_media(claims)
            return jsonify(failed), 500
        b64 = base64.b64encode(img_bytes).decode()
        return jsonify({"url": f"data:image/png;base64,{b64}"}), 200

    @app.route("/api/image/edit", methods=["POST"])
    @require_auth
    @answer_places.made
    def web_image_edit(claims):
        body = request.get_json(silent=True) or {}

        prompt = str(body.get("prompt") or "").strip()
        image_b64 = str(body.get("image") or "").strip()
        if not prompt or not image_b64:
            return jsonify({"error": "no_prompt_or_image", "message": lang.say("image_needs_both")}), 400
        if len(prompt) > _MAX_IMAGE_PROMPT_CHARS:
            return _prompt_too_long("prompt_too_long")
        if picture_rules.refused(prompt, photo=True):
            return jsonify({"error": "image_refused", "message": lang.say("image_refused")}), 400

        # Decoded before the quota: a broken upload costs nothing.
        source = _decode_image(image_b64)
        if source is None:
            return jsonify({"error": "invalid_image"}), 400

        gate = _reserve_media(claims)
        if gate is not None:
            err_body, code = gate
            return jsonify(err_body), code

        from app.integrations.azure_flux import FluxTimedOut
        failed = {"error": "image_edit_failed", "message": lang.say("image_edit_failed")}
        try:
            from app.features.vision import edit_image_with_azure
            with trace_store.background(str(claims.get("user_id") or ""), "image"):
                img_bytes = edit_image_with_azure(source, prompt, budget_s=_ROUTE_BUDGET_S)
        except FluxTimedOut:
            return jsonify(failed), 500   # still drawing there, and billed: the unit stays
        except Exception:
            _refund_media(claims)
            logger.exception("[web_image_edit] image edit failed")
            return jsonify({"error": "internal_error"}), 500
        if not img_bytes:
            _refund_media(claims)
            return jsonify(failed), 500
        b64 = base64.b64encode(img_bytes).decode()
        return jsonify({"url": f"data:image/png;base64,{b64}"}), 200

    @app.route("/api/analyze-image", methods=["POST"])
    @require_auth
    def web_analyze_image(claims):
        """Describe a base64 image in Sandy's voice."""
        body = request.get_json(silent=True) or {}

        image_b64 = str(body.get("image") or "").strip()
        question = str(body.get("question") or "صف هذه الصورة بتفصيل").strip()
        if len(question) > _MAX_IMAGE_PROMPT_CHARS:
            return _prompt_too_long("question_too_long")
        # لغة الردّ من السؤال نفسه، نفس القاعدة بكل القنوات.
        from app.brain.persona import LANGUAGE_RULE as _lang_rule
        question = f"{question}{_lang_rule}"
        if not image_b64:
            return jsonify({"error": "no image"}), 400
        # Decoded before the quota: a broken upload costs nothing.
        img_bytes = _decode_image(image_b64)
        if img_bytes is None:
            return jsonify({"error": "invalid_image"}), 400

        # The unit is taken before the model runs, as an image's is, and given back on a failure.
        gate = _reserve_media(claims)
        if gate:
            return jsonify(gate[0]), gate[1]

        try:
            from app.features.vision import analyze_image_with_azure
            reply = analyze_image_with_azure(img_bytes, question,
                                             user_id=claims.get("user_id") or None,
                                             budget_s=_ROUTE_BUDGET_S)
            if not reply:
                _refund_media(claims)
                return jsonify({"error": "vision_failed",
                                "message": lang.say("image_read_failed")}), 502
            return jsonify({"reply": reply}), 200
        except Exception:
            _refund_media(claims)
            logger.exception("[web_analyze_image] image analysis failed")
            return jsonify({"error": "internal_error"}), 500
