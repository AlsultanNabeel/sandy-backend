"""Each site's form map, for one account: what the fast path read of a page's form, kept so the
next fill of that page skips the reading (`browser_fast._fast`, `brain/form_map`).

`sandy_browser_forms`, one row per page of a site under its user (`scoped`), kept `KEEP`:

  {site, path, print, form, fields, button, hard, updated_at, expire_at}

`print` is the page's structure (`form_map.PRINT_JS`, `form_map.fingerprint`: its forms, their
fields, options, labels and buttons, and what of them is shown; never a value): a map is used
only while the page still has that same structure, and read again and kept anew when it changed.
What is kept is the page's own markup read (keys, labels, kinds, options), never a value of his.
Erased with the account and with a reset.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from pymongo.errors import PyMongoError

from app.db import get_db
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

COLLECTION = "sandy_browser_forms"
KEEP = timedelta(days=30)
# A page's path is kept this long at most (a link may carry anything in its path).
MAX_PATH = 300


def init_browser_forms(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index([("user_id", 1), ("site", 1), ("path", 1)], unique=True, background=True)
        mongo_db[COLLECTION].create_index("expire_at", expireAfterSeconds=0, background=True)
    except PyMongoError as exc:
        logger.warning("[browser] form maps index skipped: %s", exc)


def _coll():
    return scoped(get_db(), COLLECTION, bump=False)


def get(site: str, path: str) -> Optional[Dict[str, Any]]:
    """The map kept for ``path`` of ``site``; None when there is none."""
    coll = _coll()
    if coll is None or not site:
        return None
    try:
        return coll.find_one({"site": site, "path": str(path or "/")[:MAX_PATH]})
    except PyMongoError:
        logger.warning("[browser] could not read the form map of %s", site, exc_info=True)
        return None


def keep(site: str, path: str, print_: str, form: Dict[str, Any], button: str) -> None:
    """The map of ``path`` of ``site`` as just read (``form``: `form_map.read`'s), under the
    page's structure ``print_``."""
    coll = _coll()
    if coll is None or not site or not print_:
        return
    now = datetime.now(timezone.utc)
    try:
        coll.update_one({"site": site, "path": str(path or "/")[:MAX_PATH]}, {"$set": {
            "print": print_, "form": form.get("form"), "fields": form.get("fields") or [],
            "hard": form.get("hard") or "", "button": button or "", "updated_at": now, "expire_at": now + KEEP}},
            upsert=True)
    except PyMongoError:
        logger.warning("[browser] could not keep the form map of %s", site, exc_info=True)
