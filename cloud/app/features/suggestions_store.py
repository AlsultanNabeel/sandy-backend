"""What she offers to do on her own, from what he keeps asking (phase five, `routines` switch).

The night scan (`features/routines.py`) finds a request he made three times or more at a steady
beat and writes one row here per routine, with the ready call that would do it (`proposal`: an
existing tool and its arguments, never a new one). A row is `sandy_suggestions` under its user
(`scoped`), one per routine (a unique index on `(user_id, key)`):

  key        the routine's fingerprint      source   event | tool
  what       {name, args} that repeated     said     his words the last time (sealed), or None
  cadence    daily | weekly                 weekday  1..7 (Sunday first), weekly only
  at         "HH:MM" on his clock           seen     the last ten times it happened
  proposal   {tool, args}                   status   new | offered | accepted | refused | dropped | expired
  offers     [{at, channel}]                refusals how many times he said no
  made_id    what the yes made              created_at, answered_at
  expire_at  for new, offered and expired only (TTL, thirty days); dropped and accepted stay

Refused twice, or «never» once, is dropped for good: the row stays and the unique index keeps the
routine from being made again. Every channel that asks offers through `offer`, and the daily cap is
held here, by small rows of the same collection (`slot:<uid>:<day>:<n>`, a unique `_id` each); the
weekly email, which asks nothing, lists through `ready_unasked` and `listed_in`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.blocks._base import new_id
from app.db import get_db
from app.utils import ltm_crypto
from app.utils.tenant_db import scoped
from app.utils.time import as_utc

logger = logging.getLogger(__name__)

COLLECTION = "sandy_suggestions"
SWITCH = "routines"
SUGGESTIONS_A_DAY = 2
REFUSALS_TO_DROP = 2
OFFER_AGAIN_DAYS = 14
OFFERS_TO_EXPIRE = 3
KEEP_DAYS = 30
SEEN_KEPT = 10
NEW, OFFERED, ACCEPTED, REFUSED, DROPPED, EXPIRED = (
    "new", "offered", "accepted", "refused", "dropped", "expired")
# What may still come back: the rest are answered for good.
_OPEN = (NEW, OFFERED, REFUSED, EXPIRED)
SUGGESTION, SLOT = "suggestion", "slot"


def init_suggestions_store(mongo_db) -> None:
    if mongo_db is None:
        return
    for keys, extra in (([("user_id", 1), ("key", 1)], {"unique": True}),
                        ([("expire_at", 1)], {"expireAfterSeconds": 0})):
        try:
            mongo_db[COLLECTION].create_index(keys, background=True, **extra)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[suggestions] index %s skipped: %s", keys, exc)


def offered_to(user_id: str) -> bool:
    """Whether the `routines` switch is on for this account."""
    from app.utils import flags
    return bool(user_id) and flags.on(SWITCH, user_id)


def _coll():
    return scoped(get_db(), COLLECTION)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _out(doc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if doc is None:
        return None
    row = {k: v for k, v in doc.items() if k not in ("_id", "user_id")}
    row["id"] = doc["_id"]
    return row


def get(suggestion_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None or not suggestion_id:
        return None
    return _out(coll.find_one({"_id": str(suggestion_id), "kind": SUGGESTION}))


def listed() -> List[Dict[str, Any]]:
    """Every suggestion of his, the newest first."""
    coll = _coll()
    if coll is None:
        return []
    return [_out(d) for d in coll.find({"kind": SUGGESTION}).sort("created_at", -1).limit(100)]


def _seen(old: List[Any], new: List[datetime]) -> List[datetime]:
    """The last ``SEEN_KEPT`` times, oldest first, each once."""
    every = {(as_utc(t) or _now()).replace(microsecond=0) for t in [*old, *new]}
    return sorted(every)[-SEEN_KEPT:]


def note(routine: Dict[str, Any], proposal: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    """The routine as a suggestion: a new row, or the one there with the times it happened since.
    True when a row was made. A dropped or accepted one is never made again."""
    coll = _coll()
    if coll is None:
        return False
    now = now or _now()
    found = coll.find_one({"key": routine["key"], "kind": SUGGESTION})
    if found is not None:
        if found.get("status") in _OPEN:
            change: Dict[str, Any] = {"seen": _seen(found.get("seen") or [], routine["seen"]),
                                      "cadence": routine["cadence"], "weekday": routine.get("weekday"),
                                      "at": routine["at"], "proposal": proposal}
            if found.get("status") == EXPIRED and _since(change["seen"], found.get("answered_at")) > 0:
                # It came back after he let three offers pass: a new routine, asked afresh.
                change.update(status=NEW, offers=[], expire_at=now + timedelta(days=KEEP_DAYS))
            coll.update_one({"_id": found["_id"]}, {"$set": change})
        return False
    said = routine.get("said")
    row = {"_id": new_id(), "kind": SUGGESTION, "key": routine["key"], "source": routine["source"],
           "what": routine["what"],
           "said": ltm_crypto.encrypt_field(said) if said else None,
           "cadence": routine["cadence"], "weekday": routine.get("weekday"), "at": routine["at"],
           "seen": _seen([], routine["seen"]), "proposal": proposal, "status": NEW, "offers": [],
           "refusals": 0, "made_id": None, "created_at": now, "answered_at": None,
           "expire_at": now + timedelta(days=KEEP_DAYS)}
    try:
        coll.insert_one(row)
    except DuplicateKeyError:  # the other worker made it first
        return False
    return True


def _since(seen: List[Any], at: Any) -> int:
    """How many of the times it happened came after ``at``."""
    at = as_utc(at)
    return sum(1 for t in seen if at is None or (as_utc(t) or at) > at)


# ── what is said, and when it would run ────────────────────────────────────

def next_time(row: Dict[str, Any], now: Optional[datetime] = None) -> datetime:
    """The next time it would run on its own, on his clock."""
    from app.utils.time import USER_TZ
    local = (now or _now()).astimezone(USER_TZ)
    hour, minute = (int(x) for x in str(row.get("at") or "08:00").split(":"))
    at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if row.get("cadence") == "weekly" and row.get("weekday"):
        ahead = (int(row["weekday"]) - ((at.weekday() + 1) % 7 + 1)) % 7
        at += timedelta(days=ahead)
        if at <= local:
            at += timedelta(days=7)
    elif at <= local:
        at += timedelta(days=1)
    return at


def _when(row: Dict[str, Any], key: str) -> str:
    from app.brain import lang
    hour, minute = (int(x) for x in str(row.get("at") or "08:00").split(":"))
    time = lang.clock(hour, minute)
    if row.get("cadence") == "weekly":
        return lang.say(f"{key}_weekly", day=lang.say(f"routine_day_{int(row.get('weekday') or 1)}"), time=time)
    return lang.say(f"{key}_daily", time=time)


def _offer_part(row: Dict[str, Any]) -> str:
    from app.brain import lang
    tool, args = (row.get("proposal") or {}).get("tool"), (row.get("proposal") or {}).get("args") or {}
    key = "offer_task" if tool == "task_create" else "offer_device" if args.get("device") else "offer_reminder"
    return lang.say(key, when=_when(row, "when"))


def _said(row: Dict[str, Any]) -> str:
    from app.features import routines
    words = ltm_crypto.decrypt_field(row.get("said") or "") if row.get("said") else ""
    if not words or words.startswith(ltm_crypto._PREFIX):
        words = routines.described(row)
    return " ".join(words.split())[:120]


def text(row: Dict[str, Any]) -> str:
    """The offer in the turn's language: what she noticed, what she would do, and when."""
    from app.brain import lang
    key = "routine_offer_add" if (row.get("what") or {}).get("name") == "add" else "routine_offer"
    return lang.say(key, pattern=_when(row, "pattern"), said=_said(row), offer=_offer_part(row))


def summary(row: Dict[str, Any]) -> str:
    """What the held question names when it is let go («I took it you don't want to …»)."""
    from app.brain import lang
    return lang.say("suggestion_summary", offer=_offer_part(row))


# ── when one may be offered ─────────────────────────────────────────────────

def _day(now: datetime) -> str:
    from app.utils.time import USER_TZ
    return now.astimezone(USER_TZ).date().isoformat()


def offered_today(now: Optional[datetime] = None) -> int:
    coll = _coll()
    if coll is None:
        return 0
    return coll.count_documents({"kind": SLOT, "day": _day(now or _now())})


def may_offer(user_id: str, now: Optional[datetime] = None) -> bool:
    """Whether one may be offered to him now: the switch, «تنبيهات ساندي» on, outside his quiet
    hours, no Focus running, and the day's cap not reached (nothing is taken from it here)."""
    from app.features import focus_store, notify_prefs
    now = now or _now()
    if not offered_to(user_id):
        return False
    prefs = notify_prefs.get(user_id)
    if not prefs.get("proactive", True) or notify_prefs.quiet(prefs, now):
        return False
    if focus_store.active_focus():
        return False
    return offered_today(now) < SUGGESTIONS_A_DAY


def _unanswered(row: Dict[str, Any], now: datetime) -> bool:
    """An offer whose question lapsed with no answer at all (its hold lives minutes)."""
    last = as_utc(((row.get("offers") or [{}])[-1]).get("at"))
    return row.get("status") == OFFERED and last is not None and now - last > timedelta(hours=1)


def ready(limit: int = 3, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """What may be offered now, the most recently repeated first: new ones, one refused once
    that repeated `REPEATS` times since and `OFFER_AGAIN_DAYS` ago, and one offered whose
    question lapsed (its third such lapse expires it)."""
    from app.features.routines import REPEATS
    now = now or _now()
    out = []
    for row in listed():
        if _unanswered(row, now):
            row = ignored(row["id"]) or row
        status = row.get("status")
        if status == NEW:
            out.append(row)
        elif status == REFUSED and int(row.get("refusals") or 0) < REFUSALS_TO_DROP:
            answered = as_utc(row.get("answered_at"))
            if answered and now - answered >= timedelta(days=OFFER_AGAIN_DAYS) \
                    and _since(row.get("seen") or [], answered) >= REPEATS:
                out.append(row)
    out.sort(key=lambda r: max([as_utc(t) for t in r.get("seen") or []] or [now]), reverse=True)
    return out[:limit]


def ready_unasked(limit: int, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """What a summary that asks no question may list (the weekly email: he answers in the app):
    `ready`, with the switch and «تنبيهات ساندي» on. Quiet hours, Focus and the day's cap are for a
    question waiting on him, so they are not this one's. Nothing is marked until it reached him
    (`listed_in`)."""
    from app.features import notify_prefs
    from app.utils.user_profiles import current_user_id
    uid = str(current_user_id() or "")
    if not offered_to(uid) or not notify_prefs.get(uid).get("proactive", True):
        return []
    return ready(limit, now)


def listed_in(rows: List[Dict[str, Any]], channel: str, now: Optional[datetime] = None) -> None:
    """These reached him on ``channel`` with no question waiting: marked offered there, so one he
    leaves unanswered goes back after the hour like any other (`ready`), its third lapse expiring it."""
    coll = _coll()
    now = now or _now()
    for row in rows if coll is not None else []:
        coll.update_one({"_id": row["id"], "status": row["status"]}, {
            "$set": {"status": OFFERED}, "$push": {"offers": {"at": now, "channel": channel}}})


def _take_slot(now: datetime) -> bool:
    """One of the day's offers, taken: the insert that succeeds holds it, so two workers at the
    same moment never pass the cap."""
    from app.utils.user_profiles import current_user_id
    coll = _coll()
    if coll is None:
        return False
    day = _day(now)
    for n in range(SUGGESTIONS_A_DAY):
        slot = f"slot:{current_user_id()}:{day}:{n}"
        try:
            coll.insert_one({"_id": slot, "kind": SLOT, "key": slot, "day": day,
                             "expire_at": now + timedelta(days=2)})
            return True
        except DuplicateKeyError:
            continue
    return False


def offer(row: Dict[str, Any], channel: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The held question that offers ``row`` (asked in its own words, its yes runs
    `suggestion_accept`), the day's cap taken and the row marked offered on ``channel``; None
    when it may not be offered now or another took it first."""
    from app.brain import confirm
    from app.utils.user_profiles import current_user_id
    now = now or _now()
    if not may_offer(str(current_user_id() or ""), now):
        return None
    coll = _coll()
    if coll is None or row.get("status") not in (NEW, REFUSED) or not _take_slot(now):
        return None
    done = coll.update_one({"_id": row["id"], "status": row["status"]}, {
        "$set": {"status": OFFERED}, "$push": {"offers": {"at": now, "channel": channel}}})
    if not done.modified_count:
        return None
    _note(row["id"], OFFERED)
    held = confirm.hold([{"tool": "suggestion_accept", "args": {"id": row["id"]},
                          "summary": summary(row), "destructive": False}])
    return {**held, "asked": text(row)}


def _note(suggestion_id: str, did: str) -> None:
    from app.features import trace_store
    trace_store.note_suggestion(suggestion_id, did)


# ── his answer ──────────────────────────────────────────────────────────────

def claim(row: Dict[str, Any]) -> bool:
    """His yes, taken by one caller only: the status moves here, before the call runs."""
    coll = _coll()
    return coll is not None and bool(coll.update_one(
        {"_id": row["id"], "kind": SUGGESTION, "status": row["status"]},
        {"$set": {"status": ACCEPTED}}).modified_count)


def unclaim(row: Dict[str, Any]) -> None:
    """Its call did not work: the offer is as it was."""
    coll = _coll()
    if coll is not None:
        coll.update_one({"_id": row["id"], "status": ACCEPTED}, {"$set": {"status": row["status"]}})


def accepted(suggestion_id: str, made_id: Optional[str]) -> None:
    coll = _coll()
    if coll is None:
        return
    coll.update_one({"_id": str(suggestion_id), "kind": SUGGESTION},
                    {"$set": {"status": ACCEPTED, "made_id": made_id, "answered_at": _now()},
                     "$unset": {"expire_at": ""}})
    _note(suggestion_id, ACCEPTED)


def refuse(suggestion_id: str, never: bool = False) -> Optional[Dict[str, Any]]:
    """His no: a refusal counted; the second, or «never», drops it for good."""
    coll = _coll()
    row = get(suggestion_id)
    if coll is None or row is None or row.get("status") in (ACCEPTED, DROPPED):
        return row
    refusals = int(row.get("refusals") or 0) + 1
    dropped = never or refusals >= REFUSALS_TO_DROP
    change: Dict[str, Any] = {"$set": {"status": DROPPED if dropped else REFUSED, "refusals": refusals,
                                       "answered_at": _now()}}
    if dropped:
        change["$unset"] = {"expire_at": ""}
    coll.update_one({"_id": row["id"]}, change)
    _note(row["id"], DROPPED if dropped else REFUSED)
    return get(row["id"])


def ignored(suggestion_id: str) -> Optional[Dict[str, Any]]:
    """An offer he did not answer (another request, two unclear answers, or none): not a no; the
    third one expires it, else it may be offered again."""
    coll = _coll()
    row = get(suggestion_id)
    if coll is None or row is None or row.get("status") != OFFERED:
        return row
    gone = len(row.get("offers") or []) >= OFFERS_TO_EXPIRE
    back = REFUSED if int(row.get("refusals") or 0) else NEW
    coll.update_one({"_id": row["id"], "status": OFFERED},
                    {"$set": {"status": EXPIRED if gone else back,
                              **({"answered_at": _now()} if gone else {})}})
    if gone:
        _note(row["id"], EXPIRED)
    return get(row["id"])


def answer(suggestion_id: str, said: str) -> Dict[str, Any]:
    """His answer from the app: yes runs it as his yes in the chat does (the day's cap untouched:
    he opened it), no is a refusal, never drops it."""
    if said == "yes":
        from app.brain import tools
        from app.brain.ctx import TurnCtx
        from app.utils.user_profiles import current_user_id
        ctx = TurnCtx(user_id=str(current_user_id() or ""), source="app", confirmed=True)
        return tools.execute("suggestion_accept", {"id": suggestion_id}, ctx)
    row = refuse(suggestion_id, never=said == "never")
    return {"ok": row is not None, "status": (row or {}).get("status")}
