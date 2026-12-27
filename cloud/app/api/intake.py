"""What every request meets before and after its route: the JSON body it may read, a chat line's
length, and what a failure answers when no route answered itself."""

import logging

from flask import Request, jsonify, request
from pymongo.errors import ConnectionFailure

from app.brain import lang
from app.errors import SandyError
from app.features.users_store import AccountUnreadable

logger = logging.getLogger(__name__)

# سقف طول الرسالة النصية قبل أي استدعاء نموذج (كلفة/توكنات).
MAX_MESSAGE_CHARS = 6000


class JsonRequest(Request):
    """A JSON body that is not an object (a list, a number, brackets nested past reading) reads
    as no body, so every route refuses it as it refuses an empty one."""

    def get_json(self, *args, **kwargs):
        try:
            body = super().get_json(*args, **kwargs)
        except RecursionError:
            return None
        return body if isinstance(body, dict) else None


def line_of(body: dict):
    """The chat line of ``body``, and the answer to one she does not take (None for one she
    does): nothing said, or past what she reads. Cut without a word, its end was lost and he
    never knew."""
    message = str(body.get("message") or "").strip()
    if not message and not body.get("attachments"):
        return message, (jsonify({"error": "no message"}), 400)
    if len(message) > MAX_MESSAGE_CHARS:
        return message, (jsonify({"error": "message_too_long",
                                  "message": lang.say("message_too_long", n=MAX_MESSAGE_CHARS)}), 413)
    return message, None


def install_failures(app) -> None:
    """The JSON a failure answers, never a web page."""

    # Typed errors (app.errors.SandyError) become {"error": <code>} with their status.
    @app.errorhandler(SandyError)
    def _typed(err: SandyError):
        if err.http_status >= 500:
            logger.error("[api] %s: %s", err.code, err)
        return jsonify({"error": err.code}), err.http_status

    @app.errorhandler(ConnectionFailure)
    @app.errorhandler(AccountUnreadable)
    def _no_database(err: Exception):
        # Type only: a driver's words name the host. The language is the phone's: his account,
        # which keeps it, is in the database that did not answer.
        logger.error("[api] the database did not answer: %s", type(err).__name__)
        with lang.using(str(request.headers.get("X-Lang") or "").strip().lower()[:2]):
            return jsonify({"error": "database_unreachable",
                            "message": lang.say("database_unreachable")}), 503

    @app.errorhandler(OverflowError)
    @app.errorhandler(RecursionError)
    def _past_any_value(err):
        # A number no date or database holds, a body nested thousands deep: his request's fault.
        logger.warning("[api] refused a value past what can be held: %s", type(err).__name__)
        return jsonify({"error": "invalid_request"}), 400

    @app.errorhandler(500)
    def _crashed(_err):
        # Flask has logged it; the app reads JSON, never a web page.
        return jsonify({"error": "server_error"}), 500
