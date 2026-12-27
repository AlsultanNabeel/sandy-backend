"""What a conversation leaves outside its own lines: her memory of it, the summaries made of it, the
question it waits on, and the turn still being answered in it. Deleted, all of them go, and a turn
that ends after that writes nothing back. Taken back to an older line of his, what came after that
line goes (`rewind_to`).
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import List, Tuple

from pymongo.errors import PyMongoError

from app.utils.tenant_db import scoped_for

logger = logging.getLogger(__name__)

# How long an erased account waits for the replies being written to stop: each does before its
# next step or tool (`brain/stops`), and what ends later still writes nothing (`there`).
END_WAIT_S = 5.0
_POLL_S = 0.1


def there(mongo_db, uid: str, cid: str) -> bool:
    """Whether a turn may still write to its conversation: it is made before the turn runs, so one
    that is not there was deleted meanwhile, or its account was. A turn in none always may."""
    if mongo_db is None or not uid or not cid:
        return True
    try:
        return scoped_for(mongo_db, uid, "conversations").find_one({"_id": cid}, {"_id": 1}) is not None
    except PyMongoError:
        logger.warning("[threads] a conversation could not be read", exc_info=True)
        return True


def forget(mongo_db, uid: str, cid: str) -> None:
    """The conversation ``cid`` was deleted: what she remembers of it goes too."""
    from app.blocks import entries
    from app.brain import stm, stops
    from app.utils.user_profiles import active_user_profile_context, as_user
    if cid in _answering(mongo_db, uid):
        stops.request(uid, cid, "")
    stm.forget(cid, uid)
    with active_user_profile_context(as_user(uid)):
        for row in entries.of_thread(cid):
            entries.delete(row)
    _held(mongo_db, uid).delete_one({"_id": f"{uid}:{cid}"})


def rewind_to(mongo_db, uid: str, cid: str, line: dict) -> Tuple[int, List[dict], bool]:
    """``line``, one of his in ``cid``, and all that came after it, gone: from the conversation and
    from what she remembers of it. How many lines went, what her replies among them did to the
    blocks (for the caller to take back), and whether memory still held all of that."""
    from app.blocks import entries
    from app.brain import said_with, stm
    from app.features import chat_lines
    from app.utils.user_profiles import active_user_profile_context, as_user
    since = str(line.get("ts") or "")
    before = [{"role": "assistant" if m.get("role") == "sandy" else "user", "content": m.get("text") or "",
               "timestamp": str(m.get("ts") or ""), "msg_id": m.get("answered_as") or m.get("client_msg_id") or "",
               **({"sent": sent} if m.get("role") == "sandy" and (sent := said_with.sent_with_line(m)) else {})}
              for m in chat_lines.newest(mongo_db, uid, cid, stm.KEEP_AFTER_TRIM, before=line["seq"])]
    dropped = chat_lines.drop_from(mongo_db, uid, cid, line["seq"])
    with active_user_profile_context(as_user(uid)):
        # What was summed up since then tells of what is gone.
        told = entries.of_thread(cid, datetime.fromisoformat(since)) if since else []
        for row in told:
            entries.delete(row)
    effects, whole = stm.rewind_to(cid, uid, msg_id=str(line.get("answered_as") or line["client_msg_id"]),
                                   since=since, before=before, again=bool(told))
    # A question she asked in one of those replies waits for no answer.
    _held(mongo_db, uid).delete_one({"_id": f"{uid}:{cid}"})
    return dropped, effects, whole


def _held(mongo_db, uid: str):
    return scoped_for(mongo_db, uid, "sandy_pending_state", field="chat_id")


def _answering(mongo_db, uid: str) -> set:
    """The conversations of his a reply is being written in now («» for a turn in none)."""
    from app.api import conversations_api
    return {str(row.get("client_msg_id") or "").rpartition(".")[0] for row in conversations_api.running_turns(mongo_db, uid)}


def stop_all(mongo_db, uid: str) -> None:
    """His replies being written stop, and are waited for a little: his account is being erased."""
    from app.brain import stops
    deadline = time.monotonic() + END_WAIT_S
    asked: set = set()
    while True:
        running = _answering(mongo_db, uid)
        for cid in running - asked:
            stops.request(uid, cid or uid, "")
        asked |= running
        if not running or time.monotonic() >= deadline:
            return
        time.sleep(_POLL_S)
