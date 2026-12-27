"""Short-term memory: the last turns of every thread, on every channel (`sandy_stm`).

One doc per thread: ``{key: "<thread>:<user>", user_id, history: [...], updated_at}``.
Chat, the robot's voice and the in-app call all write here with ``via``, and
`recent_turns_for_user` reads a person's last turns across all of them, so a line
said aloud reaches the next chat turn.

On Mongo rather than Redis on purpose: the free Redis tier hit its monthly request
cap and memory silently froze.

A conversation is summarised once, into one ``summary`` log entry (`blocks.entries`),
in the background: when the next message comes after a pause of ``SESSION_GAP``, or
when a long one fills the thread and its older half is let go. Summarised turns are
marked ``summarized`` so no turn is summarised twice, and stay on the row (``waiting``)
until their summary is kept: one that failed, or that a restart cut, is tried again with a
later message.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.utils.thread_pool import submit_background

logger = logging.getLogger(__name__)

STM_TTL = 60 * 60 * 24 * 30  # drives the Mongo TTL index on STM docs
# Exactly what the prompt shows (context.RECENT_TURNS), so nothing older is lost unseen:
# it lives on as the thread's summary, which the prompt shows above the turns.
MAX_STM_MESSAGES = 24
# The other channels' turns the prompt shows before the thread's own, besides those.
CROSS_TURNS = 6
# A long thread drops to this many when it fills, so it is summarised in one go.
KEEP_AFTER_TRIM = 12
# A pause this long ends a conversation; the next message starts a new one.
SESSION_GAP = timedelta(minutes=30)
# Turns waiting for their summary: tried again this long after a try that never ended, this many
# times, and never more than this many turns.
SUMMARY_AGAIN = timedelta(minutes=5)
SUMMARY_TRIES = 6
MAX_WAITING = 96
_KEPT = ("role", "content", "timestamp")
# A row someone else wrote in between is read again and written again, this many times.
WRITE_TRIES = 8
_STM_COLL = "sandy_stm"
_stm_index_ready = False

_SUMMARY_PROMPT = "لخّص المحادثة التالية في جملتين أو ثلاث بالعربي. ركّز على القرارات والمعلومات المهمة فقط."


def _ensure_stm_indexes(coll) -> bool:
    """Each index on its own: one failing must not skip the rest. True when all exist.

    ``(user_id, updated_at)`` is what keeps `recent_turns_for_user` — every chat
    turn and every voice session — from scanning every conversation on the server.
    """
    jobs = (
        ("key", lambda: coll.create_index("key", unique=True, background=True)),
        ("updated_at_ttl", lambda: coll.create_index(
            "updated_at", expireAfterSeconds=STM_TTL, background=True)),
        ("user_id+updated_at", lambda: coll.create_index(
            [("user_id", 1), ("updated_at", -1)], background=True)),
    )
    ok = True
    for label, job in jobs:
        try:
            job()
        except Exception as exc:  # noqa: BLE001 — external call edge (Mongo)
            ok = False
            logger.warning("[stm] index %s failed: %s", label, exc)
    return ok


def _stm_collection():
    """The STM collection, or None before Mongo is wired. Index creation retries
    until it succeeds: a missing index breaks nothing, it only gets slower forever."""
    global _stm_index_ready
    from app.db import get_db

    mongo_db = get_db()
    if mongo_db is None:
        return None
    coll = mongo_db[_STM_COLL]
    if not _stm_index_ready:
        _stm_index_ready = _ensure_stm_indexes(coll)
    return coll


def _change(coll, key: str, change: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]) -> None:
    """The thread's row with what ``change(row)`` returns set on it (None changes nothing). Two
    writers at once (a reply, a background job's result, the call) both stay: the row is written
    only as it was read (``rev``), else read again."""
    for n in range(WRITE_TRIES):
        doc = coll.find_one({"key": key}) or {}
        new = change(doc)
        if new is None:
            return
        rev = doc.get("rev")
        try:
            done = coll.update_one({"key": key, "rev": rev}, {"$set": {**new, "rev": int(rev or 0) + 1}},
                                   upsert=not doc)
            if done.matched_count or done.upserted_id is not None:
                return
        except DuplicateKeyError:       # its first row, written by the other one
            pass
        time.sleep(0.01 * (n + 1))
    logger.warning("[stm] a row kept changing under a write, which was dropped")


def _summarizing(doc: Dict[str, Any], now: datetime) -> bool:
    at = doc.get("summarizing_at")
    if not isinstance(at, datetime):
        return False
    return now - (at if at.tzinfo else at.replace(tzinfo=timezone.utc)) < SUMMARY_AGAIN


def load(thread_id: str, user_id: str) -> List[Dict[str, Any]]:
    coll = _stm_collection()
    if coll is None:
        return []
    try:
        doc = coll.find_one({"key": f"{thread_id}:{user_id}"}, {"_id": 0, "history": 1})
        return (doc or {}).get("history", []) or []
    except Exception as exc:  # noqa: BLE001 — memory is never worth a failed reply
        logger.warning("[stm] load failed: %s", exc)
        return []


def forget(thread_id: str, user_id: str) -> None:
    """A deleted conversation's memory, gone with it: no other conversation reads it any more."""
    coll = _stm_collection()
    if coll is not None:
        coll.delete_one({"key": f"{thread_id}:{user_id}"})


def recent_turns_for_user(user_id: str, limit: int = 6, *,
                          threads_out: Optional[Dict[str, List[Dict[str, Any]]]] = None
                          ) -> List[Dict[str, Any]]:
    """This person's last turns on any channel, ordered by their own timestamps.

    ``threads_out`` is filled with ``{key: history}`` for every thread doc read, so
    the chat turn can skip reading its own thread a second time.
    """
    coll = _stm_collection()
    if coll is None or not user_id:
        return []
    try:
        docs = coll.find({"user_id": str(user_id)},
                         {"_id": 0, "key": 1, "history": 1, "updated_at": 1}
                         ).sort("updated_at", -1).limit(5)
        turns: List[Dict[str, Any]] = []
        for d in docs:
            turns.extend(d.get("history") or [])
            if threads_out is not None and d.get("key"):
                threads_out[d["key"]] = list(d.get("history") or [])
        turns.sort(key=lambda m: str(m.get("timestamp") or ""))
        return turns[-limit:]
    except Exception as exc:  # noqa: BLE001 — memory is never worth a failed reply
        logger.warning("[stm] cross-channel read failed: %s", exc)
        return []


def history(thread_id: str, user_id: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(this thread's turns, what the prompt sees): the other channels' recent
    turns go before the thread's own, without repeating a line."""
    threads: Dict[str, List[Dict[str, Any]]] = {}
    cross = recent_turns_for_user(user_id, limit=CROSS_TURNS, threads_out=threads)
    key = f"{thread_id}:{user_id}"
    own = threads[key] if key in threads else load(thread_id, user_id)
    seen = {(m.get("role"), m.get("content")) for m in own}
    extra = [m for m in cross if (m.get("role"), m.get("content")) not in seen]
    return own, extra + own


def _summarize(thread_id: str, user_id: str, messages: List[Dict[str, Any]],
               source: str) -> None:
    """The overflowing turns as one ``summary`` entry (runs on the background pool), then off
    the row. One that fails leaves them there, for a later message to try again."""
    from app.blocks import entries
    from app.brain import background
    from app.utils.user_profiles import resolve_display_name

    user_label = resolve_display_name(user_id, default="المستخدم")
    turns = "\n".join(f"{user_label if m['role'] == 'user' else 'Sandy'}: {m['content']}"
                      for m in messages if m.get("content"))
    try:
        resp = background.call("stm_summary", [{"role": "system", "content": _SUMMARY_PROMPT},
                                               {"role": "user", "content": turns}],
                               priority=background.BACKGROUND, user_id=user_id,
                               max_tokens=200)
        summary = (resp.choices[0].message.content or "").strip()
    except Exception as exc:  # noqa: BLE001 — provider boundary; the turns wait for the next try
        logger.warning("[stm] summary failed: %s", exc)
        return
    if not load(thread_id, user_id):
        return                          # the conversation was deleted while it was summed up
    if not summary or not entries.add("summary", summary, {"thread_id": str(thread_id),
                                                           "source_turns": len(messages)}, source=source):
        return
    done = {tuple(m.get(k) for k in _KEPT) for m in messages}
    coll = _stm_collection()
    if coll is not None:
        _change(coll, f"{thread_id}:{user_id}", lambda doc: {
            "waiting": [m for m in doc.get("waiting") or [] if tuple(m.get(k) for k in _KEPT) not in done],
            "summarizing_at": None, "summary_tries": 0} if doc else None)


def _ended(turns: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """The last conversation's unsummarised turns when it ended (a pause of
    ``SESSION_GAP`` before this message), else nothing. Same dicts, to be marked."""
    if not turns:
        return []
    try:
        last = datetime.fromisoformat(str(turns[-1].get("timestamp") or ""))
    except ValueError:
        return []
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if now - last < SESSION_GAP:
        return []
    return [m for m in turns if not m.get("summarized")]


def _is_line(turn: Dict[str, Any], msg_id: str, text: str) -> bool:
    """Whether memory's user turn is the app's line: by its id when both have one, else by
    its words (memory may add attachment marks after them)."""
    if msg_id and turn.get("msg_id"):
        return turn["msg_id"] == msg_id
    content = str(turn.get("content") or "")
    return bool(text) and (content == text or content.startswith(text + " "))


def rewind(thread_id: str, user_id: str, *, msg_id: str = "",
           text: str = "") -> List[Dict[str, Any]]:
    """Forget the thread's last exchange (its last user line and any reply after it),
    so the same line, or an edited one, can be answered again in its place, only when
    that line is the one the app names (`msg_id`, else its `text`): a line that was
    never answered names nothing here, and the turn before it stays. Returns what the
    forgotten reply did to the blocks (its `effects`), for the caller to take back."""
    coll = _stm_collection()
    if coll is None:
        return []
    key = f"{thread_id}:{user_id}"
    effects: List[Dict[str, Any]] = []

    def without_the_last(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        effects.clear()
        turns = list(doc.get("history") or [])
        end = len(turns)
        while end and turns[end - 1].get("role") == "assistant":
            end -= 1
        if not end or turns[end - 1].get("role") != "user" or not _is_line(turns[end - 1], msg_id, text):
            return None
        for turn in turns[end:]:
            effects.extend(turn.get("effects") or [])
        return {"history": turns[:end - 1]}
    try:
        _change(coll, key, without_the_last)
    except PyMongoError as exc:  # memory is never worth a failed reply
        logger.warning("[stm] rewind failed: %s", exc)
    return effects


def rewind_to(thread_id: str, user_id: str, *, msg_id: str, since: str, before: List[Dict[str, Any]],
              again: bool) -> Tuple[List[Dict[str, Any]], bool]:
    """Forget the app's line ``msg_id``, written at ``since``, and every turn after it. When memory
    no longer holds that line, ``before`` (the lines before it, as turns) takes the place of what
    it holds. ``again``: a summary that told of these turns is gone, so those left are summarised
    anew. Returns what the forgotten replies did to the blocks, and whether that is all of it."""
    coll = _stm_collection()
    if coll is None:
        return [], False
    effects: List[Dict[str, Any]] = []
    found: List[bool] = []

    def without_them(doc: Dict[str, Any]) -> Dict[str, Any]:
        turns = list(doc.get("history") or [])
        named = [i for i, t in enumerate(turns) if t.get("role") == "user" and t.get("msg_id") == msg_id]
        at = named[-1] if named else next(
            (i for i, t in enumerate(turns) if str(t.get("timestamp") or "") >= since), len(turns))
        found[:] = [bool(named)]
        effects[:] = [e for t in turns[at:] for e in t.get("effects") or []]
        left = turns[:at] or before
        if again:
            left = [{**t, "summarized": False} for t in left]
        waiting = [m for m in doc.get("waiting") or [] if str(m.get("timestamp") or "") < since]
        return {"history": left, "waiting": waiting, "user_id": str(user_id),
                "updated_at": datetime.now(timezone.utc)}
    try:
        _change(coll, f"{thread_id}:{user_id}", without_them)
    except PyMongoError as exc:  # memory is never worth a failed reply
        logger.warning("[stm] rewind to an older line failed: %s", exc)
    return effects, found == [True]


def cut_last(thread_id: str, user_id: str, text: str, *, msg_id: str = "") -> None:
    """The last reply, as the user saw it before stopping it (the turn was already over). With
    ``msg_id`` only the reply to that line: one that never reached memory leaves the reply
    before it whole."""
    coll = _stm_collection()
    if coll is None:
        return
    key = f"{thread_id}:{user_id}"

    def as_he_saw_it(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        turns = list(doc.get("history") or [])
        if not turns or turns[-1].get("role") != "assistant":
            return None
        line = next((t for t in reversed(turns) if t.get("role") == "user"), {})
        if msg_id and line.get("msg_id") != msg_id:
            return None
        # What stood under the whole reply went with it (`conversations_api._cut_line`).
        turns[-1] = {**{k: v for k, v in turns[-1].items() if k != "sent"}, "content": text}
        return {"history": turns}
    try:
        _change(coll, key, as_he_saw_it)
    except PyMongoError as exc:  # memory is never worth a failed reply
        logger.warning("[stm] cut failed: %s", exc)


def save(thread_id: str, user_id: str, user_msg: str, reply: str, *,
         via: str = "", source: str = "chat",
         effects: Optional[List[Dict[str, Any]]] = None, msg_id: str = "",
         sent: Optional[List[Dict[str, str]]] = None) -> None:
    """Append the turn to the thread as it is now, read again here: the turn itself may
    have changed it (a rewind takes turns out), and a copy read when the turn began would
    hand them back. Runs in the caller's tenant: the overflow summary is scoped."""
    coll = _stm_collection()
    if coll is None:
        return
    now = datetime.now(timezone.utc)
    ts = now.isoformat()
    # `via` is where it was said, so «when did I tell you that?» has an answer.
    # `msg_id` is the app's client_msg_id: a rewind takes back only the line it names.
    turn = [{"role": "user", "content": user_msg, "timestamp": ts, "via": via,
             **({"msg_id": msg_id} if msg_id else {})}]
    if reply:
        # What the reply did to the blocks, so a regenerate or an edit can take it back.
        turn.append({"role": "assistant", "content": reply, "timestamp": ts, "via": via,
                     **({"effects": effects} if effects else {}),
                     # What reached him with it beside its words (`said_with.sent_with`).
                     **({"sent": sent} if sent else {})})
    batch: List[Dict[str, Any]] = []

    def with_the_turn(doc: Dict[str, Any]) -> Dict[str, Any]:
        batch.clear()
        turns = list(doc.get("history") or [])
        leaving = _ended(turns, now)
        turns += turn
        if len(turns) > MAX_STM_MESSAGES:
            dropped, turns = turns[:-KEEP_AFTER_TRIM], turns[-KEEP_AFTER_TRIM:]
            leaving += [m for m in dropped if not m.get("summarized") and m not in leaving]
        for m in leaving:
            m["summarized"] = True
        new = {"history": turns, "updated_at": now, "user_id": str(user_id)}
        waiting, tries = list(doc.get("waiting") or []), int(doc.get("summary_tries") or 0)
        if waiting and tries >= SUMMARY_TRIES and not _summarizing(doc, now):
            waiting, tries = [], 0          # what no try could summarise holds back what follows no more
        waiting = [*waiting, *({k: m.get(k) for k in _KEPT} for m in leaving)][-MAX_WAITING:]
        if waiting and not _summarizing(doc, now):
            batch.extend(waiting)
            new.update(summarizing_at=now, summary_tries=tries + 1)
        return {**new, "waiting": waiting}
    try:
        _change(coll, f"{thread_id}:{user_id}", with_the_turn)
        if batch:
            submit_background(_summarize, thread_id, user_id, batch, source, _label="stm_summarize")
    except Exception as exc:  # noqa: BLE001 — memory is never worth a failed reply
        logger.warning("[stm] save failed: %s", exc)
    if (user_msg or "").strip():
        # He said something: her idle face's boredom counts from now (`features/idle_life`).
        from app.features import idle_life
        idle_life.heard(str(user_id))
