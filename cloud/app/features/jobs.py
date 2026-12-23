"""Background work (phase nine, `ARCHITECTURE_MAP.md` §2.4e): a long request («قارنيلي بين…»,
«لخّصيلي هالمواقع») she answers at once with «بشتغل عليها وبخبّرك لما أخلص», runs on a pool of
its own, and tells when it ends.

- `start` writes the row first, then counts it with those before it (two open per account,
  `config.SANDY_JOBS_DAILY` a day, `config.SANDY_JOBS` running in one process), and runs
  `brain/job_runner.run` on the pool. The same request in the same minute is the same job.
- It only reads (`blocks/tasks.ALLOWED`): nothing it does stays, so it asks no question.
- `tell` tells its end once, whoever gets there first: always in the chat it was asked from (a
  call's in his voice memory), on a call he still has open through the call's inbox
  (`api/voice_ws/inbox`), or else on his phone.
- `sweep` (every minute, `schedule_runner`) ends as `restart` a job whose process died, and
  tells it.
- His emergency stop (`stop_all`) and «وقّفي المقارنة» (`job_stop`) stop it.

``sandy_jobs`` rows are scoped to the account; his words and the result are sealed. Kept a
week. Behind the ``jobs`` switch.
"""
from __future__ import annotations

import contextvars
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app import config
from app.db import get_db
from app.utils import flags
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

SWITCH = "jobs"
COLLECTION = "sandy_jobs"
KEEP = timedelta(days=7)
RUNNING, DONE, FAILED, STOPPED = "running", "done", "failed", "stopped"
ENDED = (DONE, FAILED, STOPPED)
# One job's own limits: model steps, seconds, tokens.
JOB_STEPS = 8
JOB_RUN_S = 4 * 60
JOB_TOKENS = 24_000
# Open at once for one account.
EACH = 2
# A running job beats with every step; one silent this long lost its process.
STALE_S = JOB_RUN_S + 60
TITLE_MAX = 60
REQUEST_MAX = 2_000
RESULT_MAX = 4_000
_SEALED = ("request", "result")


class Busy(RuntimeError):
    """No job now: ``code`` names why (`lang` phrase «job_<code>»)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def init_jobs(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index([("user_id", 1), ("created_at", -1)], background=True)
        mongo_db[COLLECTION].create_index([("status", 1), ("beat_at", 1)], background=True)
        mongo_db[COLLECTION].create_index("expire_at", expireAfterSeconds=0, background=True)
    except PyMongoError as exc:
        logger.warning("[jobs] index skipped: %s", exc)


def _coll():
    return scoped(get_db(), COLLECTION, bump=False)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _opened(row: Dict[str, Any]) -> Dict[str, Any]:
    from app.utils.ltm_crypto import decrypt_field
    return {**{k: v for k, v in row.items() if k not in ("_id", "user_id")}, "id": row["_id"],
            **{k: decrypt_field(row[k]) for k in _SEALED if isinstance(row.get(k), str) and row[k]}}


def get(job_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None or not job_id:
        return None
    try:
        row = coll.find_one({"_id": str(job_id)})
    except PyMongoError:
        logger.warning("[jobs] could not read job %s", job_id, exc_info=True)
        return None
    return _opened(row) if row else None


def _find(query: Dict[str, Any], limit: int) -> List[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return []
    try:
        return [_opened(r) for r in coll.find(query).sort("created_at", -1).limit(limit)]
    except PyMongoError:
        logger.warning("[jobs] could not read his jobs", exc_info=True)
        return []


def listed(limit: int = 20) -> List[Dict[str, Any]]:
    """His jobs, newest first."""
    return _find({}, limit)


def open_jobs() -> List[Dict[str, Any]]:
    return _find({"status": RUNNING}, EACH * 2)


def unseen(limit: int = 5) -> List[Dict[str, Any]]:
    """The jobs that ended done or failed and he has not seen, newest first."""
    return _find({"status": {"$in": [DONE, FAILED]}, "seen": False}, limit)


def seen(ids: List[str]) -> None:
    coll = _coll()
    if coll is not None and ids:
        coll.update_many({"_id": {"$in": [str(i) for i in ids]}}, {"$set": {"seen": True}})


def _save(job_id: str, **fields: Any) -> None:
    from app.utils.ltm_crypto import encrypt_field
    coll = _coll()
    if coll is None:
        return
    sealed = {k: encrypt_field(v) if k in _SEALED and v else v for k, v in fields.items()}
    try:
        coll.update_one({"_id": str(job_id)}, {"$set": sealed})
    except PyMongoError:
        logger.warning("[jobs] could not save job %s", job_id, exc_info=True)


def running(job_id: str) -> bool:
    row = get(job_id)
    return bool(row) and row.get("status") == RUNNING


def step(job_id: str, n: int, line: str) -> None:
    """The job took its ``n``th step (``line``: what it does now, in his words, for the app)."""
    coll = _coll()
    if coll is not None:
        coll.update_one({"_id": str(job_id), "status": RUNNING},
                        {"$set": {"steps": int(n), "line": str(line or "")[:120], "beat_at": _now()}})


def finish(job_id: str, status: str, *, result: str = "", reason: str = "") -> Optional[Dict[str, Any]]:
    """The job ended (never one already ended: a stop wins over a late result); its row, or
    None when it had already ended."""
    from app.utils.ltm_crypto import encrypt_field
    coll = _coll()
    if coll is None:
        return None
    change = {"status": status, "ended_at": _now(), "reason": reason or None}
    if result:
        change["result"] = encrypt_field(result[:RESULT_MAX])
    done = coll.update_one({"_id": str(job_id), "status": RUNNING}, {"$set": change}).modified_count
    if not done:
        return None
    _on_her_face()
    return get(job_id)


def _on_her_face(user_id: str = "") -> None:
    """A job that starts or ends shows on his robots' faces (`robot_busy`); ``user_id`` where
    his scope is not open."""
    from app.features import robot_busy
    if user_id:
        robot_busy.show_for(user_id)
    else:
        robot_busy.show_on_robots()


# Jobs run on a pool of their own, never on the shared workers.
_POOL = ThreadPoolExecutor(max_workers=max(1, config.SANDY_JOBS), thread_name_prefix="SandyJob")
_SLOTS = threading.BoundedSemaphore(max(1, config.SANDY_JOBS))


def _day_start(now: datetime) -> datetime:
    from app.utils.time import USER_TZ
    local = now.astimezone(USER_TZ)
    return datetime(local.year, local.month, local.day, tzinfo=USER_TZ).astimezone(timezone.utc)


def _admitted(job_id: str, user_id: str, began: datetime) -> None:
    """Busy unless this job, already written, is within his limits, counted with every job
    written before it, so two begun at once never both get past one."""
    from app.blocks import _base
    db = get_db()
    before = {"user_id": str(user_id), **_base.written_before(job_id, began)}
    try:
        if db[COLLECTION].count_documents({**before, "status": RUNNING}) >= EACH:
            raise Busy("too_many")
        if db[COLLECTION].count_documents({**before, "created_at": {"$gte": _day_start(began)},
                                           "$or": before["$or"]}) >= config.SANDY_JOBS_DAILY:
            raise Busy("daily_cap")
    except PyMongoError:
        logger.warning("[jobs] could not count his jobs", exc_info=True)
        raise Busy("too_many") from None


def _same(key: str, now: datetime) -> Optional[str]:
    """A job of the same request begun this minute: the same job."""
    coll = _coll()
    row = coll.find_one({"key": key, "created_at": {"$gte": now - timedelta(minutes=1)}}) if coll is not None else None
    return row["_id"] if row else None


def start(request: str, title: str, *, user_id: str, thread_id: str, source: str,
          language: str) -> str:
    """A job of ``request`` begun; its id. Raises Busy past a limit."""
    from app.blocks import _base
    from app.brain.matching import match_key
    coll = _coll()
    if coll is None or get_db() is None:
        raise RuntimeError("no tenant")
    now = _now()
    key = match_key(request)[:200]
    same = _same(key, now)
    if same:
        return same
    if not _SLOTS.acquire(blocking=False):
        # Full with his own, or with everyone's: only the first is said to be his.
        raise Busy("too_many" if len(open_jobs()) >= EACH else "busy")
    job_id = _base.new_id()
    try:
        from app.utils.ltm_crypto import encrypt_field
        coll.insert_one({"_id": job_id, "title": str(title or "").strip()[:TITLE_MAX],
                         "request": encrypt_field(str(request)[:REQUEST_MAX]), "key": key,
                         "status": RUNNING, "steps": 0, "line": "", "source": source,
                         "thread_id": str(thread_id or ""), "lang": language, "result": None,
                         "card": None, "told": [], "told_at": None, "seen": False,
                         "created_at": now, "began_us": _base.began_us(now), "beat_at": now, "ended_at": None,
                         "expire_at": now + KEEP})
        _admitted(job_id, user_id, now)
    except BaseException:
        _SLOTS.release()
        try:
            coll.delete_one({"_id": job_id})
        except PyMongoError:
            logger.warning("[jobs] could not drop a job that never began", exc_info=True)
        raise
    _on_pool(job_id, user_id)
    _on_her_face()
    return job_id


def _on_pool(job_id: str, user_id: str) -> None:
    from app.brain import job_runner

    def run():
        try:
            job_runner.run(job_id, user_id)
        finally:
            _SLOTS.release()
    try:
        _POOL.submit(contextvars.copy_context().run, run)
    except RuntimeError:
        # The process is ending: the job never begins, and ends as a restart.
        _SLOTS.release()
        row = finish(job_id, FAILED, reason="restart")
        if row:
            tell(row)


def stop(job_id: str) -> Optional[Dict[str, Any]]:
    """He stopped it: it ends now, and its runner stops at its next step. Never told: he knows."""
    row = finish(job_id, STOPPED, reason="his")
    if row:
        _save(job_id, told_at=_now(), seen=True)
    return row


def stop_for(user_id: str) -> int:
    """Every job of this account still running stops (his emergency stop): how many."""
    db = get_db()
    if db is None or not user_id:
        return 0
    try:
        stopped = db[COLLECTION].update_many(
            {"user_id": str(user_id), "status": RUNNING},
            {"$set": {"status": STOPPED, "reason": "his", "ended_at": _now(), "told_at": _now(),
                      "seen": True}}).modified_count
    except PyMongoError:
        logger.warning("[jobs] could not stop the jobs of %s", user_id, exc_info=True)
        return 0
    if stopped:
        _on_her_face(str(user_id))
    return stopped


def told_text(row: Dict[str, Any]) -> str:
    """What came of a job, in his language (the turn's)."""
    from app.brain import lang
    title = row.get("title") or ""
    if row.get("status") == DONE:
        return lang.say("job_done", title=title, result=row.get("result") or lang.say("job_nothing_found"))
    if row.get("reason") == "restart":
        return lang.say("job_restart", title=title)
    return lang.say("job_failed", title=title)


def tell(row: Dict[str, Any]) -> None:
    """Its end told once, whoever gets there first: in the chat it came from (a call's in his
    voice memory), and on a call he has open, else on his phone. The hub shows it till seen."""
    from app.brain import lang
    from app.services import schedule_sync
    uid, job_id = str(row.get("user_id") or _uid()), str(row.get("id") or row.get("_id"))
    coll = _coll()
    try:
        claimed = coll is not None and coll.find_one_and_update(
            {"_id": job_id, "told_at": None}, {"$set": {"told_at": _now()}}) is not None
    except PyMongoError:
        logger.warning("[jobs] could not mark job %s told", job_id, exc_info=True)
        claimed = False
    if not claimed:
        return
    with lang.using(row.get("lang") or lang.AR):
        body = told_text(row)
        where = [_in_chat(uid, row, body, parts_of(uid, row))]
        where.append("call" if _on_call(uid, job_id, body) else "push" if push(uid, body) else "")
    _save(job_id, told=[w for w in where if w])
    schedule_sync.changed("hub")
    logger.info("[jobs] job %s ended %s, told by %s", job_id, row.get("status"), [w for w in where if w])


def _uid() -> str:
    from app.utils.user_profiles import current_user_id
    return str(current_user_id() or "")


def parts_of(uid: str, row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the app shows under a done job's result (`brain/parts.from_text`: its comparison
    and links), for a chat job of an account with the `chat_parts` switch; none otherwise."""
    from app.brain import parts
    if row.get("status") != DONE or row.get("source") != "chat" or not row.get("result") \
            or not parts.on(uid):
        return []
    try:
        return parts.from_text(str(row["result"]), str(row.get("request") or ""))
    except (TypeError, ValueError, KeyError, AttributeError):
        logger.warning("[jobs] a result's parts could not be read", exc_info=True)
        return []


def _in_chat(uid: str, row: Dict[str, Any], body: str, parts: List[Dict[str, Any]]) -> str:
    from app.api.conversations_api import say_in
    from app.brain import stm
    if row.get("source") == "chat" and row.get("thread_id"):
        return "chat" if say_in(get_db(), uid, row["thread_id"], body, reply_parts=parts) else ""
    # Asked on a call: the next call remembers it.
    stm.save(uid, uid, "", body, via="background", source="voice")
    return "chat"


def _on_call(uid: str, job_id: str, body: str) -> bool:
    """On a call he has open, said there at its next quiet moment (`voice_ws/inbox`): if it is
    not said within `inbox.SAY_S`, or the call ends, his phone is told instead."""
    from app.api.voice_ws import calls, inbox
    if not calls.live(uid):
        return False
    return inbox.put(uid, job_id, body)


def push(uid: str, body: str) -> bool:
    """On his phone, quiet in his quiet hours; False with no push keys or no phone."""
    from app.brain import lang
    from app.features import notify_prefs, push_tokens_store
    from app.services import apns
    if not apns.is_configured():
        return False
    wanted, silent = notify_prefs.push_rule(uid, "job")
    if not wanted:
        return False
    sent = False
    for token in push_tokens_store.tokens_for_user(uid):
        ok, status = apns.send(token, lang.say("push_title"), body[:180],
                               data={"kind": "job", "sync": "chat"}, silent=silent)
        sent = sent or ok
        if not ok and status == "gone":
            push_tokens_store.unregister_token(token)
    return sent


def _tell_as(user_id: str, job_id: str) -> None:
    """A job that ended away from its runner (a restart) told as he is."""
    from app.utils.user_profiles import active_user_profile_context
    if not user_id:
        return
    with active_user_profile_context({"chat_id": user_id, "permissions": "all", "relation": "user"}):
        row = get(job_id)
        if row:
            try:
                tell({**row, "user_id": user_id})
            except (PyMongoError, RuntimeError, OSError):
                logger.warning("[jobs] a job's end was not told", exc_info=True)


def sweep() -> int:
    """Every job whose runner stopped beating (its process died) ends as a restart, told.
    Every minute, `schedule_runner`; how many."""
    db = get_db()
    if db is None:
        return 0
    stale = _now() - timedelta(seconds=STALE_S)
    try:
        rows = list(db[COLLECTION].find({"status": RUNNING, "beat_at": {"$lt": stale}}).limit(100))
    except PyMongoError:
        logger.warning("[jobs] the sweep could not read", exc_info=True)
        return 0
    ended = 0
    for r in rows:
        if db[COLLECTION].update_one({"_id": r["_id"], "status": RUNNING},
                                     {"$set": {"status": FAILED, "reason": "restart",
                                               "ended_at": _now()}}).modified_count:
            ended += 1
            _tell_as(str(r.get("user_id") or ""), r["_id"])
            _on_her_face(str(r.get("user_id") or ""))
    return ended


def state_lines() -> List[str]:
    """His open jobs, read from their rows, for `context.state_block` («شو صار بالمقارنة؟»)."""
    from app.utils.time_awareness import ago_ar
    out = []
    for r in open_jobs():
        began = r.get("created_at")
        if isinstance(began, datetime) and began.tzinfo is None:
            began = began.replace(tzinfo=timezone.utc)
        ago = ago_ar(_now() - began) if isinstance(began, datetime) else ""
        out.append(f"- شغل بالخلفية «{r.get('title') or ''}» (#{r['id']}): لسا شغّال، بلّش "
                   f"{ago}، الخطوة {int(r.get('steps') or 0)}. "
                   "ما خلص لسا: ما تقولي خلص.")
    return out


def public(row: Dict[str, Any]) -> Dict[str, Any]:
    """A job as the app shows it."""
    def at(v):
        return v.isoformat() if isinstance(v, datetime) else None
    return {"id": row["id"], "title": row.get("title") or "", "status": row.get("status"),
            "steps": int(row.get("steps") or 0), "line": row.get("line") or "",
            "result": row.get("result") or "" if row.get("status") == DONE else "",
            "reason": row.get("reason"), "seen": bool(row.get("seen")),
            # Its end was told (chat, call or phone): the app fetches the conversation after it.
            "told": bool(row.get("told_at")),
            "created_at": at(row.get("created_at")), "ended_at": at(row.get("ended_at"))}
