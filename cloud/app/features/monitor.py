"""What is wrong with the server, and the one report of it (24 Dec 2026): `sandy_monitor`.

Built on what already reports (ARCHITECTURE_MAP §2.14), never beside it: the breakers' states,
the schedule runner's ticks, the robots' `last_seen`, and two counts kept here because nothing
kept them (`note`: a voice call that could not open its model, a browser Steel would not give).

`WATCHED` are the few that alert: her chat model, voice, the browser, the background jobs, the
nightly backup, and a robot. Everything else goes into `report` and never alerts. The database
is watched apart: a server that cannot reach it cannot read whom to tell, nor keep an alert's
row, so `/health` answers 503 and the outside check (`scripts/uptime_check.py`) emails the owner;
the tick only remembers in memory when it first failed (`_db_down_since`), does nothing else
while it is down, and once it answers again tells the owners how long it was gone.

An alert is a push from the app (`tick`, every `TICK_MIN` minutes on the schedule runner): the
server's own to the owner's accounts only (`SANDY_OWNER_ACCOUNTS`), a robot's to the account it
is paired with only. One row an alert (`_id` `alert:<check>`, or `alert:robot:<node>`), opened
by a compare-and-set, so the same problem is told once until it is solved, and once more when
it is, with how long it lasted. A row no phone took yet (`told` false: the switch off, no APNs,
no token, his quiet hours) is tried again each tick; «solved» goes only to an alert that was
told. A new alert waits for the end of his quiet hours (a robot off at night is told in the
morning if it is still off, and not at all if it came back); «solved» in them comes silently. Behind `SWITCH`, off by default. Without APNs nothing is pushed and the row and the report still say it.

Nothing here keeps or says a person's words: a row is a word for what is wrong, the accounts
it goes to and its times; the report is states and counts; a push is a fixed sentence (`SAY`).
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.db import get_db

logger = logging.getLogger(__name__)

COLL = "sandy_monitor"
WATCHED = ("database", "model", "voice", "browser", "jobs", "backup", "robot")
# This many tries in a row that failed is an outage, not one bad call.
FAILS_IN_ROW = 3
# The nightly backup runs every 24 hours: past this, the last one failed or never ran.
BACKUP_STALE = timedelta(hours=26)
# A robot that is not heard for this long is gone, not a Wi-Fi blip.
ROBOT_GONE = timedelta(minutes=10)
# A robot gone longer than this before the monitor first saw it is not news.
ROBOT_RECENT = timedelta(hours=24)
# Rows read in one tick (robots gone, open alerts): the server's six and a robot each.
_OPEN_MAX = 500
# The chat model's own breaker: when it is open she answers from the fallback or not at all.
MODEL_BREAKER = "openai"

SWITCH = "monitor_alerts"
TICK_MIN = 2

# What each alert says, in both languages: (title, body). `back` is said when it is solved.
SAY = {
    "model": {"ar": ("نموذج المحادثة واقف", "ساندي ما عم توصل لنموذج المحادثة. رح أحكيلك لما يرجع."),
              "en": ("The chat model is down", "Sandy can't reach her chat model. You'll hear when it's back.")},
    "voice": {"ar": ("المكالمات واقفة", "آخر مكالمات ما قدرت تفتح صوت ساندي. رح أحكيلك لما ترجع."),
              "en": ("Calls are failing", "The last calls couldn't open Sandy's voice. You'll hear when they work.")},
    "browser": {"ar": ("المتصفح واقف", "المتصفح ما عم يفتح جلسات. رح أحكيلك لما يرجع."),
                "en": ("The browser is down", "The browser won't open sessions. You'll hear when it's back.")},
    "jobs": {"ar": ("الشغل بالخلفية واقف", "التذكيرات والمهام ما عم تمشي على وقتها. رح أحكيلك لما ترجع."),
             "en": ("Background jobs stopped", "Reminders and tasks aren't running on time. You'll hear when they do.")},
    "backup": {"ar": ("النسخة الاحتياطية ما انعملت", "آخر نسخة احتياطية سليمة صار عمرها أكتر من يوم."),
               "en": ("The backup didn't run", "The last good backup is more than a day old.")},
    "robot": {"ar": ("روبوتك مش متصل", "روبوتك مش متصل من عشر دقايق. شوف الكهربا والواي فاي."),
              "en": ("Your robot is offline", "Your robot has been offline for ten minutes. Check its power and Wi-Fi.")},
    "database": {"ar": ("قاعدة البيانات وقفت", "قاعدة البيانات وقفت."),
                 "en": ("The database was down", "The database was down.")},
    "back": {"ar": ("انحلّت: {title}", "رجع كل شي تمام بعد {span}."),
             "en": ("Solved: {title}", "All good again after {span}.")},
}

_lock = threading.Lock()
# When the tick first found the database not answering; None while it answers (this process).
_db_down_since: Optional[datetime] = None
_in_row: Dict[str, int] = {}


def init(mongo_db) -> None:
    try:
        mongo_db[COLL].create_index([("kind", 1), ("open", 1)], background=True)
    except PyMongoError as e:  # an index must not stop the boot
        logger.warning("[monitor] index: %s", e)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(at: Any) -> Optional[datetime]:
    if not isinstance(at, datetime):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def note(what: str, ok: bool) -> None:
    """One try of `voice` or `browser`: a success starts the count again."""
    with _lock:
        _in_row[what] = 0 if ok else _in_row.get(what, 0) + 1


def fails_in_row(what: str) -> int:
    with _lock:
        return _in_row.get(what, 0)


def tried(what: str) -> bool:
    """Whether it was tried since this process started: no fails of what was never tried says
    nothing about it."""
    with _lock:
        return what in _in_row


def _works(what: str) -> bool:
    """Whether what is no longer counted as failing did work since this process started: a restart
    forgets the count, and that is not the end of the outage."""
    from app.utils import circuit_breaker

    if what == "model":
        return circuit_breaker.answered(MODEL_BREAKER)
    return what not in ("voice", "browser") or tried(what) and not fails_in_row(what)


def _backup_at(db) -> Optional[datetime]:
    row = db[COLL].find_one({"_id": "backup"}) if db is not None else None
    return _utc((row or {}).get("at"))


def failing(db=None, now: Optional[datetime] = None) -> Dict[str, bool]:
    """Each watched check but the robots: True when it is failing now."""
    from app.services import schedule_runner
    from app.utils import circuit_breaker

    db = db if db is not None else get_db()
    now = now or _now()
    ticks = schedule_runner.health()
    backup = _backup_at(db)
    return {
        # HALF_OPEN is a probe still out: solved only once a call went through (CLOSED).
        "model": circuit_breaker.states().get(MODEL_BREAKER, "CLOSED") != "CLOSED",
        "voice": fails_in_row("voice") >= FAILS_IN_ROW,
        "browser": fails_in_row("browser") >= FAILS_IN_ROW,
        # Empty where another worker runs the jobs: that one says.
        "jobs": bool(ticks) and not ticks.get("ok", True),
        # Never marked yet is not a failure: the first night has not come.
        "backup": backup is not None and now - backup > BACKUP_STALE,
    }


def robots_gone(db=None, now: Optional[datetime] = None) -> List[Dict[str, str]]:
    """Paired robots not heard for `ROBOT_GONE`, heard within `ROBOT_RECENT`: ``{node_id, user_id}``."""
    db = db if db is not None else get_db()
    if db is None:
        return []
    now = now or _now()
    rows = db["sandy_nodes"].find(
        {"last_seen": {"$gte": now - ROBOT_RECENT, "$lt": now - ROBOT_GONE},
         "user_id": {"$nin": [None, ""]}},
        {"node_id": 1, "user_id": 1}).limit(_OPEN_MAX)
    return [{"node_id": str(r["node_id"]), "user_id": str(r["user_id"])} for r in rows
            if r.get("node_id")]


def report(db=None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The one report, for the owner's page: states and counts, no account and no words."""
    from app.services import apns
    from app.utils import circuit_breaker
    from app.integrations import error_tracking

    db = db if db is not None else get_db()
    now = now or _now()
    database = False
    if db is not None:
        try:
            db.command("ping")
            database = True
        except PyMongoError:
            database = False
    backup = _backup_at(db) if database else None
    since = now - timedelta(hours=24)
    crashes = db["sandy_robot_events"].count_documents(
        {"at": {"$gte": since}, "kind": "crash"}) if database else 0
    return {
        "at": now.isoformat(),
        "failing": failing(db, now) if database else {},
        "robots_gone": len(robots_gone(db, now)) if database else 0,
        "database": database,
        "backup_at": backup.isoformat() if backup else None,
        "in_row": {w: fails_in_row(w) for w in ("voice", "browser")},
        # The rest: said here, never alerted.
        "breakers": circuit_breaker.states(),
        "robot_crashes_24h": crashes,
        "push_ready": apns.is_configured(),
        "sentry": error_tracking.is_enabled(),
    }


def _owners() -> List[str]:
    from app import config
    return [u.strip() for u in config.SANDY_OWNER_ACCOUNTS.split(",") if u.strip()]


def _words(what: str, minutes: Optional[int]) -> tuple:
    from app.brain import lang
    language = lang.current()
    title, body = SAY[what][language]
    if minutes is None:
        return title, body
    back_title, back_body = SAY["back"][language]
    return back_title.format(title=title), back_body.format(span=lang.counted(minutes, "minute"))


def _tell(users: List[str], what: str, minutes: Optional[int] = None,
          at: Optional[datetime] = None) -> int:
    """Push it to each of these accounts that has the switch on; how many phones took it. A new
    alert waits for the end of the account's quiet hours; «solved» (`minutes`) comes silently."""
    from app.brain import lang
    from app.features import notify_prefs, push_tokens_store
    from app.services import apns
    from app.utils import flags

    took = 0
    for uid in users:
        if not flags.on(SWITCH, uid):
            continue
        wanted, silent = notify_prefs.push_rule(uid, "alert", at)
        if not wanted or (silent and minutes is None):
            continue
        with lang.using(lang.for_user(uid)):
            title, body = _words(what, minutes)
        for token in push_tokens_store.tokens_for_user(uid):
            ok, status = apns.send(token, title, body, data={"kind": "alert", "what": what},
                                   silent=silent)
            took += int(ok)
            if status == "gone":
                push_tokens_store.unregister_token(token, uid)
    return took


def _open(db, key: str, what: str, to: List[str], now: datetime,
          owner: str = "") -> bool:
    """True only for the tick that opened it: an alert already open is not opened again.
    ``owner``: the one account a robot's alert is about, so deleting it erases the row."""
    fields: Dict[str, Any] = {"kind": "alert", "what": what, "to": list(to), "open": True,
                              "since": now, "told": False}
    if owner:
        fields["user_id"] = owner
    try:
        done = db[COLL].update_one({"_id": key, "open": {"$ne": True}},
                                   {"$set": fields, "$unset": {"solved_at": ""}}, upsert=True)
    except DuplicateKeyError:   # it is open: another tick got there first
        return False
    return bool(done.modified_count or done.upserted_id is not None)


def _told_now(db, row: Dict[str, Any], now: datetime) -> None:
    """An open alert no phone has taken yet (the switch was off, no APNs, no token, his quiet
    hours): told now if one takes it, else tried again on the next tick."""
    if _tell(row.get("to") or [], row["what"], at=now):
        db[COLL].update_one({"_id": row["_id"], "open": True}, {"$set": {"told": True}})


def _close(db, key: str, now: datetime) -> Optional[Dict[str, Any]]:
    """The row as it was open, only for the tick that closed it."""
    return db[COLL].find_one_and_update({"_id": key, "open": True},
                                        {"$set": {"open": False, "solved_at": now}})


def _solved(row: Dict[str, Any], now: datetime) -> None:
    """Say it is solved, only to whoever was told it was failing."""
    if row.get("told"):
        _tell(row.get("to") or [], row["what"], _lasted(row, now), at=now)


def _lasted(row: Dict[str, Any], now: datetime) -> int:
    since = _utc(row.get("since")) or now
    return max(1, int((now - since).total_seconds() // 60))


def _robot_state(db, node_id: str, user_id: str, now: datetime) -> str:
    """``back`` (heard within `node_store.PRESENT_WITHIN`), ``theirs no more`` (unpaired, or
    another account's now: closed with nothing said), or ``gone``."""
    from app.features.node_store import PRESENT_WITHIN
    node = db["sandy_nodes"].find_one({"node_id": node_id}, {"user_id": 1, "last_seen": 1})
    if not node or str(node.get("user_id") or "") != user_id:
        return "theirs no more"
    seen = _utc(node.get("last_seen"))
    return "back" if seen is not None and now - seen <= PRESENT_WITHIN else "gone"


def _database_answers(db, now: datetime) -> bool:
    """False while the database does not answer: nothing can be read or kept, so only the time it
    first failed is remembered here. When it answers again the owners hear how long it was gone
    (the outside check emailed when it went)."""
    global _db_down_since
    try:
        db.command("ping")
    except PyMongoError as e:
        if _db_down_since is None:
            _db_down_since = now
            logger.warning("[monitor] the database does not answer: %s", type(e).__name__)
        return False
    since, _db_down_since = _db_down_since, None
    if since is not None:
        logger.info("[monitor] the database answers again")
        _tell(_owners(), "database", _lasted({"since": since}, now), at=now)
    return True


def tick(db=None, now: Optional[datetime] = None) -> None:
    """Open what is failing and tell it; close what is solved and say so. Never raises."""
    db = db if db is not None else get_db()
    if db is None:
        return
    now = now or _now()
    if not _database_answers(db, now):
        return
    try:
        owners = _owners()
        for what, bad in failing(db, now).items():
            key = f"alert:{what}"
            if bad and _open(db, key, what, owners, now):
                logger.warning("[monitor] %s is failing", what)
            elif not bad and _works(what) and (row := _close(db, key, now)):
                _solved(row, now)
                logger.info("[monitor] %s is solved", what)
        gone = {f"alert:robot:{r['node_id']}": r for r in robots_gone(db, now)}
        for key, r in gone.items():
            _open(db, key, "robot", [r["user_id"]], now, owner=r["user_id"])
        for row in list(db[COLL].find({"kind": "alert", "open": True}).limit(_OPEN_MAX)):
            if row["what"] == "robot" and row["_id"] not in gone:
                state = _robot_state(db, str(row["_id"]).split(":", 2)[-1],
                                     str(row.get("user_id") or ""), now)
                if state != "gone" and (closed := _close(db, row["_id"], now)):
                    if state == "back":
                        _solved(closed, now)
                    continue
            if not row.get("told"):
                _told_now(db, row, now)
    except PyMongoError as e:  # the next tick tries again
        logger.warning("[monitor] tick failed: %s", type(e).__name__)
