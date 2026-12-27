"""The rows of what a fill or a search is doing (`sandy_browser_jobs`, `browser_job` runs them): the
states a job goes through, reading and writing its row, waiting on it, his yes taken on it, and his
jobs listed. Scoped to him and kept a day (TTL on `expire_at`); what is private in a row is sealed."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.db import get_db
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

COLLECTION = "sandy_browser_jobs"
KEEP = timedelta(days=1)
RUNNING, HELD, APPROVED, DONE, FAILED, STOPPED, HANDED = (
    "running", "held", "approved", "done", "failed", "stopped", "handed")
OPEN = (RUNNING, HELD, APPROVED, HANDED)
# How long the chat waits for a fill before it goes on in the background.
WAIT_S = 20
_SEALED = ("summary", "why", "live", "values", "asked", "said", "result", "error", "shot")
# What a job is: a form filled for him (his yes before it sends), or a search on a site for him.
FILL, BROWSE = "fill", "browse"


def init_browser_jobs(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index([("user_id", 1), ("created_at", -1)], background=True)
        mongo_db[COLLECTION].create_index("expire_at", expireAfterSeconds=0, background=True)
    except PyMongoError as exc:
        logger.warning("[browser] jobs index skipped: %s", exc)


def _coll():
    return scoped(get_db(), COLLECTION, bump=False)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get(job_id: str) -> Optional[Dict[str, Any]]:
    from app.utils.ltm_crypto import decrypt_field
    coll = _coll()
    if coll is None or not job_id:
        return None
    try:
        row = coll.find_one({"_id": str(job_id)})
    except PyMongoError:
        logger.warning("[browser] could not read job %s", job_id, exc_info=True)
        return None
    if not row:
        return None
    opened = {k: decrypt_field(row[k]) for k in _SEALED if row.get(k)}
    return {**row, "id": row["_id"], **opened}


def _state(job_id: str) -> Dict[str, Any]:
    """Where a job stands (its status, whose the page is, a change he asked for), read alone: the
    loops ask twice a second, and the whole row holds its last picture and everything sealed."""
    coll = _coll()
    try:
        return (coll.find_one({"_id": str(job_id)}, {"status": 1, "his": 1, "closed_at": 1, "changes": 1})
                if coll is not None and job_id else None) or {}
    except PyMongoError:
        logger.warning("[browser] could not read job %s", job_id, exc_info=True)
        return {}


def _save(job_id: str, was: str = "", **fields: Any) -> bool:
    """``fields`` written on the job; with ``was``, only while that is still its status: a stop or
    a page he took over in the same moment stands. Whether it was written."""
    from app.utils.ltm_crypto import encrypt_field
    coll = _coll()
    if coll is None:
        return False
    sealed = {k: encrypt_field(v) if k in _SEALED and v else v for k, v in fields.items()}
    try:
        found = coll.update_one({"_id": str(job_id), **({"status": was} if was else {})},
                                {"$set": {**sealed, "updated_at": _now()}}).matched_count
    except PyMongoError:
        logger.warning("[browser] could not save job %s", job_id, exc_info=True)
        return False
    if found and "status" in fields:
        _on_her_face()
    return bool(found)


def _on_her_face(user_id: str = "") -> None:
    """A fill that starts working, waits or ends shows on his robots' faces (`robot_busy`);
    ``user_id`` where his scope is not open."""
    from app.features import robot_busy
    robot_busy.show_soon(user_id)


# A fill holding a session: running, waiting for his yes, or sending.
_HOLDING = (RUNNING, HELD, APPROVED)


def wait(job_id: str, seconds: float, waiting=(RUNNING,)) -> Optional[Dict[str, Any]]:
    """The job once it is no longer ``waiting``, or as it is after ``seconds``."""
    deadline = time.monotonic() + seconds
    while True:
        if _state(job_id).get("status") not in waiting or time.monotonic() >= deadline:
            return get(job_id)
        time.sleep(0.5)


def _aware(at: Any) -> Optional[datetime]:
    if isinstance(at, str) and at:
        try:
            at = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(at, datetime):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def submit(job_id: str) -> Optional[Dict[str, Any]]:
    """His yes: the held fill makes its action on its page, and the page it answers with is the
    result (as it is after `WAIT_S`, still `APPROVED`, when it is slow). Taken once: a second
    yes, or one from another device, finds it taken and is None."""
    coll = _coll()
    if coll is None:
        return None
    try:
        # This yes waits for the answer itself: the fill does not tell it again.
        taken = coll.find_one_and_update({"_id": str(job_id), "status": HELD},
                                         {"$set": {"status": APPROVED, "detached": False, "updated_at": _now()}})
    except PyMongoError:
        logger.warning("[browser] could not take the yes of %s", job_id, exc_info=True)
        return None
    if taken is None:
        return None
    return wait(job_id, WAIT_S, waiting=(APPROVED,)) or {}


def open_jobs() -> List[Dict[str, Any]]:
    """His fills still open (running, waiting for his yes, or his to finish), newest first."""
    coll = _coll()
    if coll is None:
        return []
    try:
        rows = list(coll.find({"status": {"$in": list(OPEN)}, "closed_at": None}).sort("created_at", -1).limit(20))
    except PyMongoError:
        logger.warning("[browser] could not list fills", exc_info=True)
        return []
    return [{"id": r["_id"], "site": r.get("site", ""), "status": r.get("status"), "mode": r.get("mode") or FILL, "thread": r.get("thread_id") or "",
             "created_at": r["created_at"].replace(tzinfo=r["created_at"].tzinfo or timezone.utc).isoformat()}
            for r in rows]


def waiting(limit: int = 20) -> List[Dict[str, Any]]:
    """His fills that wait on him: one filled and held for his yes, a page in his hands (the hub)."""
    coll = _coll()
    if coll is None:
        return []
    try:
        rows = coll.find({"status": {"$in": [HELD, HANDED]}, "closed_at": None}).sort("updated_at", -1).limit(limit)
        return [{**r, "id": r["_id"]} for r in rows]
    except PyMongoError:
        logger.warning("[browser] could not read the fills that wait", exc_info=True)
        return []


def last_job() -> Optional[Dict[str, Any]]:
    """His newest fill, open or ended (a row is kept `KEEP`), as `get` reads it; None with none."""
    coll = _coll()
    if coll is None:
        return None
    try:
        newest = coll.find_one({}, {"_id": 1}, sort=[("created_at", -1)])
    except PyMongoError:
        logger.warning("[browser] could not read his last fill", exc_info=True)
        return None
    return get(newest["_id"]) if newest else None
