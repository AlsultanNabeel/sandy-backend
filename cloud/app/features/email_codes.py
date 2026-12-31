"""One-time codes mailed to an address, typed back in the app to show it is his.

Kept in `sandy_auth` as a keyed hash, one an address, for `LIVES`; right once, and dead after
`TRIES` wrong ones. The code alone opens nothing: the password comes with it in the same request,
so whoever asked for a code on someone's address left nothing behind for that person to confirm.
What is asked and whether it was mailed is never said: the caller answers the same either way.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.api.auth_handlers import auth_store, server_secret
from app.brain import lang
from app.notify import mail

logger = logging.getLogger(__name__)

DIGITS = 8
LIVES = timedelta(minutes=15)
TRIES = 5
# A second code to one address inside this is not mailed: the first is still on its way.
AGAIN_AFTER = timedelta(seconds=60)
# Codes asked for one address in a day, whoever asks and whether it has an account or not.
A_DAY = 10
_ADDRESS = re.compile(r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def good_address(email: str) -> bool:
    return len(email) <= 254 and bool(_ADDRESS.match(email))


def ready() -> bool:
    return mail.ready() and auth_store() is not None


def can_leave() -> bool:
    """Whether a code asked for now has a way out, before he is told to look for it."""
    return mail.answers()


def _hash(email: str, code: str) -> str:
    # Keyed: eight digits hashed bare are guessed in a second by whoever reads the row.
    return hmac.new(server_secret().encode(), f"code:{email}:{code}".encode(), hashlib.sha256).hexdigest()


def may_ask(email: str) -> bool:
    """Counts one more code asked for the address today; False past `A_DAY`."""
    now = _now()
    row = auth_store().find_one_and_update(
        {"_id": f"codes:{now:%Y-%m-%d}:{email}"},
        {"$inc": {"count": 1}, "$setOnInsert": {"expire_at": now + timedelta(days=1)}},
        upsert=True, return_document=ReturnDocument.AFTER)
    return int(row["count"]) <= A_DAY


def send(email: str, language: str) -> bool:
    """Mail a new code, the one before it dead; False when one went a moment ago or it did not leave."""
    coll, now = auth_store(), _now()
    code = "".join(secrets.choice("0123456789") for _ in range(DIGITS))
    kept = {"hash": _hash(email, code), "tries": 0, "sent_at": now, "expire_at": now + LIVES}
    try:
        coll.update_one({"_id": f"code:{email}", "sent_at": {"$lt": now - AGAIN_AFTER}},
                        {"$set": kept}, upsert=True)
    except DuplicateKeyError:
        return False
    try:
        with lang.using(language):
            mail.post(email, lang.say("code_mail_subject", code=code),
                      lang.say("code_mail_body", code=code, minutes=int(LIVES.total_seconds() // 60)))
    except (OSError, ValueError):
        # Its text may hold the address, so only the kind is logged.
        logger.error("[email_codes] a code did not leave", exc_info=False)
        coll.delete_one({"_id": f"code:{email}", "hash": kept["hash"]})
        return False
    return True


def take(email: str, code: str) -> bool:
    """Whether this is the address's live code, used up by being right."""
    coll = auth_store()
    # Counted before it is looked at, so many guesses at once are still `TRIES`.
    row = coll.find_one_and_update(
        {"_id": f"code:{email}", "expire_at": {"$gt": _now()}, "tries": {"$lt": TRIES}},
        {"$inc": {"tries": 1}})
    # Digits typed in Arabic are digits; spaces between them are not part of it.
    typed = "".join(str(int(c)) for c in str(code or "") if c.isdecimal())
    if not row or not hmac.compare_digest(row["hash"], _hash(email, typed)):
        return False
    return coll.delete_one({"_id": f"code:{email}", "hash": row["hash"]}).deleted_count == 1


def tell_password_changed(email: str, user_id: str) -> None:
    """A line to the address that the password changed, in case it was not him."""
    if not email or not mail.ready():
        return
    try:
        with lang.speaking_to(user_id):
            mail.post(email, lang.say("password_mail_subject"), lang.say("password_mail_body"))
    except (OSError, ValueError):
        logger.warning("[email_codes] the password notice did not leave")
