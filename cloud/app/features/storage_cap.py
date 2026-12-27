"""How much of the database one account's pictures and files may take.

The database is one small cluster for everyone: full, it refuses every write (reminders, the
chat, all of it), not only photos. So a new photo or file past the account's share is refused
with a plain sentence. The album's photos and the chat's attachments are counted together.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from pymongo.errors import PyMongoError

from app.utils.tenant_db import scoped_for

logger = logging.getLogger(__name__)

MAX_BYTES = int(os.getenv("SANDY_STORE_MAX_MB", "200") or 200) * 1024 * 1024


class StorageFull(Exception):
    """This account's share is used up."""


def _sum(coll: Any, match: dict, field: str) -> int:
    rows = list(coll.aggregate([{"$match": match}, {"$group": {"_id": None, "n": {"$sum": f"${field}"}}}]))
    return int(rows[0]["n"] or 0) if rows else 0


def used(db: Any, user_id: str) -> int:
    """The bytes his album and his attachments hold."""
    # بلا سقف: ids only, and a capped read would count less than there is.
    ids = [r["grid_id"] for r in scoped_for(db, user_id, "sandy_photos", field="chat_id").find({}, {"grid_id": 1})
           if r.get("grid_id") is not None]
    photos = _sum(db["sandy_photo_files.files"], {"_id": {"$in": ids}}, "length") if ids else 0
    return photos + _sum(scoped_for(db, user_id, "sandy_attachments"), {}, "size")


def check(db: Any, user_id: str, adding: int) -> None:
    """Raises `StorageFull` when ``adding`` more bytes do not fit. A count that fails lets it in."""
    try:
        total = used(db, user_id)
    except PyMongoError as exc:
        logger.warning("[storage] not counted: %s", exc)
        return
    if total + adding > MAX_BYTES:
        logger.warning("[storage] account %s is full: %d of %d bytes", user_id, total, MAX_BYTES)
        raise StorageFull()
