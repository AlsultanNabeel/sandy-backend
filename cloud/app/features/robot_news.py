"""«شو الجديد»: the card he finds after his robot updated itself.

`noted` runs as the robot says its version on a new link (`node_store.ingest_status`): a newer
one than its row had leaves `news` ``{version, at}`` there. `current` is the card, in his scope,
while the robot still runs that version (one that went back on its update has none), until he
has seen it (`seen`) or `KEEP_DAYS` pass. What it says are the release's own words in both
languages (`publish_firmware.py --news-ar --news-en`); a release published without them shows
its version alone.

Shown by the hub (`features/hub`) on Today, and told by `robot_update`'s status in talk.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from app.brain import lang
from app.db import get_db
from app.features import firmware_store
from app.utils.tenant_db import scoped
from app.utils.time import as_utc

logger = logging.getLogger(__name__)

KEEP_DAYS = 7


def noted(before: str, after: str) -> Dict[str, Any]:
    """What to write on the robot's row when it says ``after`` and its row had ``before``:
    nothing for a first word, the same version, an older one or one that cannot be read."""
    try:
        newer = bool(before) and firmware_store.version_key(after) > firmware_store.version_key(before)
    except ValueError:
        return {}
    return {"news": {"version": after, "at": datetime.now(timezone.utc)}} if newer else {}


def _robots():
    return scoped(get_db(), "sandy_nodes")


def current(now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """His card, ``{version, text, at}`` with the words in the current language, or None."""
    coll = _robots()
    # One robot an account (`node_store`).
    row = coll.find_one({"news": {"$exists": True}}) if coll is not None else None
    news = (row or {}).get("news") or {}
    version, at = str(news.get("version") or ""), as_utc(news.get("at"))
    if (not version or at is None or news.get("seen") or row.get("firmware_version") != version
            or (now or datetime.now(timezone.utc)) - at > timedelta(days=KEEP_DAYS)):
        return None
    words = (firmware_store.release(version) or {}).get("news") or {}
    return {"version": version, "text": str(words.get(lang.current()) or ""), "at": at}


def seen(version: str) -> bool:
    """He saw this version's card. False when it is not the one on his robot."""
    coll = _robots()
    return coll is not None and coll.update_one(
        {"news.version": str(version or "")}, {"$set": {"news.seen": True}}).matched_count > 0
