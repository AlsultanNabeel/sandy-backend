"""The Steel sessions fills hold (`browser_job` opens them): each is closed and billed once, by its
holder, by the minute's sweep when its holder is gone, before the process ends, or as the next one
boots. How long a session has left and what a fill has cost so far are read here too."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from pymongo.errors import PyMongoError

from app import config
from app.db import get_db
from app.features.browser_store import (
    APPROVED, COLLECTION, DONE, FAILED, HANDED, OPEN, STOPPED, _HOLDING, _aware, _now, _on_her_face, _save,
)

logger = logging.getLogger(__name__)

# How long a connection of a fill is given to close (`browser_cdp.closing`).
STOP_S = 5
BEAT_S = 5
# Steel closes the session at its own limit (`steel_client.SESSION_MS`, 15 minutes on our plan, no
# way to extend it), and a fill's parts can add up past it (six minutes of work, five waiting for
# his yes, five handed to him). Every wait is cut to what the session has left, less this margin,
# so the fill ends itself, told plainly, before the page dies under it.
SESSION_MARGIN_S = 60


def _release(row: Dict[str, Any], timeout: Optional[float] = None) -> bool:
    """Its session closed, billed once from when it opened, by whoever gets there first (its
    holder, his no, the stop); True once Steel has it closed. ``timeout`` for each call to Steel."""
    from app.integrations import steel_client
    wait = {"timeout": timeout} if timeout else {}
    db = get_db()
    steel_id = str(row.get("steel_id") or "")
    if db is None or not steel_id:
        return False
    try:
        claimed = db[COLLECTION].find_one_and_update(
            {"_id": str(row.get("_id") or row.get("id") or ""), "closed_at": None}, {"$set": {"closed_at": _now()}})
    except PyMongoError:
        logger.warning("[browser] could not mark a session closed", exc_info=True)
        claimed = row
    if claimed is None:
        # Another closed it already: asked again, never billed again, so its holder knows.
        return steel_client.closed(steel_id, **wait) or steel_client.release(steel_id, **wait)
    began = row.get("created_at")
    if isinstance(began, datetime) and began.tzinfo is None:
        began = began.replace(tzinfo=timezone.utc)
    seconds = max(0.0, (_now() - began).total_seconds()) if isinstance(began, datetime) else 0.0
    # Steel closes a session itself after `SESSION_MS`: never billed past that.
    return steel_client.release(steel_id, min(seconds, steel_client.SESSION_MS / 1000), **wait)


# While Steel has not closed a session, its holder asks again this often, the gate still on it.
SHUT_S = 15


async def _shut(row: Dict[str, Any]) -> None:
    """Its session closed at Steel before the gate comes off it: while Steel has not closed it,
    the gate stays on and Steel is asked again, until Steel's own time for it is up."""
    from app.integrations import steel_client
    began = row.get("created_at")
    if isinstance(began, datetime) and began.tzinfo is None:
        began = began.replace(tzinfo=timezone.utc)
    ends = (began if isinstance(began, datetime) else _now()) + timedelta(milliseconds=steel_client.SESSION_MS)
    while not _release(row):
        if _now() >= ends:
            logger.error("[browser] Steel never closed a session; its own time is up")
            return
        await asyncio.sleep(SHUT_S)


# A fill that has not beaten for this long has no holder any more (its worker died).
STALE_S = 120
# One closed longer ago than this is not told any more: he has moved on.
UNTOLD = timedelta(hours=1)


def _cut(db, job_id: str, statuses: tuple, reason: str) -> bool:
    """A fill whose holder is gone or going, marked failed. One cut after his yes may have been
    sent already: that is kept (`maybe_sent`), so he is never told nothing went (`told`)."""
    for _ in range(3):                        # his yes may come between the read and the write
        row = db[COLLECTION].find_one({"_id": job_id}, {"status": 1}) or {}
        if row.get("status") not in statuses:
            return False
        if db[COLLECTION].update_one(
                {"_id": job_id, "status": row["status"]},
                {"$set": {"status": FAILED, "reason": reason, "maybe_sent": row["status"] == APPROVED,
                          "updated_at": _now()}}).modified_count:
            return True
    return False


def sweep() -> int:
    """Every session no one holds any more, closed and billed on its account (every minute,
    `schedule_runner`): a fill or a handed page whose holder stopped beating, a fill that ended
    without closing. How many were looked at."""
    from app.features import browser_told
    from app.features import trace_store
    db = get_db()
    if db is None:
        return 0
    now = _now()
    stale = now - timedelta(seconds=STALE_S)
    try:
        rows = list(db[COLLECTION].find({"$or": [
            {"status": {"$in": [*_HOLDING, HANDED]}, "closed_at": None, "beat_at": {"$lt": stale}},
            # Closed just now, its end never written: he still has to be told.
            {"status": {"$in": list(_HOLDING)}, "closed_at": {"$gte": now - UNTOLD, "$lt": stale}, "beat_at": {"$lt": stale}},
            {"status": {"$in": [DONE, FAILED, STOPPED]}, "closed_at": None, "updated_at": {"$lt": stale}}]}).limit(100))
    except PyMongoError:
        logger.warning("[browser] the sweep could not read", exc_info=True)
        return 0
    for r in rows:
        lost = r.get("status") in _HOLDING and _cut(db, r["_id"], _HOLDING, "lost")
        with trace_store.background(str(r.get("user_id") or ""), "browser_sweep", keep=True):
            _release(r)
        if lost:
            # Its holder died with it: no one else tells him.
            browser_told._tell_as(str(r.get("user_id") or ""), r["_id"])
            _on_her_face(str(r.get("user_id") or ""))
    return len(rows)


async def _beating(job_id: str) -> None:
    """While a fill holds its session: it beats (`beat_at`), so `sweep` leaves it be."""
    while True:
        await asyncio.sleep(BEAT_S)
        _save(job_id, beat_at=_now())


# The fills whose session this process holds, by id ({row, user_id}): closed before it ends.
_HELD: Dict[str, Dict[str, Any]] = {}
_HELD_LOCK = threading.Lock()
# A process that is ending gives each session this long to close at Steel, and all of them
# `EXIT_S`: what is left is logged by its id, for the next boot (`close_orphans`) to close.
CLOSE_S = 3
EXIT_S = 10
# Closed once, whatever number of stop signals come (gunicorn's worker gets its master's too).
_CLOSED = threading.Event()


def _master() -> str:
    """The server this process runs under: its master's pid and when that master began (a
    restarted dyno's master has the same pid, never the same start)."""
    ppid = os.getppid()
    try:
        with open(f"/proc/{ppid}/stat", encoding="ascii") as f:
            began = f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        began = ""
    return f"{ppid}:{began}"


# Which process holds a fill's session (`holder` on its row): its dyno, its server, its pid.
# Read as this module is imported, in the worker itself (the server does not preload the app).
HOLDER = {"dyno": os.getenv("DYNO", ""), "master": _master(), "pid": os.getpid()}


def close_held() -> int:
    """Before this process ends (a restart, a deploy): every session it holds is closed at Steel
    now, in the caller's own thread (no pool: at the interpreter's exit they take no more work),
    `CLOSE_S` for each and `EXIT_S` for all; its fill failed. How many were closed."""
    from app.features import browser_told
    from app.features import trace_store
    db = get_db()
    held = list(_HELD.values())
    ends, done = time.monotonic() + EXIT_S, 0
    for h in held:
        row = h["row"]
        steel_id = str(row.get("steel_id") or "")
        if time.monotonic() >= ends:
            logger.warning("[browser] session %s was not closed: the process ran out of time", steel_id)
            continue
        if db is not None:
            try:
                _cut(db, row["_id"], OPEN, "restart")
            except PyMongoError:
                logger.warning("[browser] could not mark a fill ended by a restart", exc_info=True)
        with trace_store.background(h["user_id"], "browser_exit", keep=True):
            if _release(row, timeout=CLOSE_S):
                done += 1
            else:
                logger.warning("[browser] session %s did not close before the process ended", steel_id)
        if time.monotonic() < ends:
            # The fill dies with the process: told where he asked, before it goes.
            browser_told._tell_as(h["user_id"], row["_id"])
            _on_her_face(h["user_id"])
    if held:
        logger.info("[browser] %d of %d open session(s) closed before the process ended", done, len(held))
    return done


def close_on_exit() -> None:
    """The process's stop signals close the sessions it holds first (`close_held`, right in the
    handler), then do what they did. On the main thread only, where signals are handled."""
    import signal
    if threading.current_thread() is not threading.main_thread():
        return
    _CLOSED.clear()

    def closing(before):
        def handler(signum, frame):
            if not _CLOSED.is_set():
                _CLOSED.set()
                try:
                    close_held()
                except (PyMongoError, OSError, RuntimeError):  # the process is ending: it goes on
                    logger.exception("[browser] closing the open sessions failed")
            if callable(before):
                before(signum, frame)
            elif before == signal.SIG_DFL:
                signal.signal(signum, signal.SIG_DFL)
                os.kill(os.getpid(), signum)
        return handler
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
        signal.signal(sig, closing(signal.getsignal(sig)))


# A session at Steel none of our rows knows is a read's own (`web_page.read_signed_in`) until
# it is this old; past it, no process of ours holds it.
ORPHAN_S = 60


def _pid_alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _held_elsewhere(row: Dict[str, Any], now: datetime) -> bool:
    """Whether a live process of ours other than this one holds the row's session: on another
    dyno while it beats; on this one only under the same server, its worker alive."""
    h = row.get("holder") or {}
    if h.get("dyno") != HOLDER["dyno"]:
        beat = _aware(row.get("beat_at"))
        return beat is not None and now - beat < timedelta(seconds=STALE_S)
    if h.get("master") != HOLDER["master"] or h.get("pid") == HOLDER["pid"]:
        return False          # this dyno's server before, or this very process, which holds nothing yet
    return _pid_alive(h.get("pid"))


def close_orphans() -> int:
    """As a worker boots: every session this environment opened (its mark, `steel_client.MARK_KEY`)
    that no live process of ours holds is closed at once, not left for the sweep (a process that
    ended without closing it). Another environment's session, or one whose mark cannot be read,
    is never touched: the Steel account is shared, and Steel closes it itself after
    `SESSION_MS`. How many were closed."""
    from app.features import browser_told
    from app.features import trace_store
    from app.integrations import steel_client
    db = get_db()
    if db is None or not steel_client.configured():
        return 0
    try:
        live = steel_client.live_sessions()
    except steel_client.SteelError as exc:
        logger.warning("[browser] could not list Steel's open sessions at boot: %s", exc)
        return 0
    now, done = _now(), 0
    for s in live:
        if s.get("mark") != config.ENV_MARK:
            continue
        try:
            row = db[COLLECTION].find_one({"steel_id": s["id"], "closed_at": None})
        except PyMongoError:
            logger.warning("[browser] could not read the fill of session %s", s["id"], exc_info=True)
            continue
        if row is None:
            began = _aware(s.get("created_at"))
            if began is not None and now - began < timedelta(seconds=ORPHAN_S):
                continue
            closed = steel_client.release(s["id"], timeout=CLOSE_S)
        elif _held_elsewhere(row, now):
            continue
        else:
            cut = False
            try:
                cut = _cut(db, row["_id"], OPEN, "restart")
            except PyMongoError:
                logger.warning("[browser] could not mark a fill ended by a restart", exc_info=True)
            with trace_store.background(str(row.get("user_id") or ""), "browser_orphan", keep=True):
                closed = _release(row, timeout=CLOSE_S)
            if cut:
                # The process that ran it died with no word: he is told here, where he asked.
                browser_told._tell_as(str(row.get("user_id") or ""), row["_id"])
            _on_her_face(str(row.get("user_id") or ""))
        if closed:
            done += 1
        else:
            logger.warning("[browser] session %s left open at boot did not close", s["id"])
    if done:
        logger.info("[browser] %d session(s) no process held closed at boot", done)
    return done


def _session_left(row: Dict[str, Any]) -> float:
    """Seconds the fill's Steel session has left before `SESSION_MARGIN_S`, from when the fill began."""
    from app.integrations import steel_client
    began = _aware(row.get("created_at"))
    if began is None:
        return float(steel_client.SESSION_MS / 1000 - SESSION_MARGIN_S)
    return steel_client.SESSION_MS / 1000 - SESSION_MARGIN_S - (_now() - began).total_seconds()


def _spent(row: Dict[str, Any]) -> float:
    """What the fill has cost so far: its model calls and fees on its trace, and its Steel time."""
    from app.features import pricing, trace_store
    trace = trace_store.current()
    began = row.get("created_at")
    if isinstance(began, datetime) and began.tzinfo is None:
        began = began.replace(tzinfo=timezone.utc)
    hours = (_now() - began).total_seconds() / 3600 if isinstance(began, datetime) else 0.0
    return (trace.cost() if trace is not None else 0.0) + pricing.fee("steel_hour") * hours


def stop_for(user_id: str, site: str = "") -> None:
    """Every open fill of his (on ``site`` alone, when named) stops and its session closes now:
    the emergency stop (`stop_all.stop`), the account deleted or reset (`account_delete`),
    «طلّعها» on a site (`browser_sites.sign_out`). A holder that sees it lets the page go."""
    db = get_db()
    if db is None or not user_id:
        return
    query: Dict[str, Any] = {"user_id": str(user_id), "status": {"$in": list(OPEN)}}
    if site:
        query["site"] = str(site)
    # Called with his own id, in his own request or his account's erasing: raw, by his id only.
    rows = list(db[COLLECTION].find(query, {"steel_id": 1, "created_at": 1, "status": 1}).limit(50))
    for r in rows:
        db[COLLECTION].update_one({"_id": r["_id"], "user_id": str(user_id)},
                                  {"$set": {"status": STOPPED, "updated_at": _now()}})
        _release(r)
    if rows:
        _on_her_face(str(user_id))
