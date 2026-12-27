"""When a robot may take its update: at night on its owner's clock, never while he uses it.

The robot asks for updates by itself a minute after it starts and every six hours, and
installing one restarts it, so before this one could go in the middle of his day. The server
holds the answer instead, which needs nothing new on the board: outside the night, or while
`in_use`, the manifest is «nothing for you» (`may_offer`, asked by `api/firmware_api`), and in
the night the minute runner tells the robots with one waiting to look now (`tick`), since their
own six hours seldom fall inside it.

What the night never holds back:

- an update he asked for (`ota_check.let_through`, the app's buttons and her tool);
- a robot nobody owns yet, which has no night;
- a robot older than the server serves (`api/compat`), told and let through at once unless in
  use: it may no longer work at all until it updates.

Behind the ``night_update`` switch, on unless SANDY_FLAGS says otherwise; off, a robot is
offered its update whenever it asks, as before.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from pymongo.errors import PyMongoError

from app.features import firmware_store, node_store, ota_check
from app.utils import flags
from app.utils.time import zone_for
from app.utils.user_profiles import active_user_profile_context, as_user

logger = logging.getLogger(__name__)

SWITCH = "night_update"
# Hours on his clock. Late enough for those who stay up, over before the early ones rise.
FROM_HOUR, TO_HOUR = 3, 6
# A robot with an update waiting is told to look this often in the night: it retries a failed
# download by itself, sooner than this.
TELL_EVERY_S = 3600
# A restart and its trial take a few minutes: a reminder due this soon must find her on.
REMINDER_WITHIN = timedelta(minutes=15)


def is_night(user_id: str, now: Optional[datetime] = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return FROM_HOUR <= now.astimezone(zone_for(user_id)).hour < TO_HOUR


def in_use(user_id: str, now: Optional[datetime] = None) -> bool:
    """A call, a Focus session, the radio, or a reminder about to ring. What cannot be read
    counts as in use: an update waits a night at no cost."""
    from app.api.voice_ws import calls   # the call's package imports the features (C9)
    from app.blocks import schedules
    from app.features import focus_store, radio_store
    now = now or datetime.now(timezone.utc)
    try:
        with active_user_profile_context(as_user(user_id)):
            return bool(calls.live(user_id) or focus_store.active_focus()
                        or radio_store.playing(radio_store.read())
                        or schedules.list_schedules("reminder", status="pending", since=now,
                                                    until=now + REMINDER_WITHIN, limit=1))
    except PyMongoError as exc:
        logger.warning("[ota] whether the robot is in use could not be read: %s", exc)
        return True


def may_offer(node_id: str, now: Optional[datetime] = None) -> bool:
    """Whether this robot, asking now, is told of the update waiting for it."""
    owner = str((node_store.get_node_any_tenant(node_id) or {}).get("user_id") or "")
    if not owner or not flags.on(SWITCH, owner) or ota_check.let_through_now(node_id):
        return True
    return is_night(owner, now) and not in_use(owner, now)


def turned_down(owner: str, node_id: str, offered: str, *, for_good: bool = False) -> bool:
    """The robot already tried this update and went back on it (`sandy_ota.c`: its event
    `update` `rolled_back` or `buried`, the version tried as its detail): telling it again
    would promise an update that never installs. ``for_good``: only one it gave up on (`buried`)."""
    from app.db import get_db
    from app.features import robot_events
    db = get_db()
    if db is None:
        return False
    # By its owner first: the collection's `user_id+at` index serves it.
    return db[robot_events.COLL].find_one({"user_id": owner, "node_id": node_id, "kind": "update",
                                           "detail": offered,
                                           "why": {"$in": ["buried"] if for_good else ["rolled_back", "buried"]}}) is not None


def _tell(owner: str, node_id: str, version: str, now: datetime) -> bool:
    from app.integrations.robot_link import get_robot_link   # the device stack (C9)
    if not flags.on(SWITCH, owner) or not is_night(owner, now):
        return False
    waiting = str((firmware_store.manifest_for(node_id, version) or {}).get("version") or "")
    if not waiting or turned_down(owner, node_id, waiting) or in_use(owner, now):
        return False
    if not ota_check.take_slot(f"{node_id}:night", TELL_EVERY_S):
        return False
    with active_user_profile_context(as_user(owner)):
        sent = get_robot_link().send_service(ota_check.ADDRESS.format(node_id=node_id), "")
    logger.info("[ota] %s told of %s in the night: %s", node_id, waiting, "taken" if sent else sent.why)
    return bool(sent)


def tick(mongo_db, now: Optional[datetime] = None) -> int:
    """The minute runner's turn: each online robot whose owner sleeps and whose update waits is
    told to look now. One robot never stops the others; how many took it."""
    if mongo_db is None:
        return 0
    now = now or datetime.now(timezone.utc)
    try:
        # بلا سقف: every online robot; one small row each.
        rows = list(mongo_db["sandy_nodes"].find(
            {"online": True}, {"node_id": 1, "user_id": 1, "firmware_version": 1}))
    except PyMongoError as exc:
        logger.warning("[ota] the robots could not be read: %s", exc)
        return 0
    told = 0
    for row in rows:
        owner, node_id = str(row.get("user_id") or ""), str(row.get("node_id") or "")
        try:
            told += bool(owner) and _tell(owner, node_id, str(row.get("firmware_version") or ""), now)
        except (PyMongoError, OSError, RuntimeError) as exc:
            logger.warning("[ota] %s skipped tonight: %s", node_id, exc)
    return told
