"""Chat conversations: many per user, each with a title and messages, plus the turn ledger.

Collection `conversations`: {_id, user_id, title, created_at, updated_at, messages:[{role,text,ts}]}
(a fill's progress line also has `progress`, its job id: `say_in`, `drop_progress`)

  GET/POST /api/conversations · GET/PATCH/DELETE /api/conversations/<cid>
  POST /api/conversations/<cid>/messages · GET /api/conversations/search?q=
  POST /api/conversations/<cid>/rewind {keep_user}: drop the last reply (and, unless
       keep_user, the line it answered) here and in Sandy's memory of the thread, and take
       back what that reply did to the blocks, so the app can regenerate a reply or resend
       an edited last message in its place.
       Refused (409 `turn_running`) while a turn of the same user is still running, for
       two minutes at most.
  POST /api/conversations/<cid>/stop {partial, client_msg_id}: the reply was stopped.

The app may pick a new chat's id itself; the first write creates it
(`ensure_conversation`), and an id belonging to another user is refused.
`agent_turns` makes chat sends idempotent per `client_msg_id` within the user and the
conversation (claim_turn / finish_turn): «أعد المحاولة» after a reply lost on the way gets
the stored reply, and the turn's tools never run twice.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional, Tuple

from flask import jsonify, request
from pymongo.errors import DocumentTooLarge, DuplicateKeyError, OperationFailure, PyMongoError

from app.api.auth_handlers import require_auth
from app.utils.tenant_db import ScopedCollection, scoped
from app.utils.user_profiles import active_user_profile_context
from app.utils.text_query import contains
from app.brain import lang, parts

logger = logging.getLogger(__name__)


# Keeps a thread's single document far from Mongo's 16 MB cap.
_MAX_MESSAGE_CHARS = 20_000

_MAX_SEARCH_RESULTS = 50
# How long after a turn was kept a line with no id may still be the app's copy of it.
_SAME_TURN_S = 30
# The history list's rows at a time.
_PAGE = 200
# Search runs as the user types: the query is cut, and the search by meaning (one
# embedding call each) is skipped past this many a minute; the text match still answers.
MAX_SEARCH_QUERY = 200
SEARCH_EMBEDS_PER_MIN = 20


# Client-chosen ids: nothing that could smuggle an operator or a path.
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# Processed ids are remembered for _TURN_TTL_S (a day: the app's «أعد المحاولة» can come
# long after the reply was lost); a "processing" turn older than _TURN_STALE_S is presumed
# abandoned and may be claimed again.
_TURNS = "agent_turns"
_TURN_TTL_S = 86400
_TURN_STALE_S = 180
# A running turn holds a rewind back at most this long, so one that hung never locks it.
_REWIND_WAIT_S = 120
# A turn whose reply is out and whose writes are not ("saving") holds his next message this
# long at most; its writes take well under a second. One older than _SAVING_STALE_S is a worker
# that died while saving, and holds nothing.
_SAVING_WAIT_S = 5.0
_SAVING_STALE_S = 30
_SAVING_POLL_S = 0.05

_turn_index_lock = threading.Lock()
# id(db) -> db; holding the handle stops its id being recycled (tests build many).
_turn_index_ready: dict = {}


def valid_client_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_ID_RE.match(value))


def _scoped_for(mongo_db, uid: str, name: str) -> Optional[ScopedCollection]:
    """scoped() for the route's caller; bump=False (threads and turns feed no cached persona)."""
    with active_user_profile_context({"chat_id": uid}):
        return scoped(mongo_db, name, bump=False)


def _conversations(mongo_db, uid: str) -> Optional[ScopedCollection]:
    return _scoped_for(mongo_db, uid, "conversations")


def ensure_conversation(mongo_db, uid: str, cid: str) -> bool:
    """True if `cid` is (or has just become) one of `uid`'s conversations; False if malformed or another user's."""
    if mongo_db is None or not uid or not valid_client_id(cid):
        return False
    coll = _conversations(mongo_db, uid)
    if coll is None:
        return False
    if coll.find_one({"_id": cid}, {"_id": 1}) is not None:
        return True
    now = _now()
    try:
        coll.insert_one({
            "_id": cid,
            "title": "",
            "title_generated": False,
            "created_at": now,
            "updated_at": now,
            "messages": [],
        })
        return True
    except DuplicateKeyError:
        # A concurrent create of our own, or someone else's id.
        return coll.find_one({"_id": cid}, {"_id": 1}) is not None


def live_of(value: Any) -> Optional[dict]:
    """A message's fill to watch, as it is kept: ``{job}`` with a well-formed id, else None."""
    job = value.get("job") if isinstance(value, dict) else None
    return {"job": job} if valid_client_id(job) else None


# A reply names at most this many pages, each title cut to this many characters.
_BOARDS_MAX = 5
_BOARD_TITLE_CHARS = 80


def boards_of(value: Any) -> list:
    """A message's pages to open, as they are kept: ``[{id, title}]`` with well-formed ids, at
    most `_BOARDS_MAX`, each once; anything else is dropped. Opening one still goes through the
    pages' own routes, so an id that is not his opens nothing."""
    out: list = []
    for page in value if isinstance(value, list) else []:
        bid = page.get("id") if isinstance(page, dict) else None
        if valid_client_id(bid) and all(b["id"] != bid for b in out):
            title = page.get("title")
            out.append({"id": bid, "title": title[:_BOARD_TITLE_CHARS] if isinstance(title, str) else ""})
    return out[:_BOARDS_MAX]


def say_in(mongo_db, uid: str, cid: str, text: str, live: Optional[dict] = None,
           role: str = "sandy", progress: str = "", reply_parts: Optional[list] = None) -> bool:
    """A message of Sandy's in one of his conversations, said on her own (a fill that went on in
    the background tells what came of it where he asked for it, ``live`` the fill he can watch
    from it), or his own answer given from the hub (``role`` user); False when it cannot be.
    With ``progress`` (a fill's id) it is that fill's one progress line, rewritten in place each
    time, until `drop_progress` takes it out. ``reply_parts`` (a background job's comparison and
    links) are kept with it as a reply's are, through `parts.clean` and never a button."""
    if not text or role not in ("user", "sandy") or not ensure_conversation(mongo_db, uid, cid):
        return False
    coll = _conversations(mongo_db, uid)
    message = {"role": role, "text": text[:_MAX_MESSAGE_CHARS], "ts": _now()}
    if live_of(live):
        message["live"] = live_of(live)
    if progress:
        message["progress"] = progress
    kept_parts = [p for p in parts.clean(reply_parts) if p["type"] != "action"]
    if role == "sandy" and kept_parts:
        message["parts"] = kept_parts
    try:
        # On 12 Dec 2026 every progress line was a new bubble, and a long fill filled his chat
        # with «لسا بعبّي». The line it wrote before is rewritten instead.
        if progress and coll.update_one({"_id": cid, "messages.progress": progress},
                                        {"$set": {"messages.$.text": message["text"]}}).matched_count:
            return True
        coll.update_one({"_id": cid}, {"$push": {"messages": message},
                                       "$set": {"updated_at": _now()}})
        return True
    except PyMongoError:
        logger.warning("[conversations] a message of Sandy's was not kept", exc_info=True)
        return False


def drop_progress(mongo_db, uid: str, cid: str, progress: str) -> None:
    """A fill's progress line taken out of his conversation, once what came of it is told."""
    if mongo_db is None or not uid or not progress or not valid_client_id(cid):
        return
    coll = _conversations(mongo_db, uid)
    if coll is None:
        return
    try:
        coll.update_one({"_id": cid}, {"$pull": {"messages": {"progress": progress}}})
    except PyMongoError:
        logger.warning("[conversations] a fill's progress line was not taken out", exc_info=True)


def _turns(mongo_db, uid: str) -> ScopedCollection:
    key = id(mongo_db)
    if _turn_index_ready.get(key) is not mongo_db:
        with _turn_index_lock:
            if _turn_index_ready.get(key) is not mongo_db:
                # Indexes on the raw handle (tenant_db's rule).
                raw = mongo_db[_TURNS]
                try:
                    raw.create_index([("user_id", 1), ("client_msg_id", 1)],
                                     unique=True, name="user_client_msg_unique")
                    _ensure_turn_ttl(mongo_db, raw)
                    _turn_index_ready[key] = mongo_db
                except Exception:  # noqa: BLE001 — retried on the next call
                    logger.warning("[turns] index creation failed", exc_info=True)
    return _scoped_for(mongo_db, uid, _TURNS)


def _age_s(ts) -> float:
    if not isinstance(ts, datetime):
        return 0.0
    if ts.tzinfo is None:  # Mongo hands datetimes back naive (UTC)
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds()


def _ensure_turn_ttl(mongo_db, raw) -> None:
    """The ledger's TTL index at _TURN_TTL_S; one made before with another expiry is changed
    in place (a second index on the same key with other options is refused)."""
    try:
        raw.create_index("created_at", expireAfterSeconds=_TURN_TTL_S, name="created_at_ttl")
    except OperationFailure as e:
        if e.code not in (85, 86):  # IndexOptionsConflict, IndexKeySpecsConflict
            raise
        mongo_db.command("collMod", _TURNS, index={"name": "created_at_ttl",
                                                    "expireAfterSeconds": _TURN_TTL_S})


def _turn_key(cmid: str, cid: str) -> Optional[str]:
    """The ledger's key: the send's id within its conversation, so the same id in another
    conversation is its own turn. None when either id is malformed."""
    if not valid_client_id(cmid) or (cid and not valid_client_id(cid)):
        return None
    return f"{cid}.{cmid}" if cid else cmid


def claim_turn(mongo_db, uid: str, cmid: str, cid: str = "") -> Tuple[str, Optional[dict]]:
    """Claim the turn for (uid, conversation, client_msg_id).

    ("new", None): run it and call finish_turn · ("done", result): already answered ·
    ("processing", None): running elsewhere. A failed or stale turn is re-claimed by
    compare-and-set on `attempt`. No db/user/valid key → no ledger.
    """
    key = _turn_key(cmid, cid)
    if mongo_db is None or not uid or key is None:
        return "new", None
    cmid = key
    coll = _turns(mongo_db, uid)
    now = datetime.now(timezone.utc)
    try:
        coll.insert_one({"client_msg_id": cmid, "status": "processing",
                         "attempt": 1, "created_at": now})
        return "new", None
    except DuplicateKeyError:
        pass
    d = coll.find_one({"client_msg_id": cmid})
    if d is None:  # expired between insert and read
        try:
            coll.insert_one({"client_msg_id": cmid, "status": "processing",
                             "attempt": 1, "created_at": now})
            return "new", None
        except DuplicateKeyError:
            return "processing", None
    status = d.get("status")
    if status == "done":
        return "done", dict(d.get("result") or {})
    if status == "error" or (status in ("processing", "saving")
                             and _age_s(d.get("claimed_at") or d.get("created_at")) > _TURN_STALE_S):
        attempt = int(d.get("attempt") or 1)
        won = coll.find_one_and_update(
            {"client_msg_id": cmid, "attempt": attempt},
            {"$set": {"status": "processing", "attempt": attempt + 1, "claimed_at": now}},
        )
        return ("new", None) if won is not None else ("processing", None)
    return "processing", None


def turn_status(mongo_db, uid: str, cmid: str, cid: str = "") -> Tuple[str, Optional[dict]]:
    """("done", result) / ("processing"|"error"|"missing", None)."""
    key = _turn_key(cmid, cid)
    if mongo_db is None or not uid or key is None:
        return "missing", None
    d = _turns(mongo_db, uid).find_one({"client_msg_id": key})
    if d is None:
        return "missing", None
    status = d.get("status") or "processing"
    return status, (dict(d.get("result") or {}) if status == "done" else None)


def turn_running(mongo_db, uid: str) -> bool:
    """Whether a turn of this user was claimed in the last `_REWIND_WAIT_S` and is not over:
    a stopped turn keeps running to its next step and saves last, so a rewind now would
    take back the turn before it."""
    if mongo_db is None or not uid:
        return False
    return any(_age_s(d.get("claimed_at") or d.get("created_at")) < _REWIND_WAIT_S
               for d in _turns(mongo_db, uid).find({"status": {"$in": ["processing", "saving"]}}).limit(20))


def saving_turn(mongo_db, uid: str, cmid: str, cid: str = "") -> bool:
    """Mark a claimed turn as answered but still writing what the next turn reads (its memory,
    its held question, what it told him), so the reply can go out first and his next message
    waits for those writes (`wait_for_saves`). False when it could not be marked: the caller
    writes before it answers, as before."""
    key = _turn_key(cmid, cid)
    if mongo_db is None or not uid or key is None:
        return False
    try:
        marked = _turns(mongo_db, uid).update_one(
            {"client_msg_id": key, "status": "processing"},
            {"$set": {"status": "saving", "saving_at": datetime.now(timezone.utc)}})
    except PyMongoError:
        logger.warning("[turns] could not mark a turn as saving", exc_info=True)
        return False
    return marked.modified_count == 1


def wait_for_saves(mongo_db, uid: str, budget_s: float = _SAVING_WAIT_S) -> bool:
    """Hold a new turn of this user while one answered before it is still writing (`saving_turn`),
    so it reads a saved memory and held question. Any conversation of his: another's recent turns
    are in the prompt too. True when nothing was left saving, False when the budget ran out (the
    turn goes on, as it did before the reply went out first)."""
    if mongo_db is None or not uid:
        return True
    deadline = time.monotonic() + budget_s
    while True:
        try:
            rows = list(_turns(mongo_db, uid).find({"status": "saving"}, {"saving_at": 1}).limit(20))
        except PyMongoError:
            logger.warning("[turns] could not read the turns still saving", exc_info=True)
            return True
        if not any(_age_s(d.get("saving_at")) < _SAVING_STALE_S for d in rows):
            return True
        if time.monotonic() >= deadline:
            logger.warning("[turns] a turn of %s was still saving after %.1fs", uid, budget_s)
            return False
        time.sleep(_SAVING_POLL_S)


def finish_turn(mongo_db, uid: str, cmid: str, result: Optional[dict] = None,
                error: bool = False, cid: str = "") -> None:
    """Record how a claimed turn ended (best-effort)."""
    key = _turn_key(cmid, cid)
    if mongo_db is None or not uid or key is None:
        return
    coll = _turns(mongo_db, uid)
    fields = {"status": "error"} if error else {"status": "done", "result": result or {}}
    # The result holds an image only as an attachment reference, so it is always small.
    try:
        coll.update_one({"client_msg_id": key}, {"$set": fields})
    except Exception:  # noqa: BLE001
        logger.warning("[turns] finish failed", exc_info=True)


def release_turn(mongo_db, uid: str, cmid: str, cid: str = "") -> None:
    """Forget a claim that never ran (e.g. refused by the quota)."""
    key = _turn_key(cmid, cid)
    if mongo_db is None or not uid or key is None:
        return
    try:
        _turns(mongo_db, uid).delete_one({"client_msg_id": key, "status": "processing"})
    except Exception:  # noqa: BLE001
        logger.warning("[turns] release failed", exc_info=True)


def _attachment_refs(value: Any) -> list:
    """A message's attachments as the history keeps them: [{id, kind, name}], at most four,
    only well-formed ids (the bytes stay in sandy_attachments, read by their owner only)."""
    refs = []
    for a in value if isinstance(value, list) else []:
        if not isinstance(a, dict) or not valid_client_id(a.get("id")):
            continue
        refs.append({"id": a["id"], "kind": "image" if a.get("kind") == "image" else "file",
                     "name": str(a.get("name") or "")[:120]})
    return refs[:4]


def _uid(claims) -> str:
    """Caller's user id, or '' (every query then fails closed)."""
    return str(claims.get("user_id") or "")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# How far back a rewind looks for the line it is about: background work may have written after it.
_REWIND_LINES = 10

# A title he gives a conversation is kept to this many characters.
_TITLE_MAX = 200


def _since(ts: Any) -> float:
    """Seconds since a line's `ts`; endless when it cannot be read."""
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(ts))).total_seconds()
    except (ValueError, TypeError):
        return float("inf")


def _title_from(text: str) -> str:
    """Fallback title from the first user message, until the LLM title lands."""
    t = " ".join((text or "").split())
    return t[:40] if t else lang.say("new_chat")


# What of the first exchange the title model reads: the topic is in the opening words.
_TITLE_INPUT_CHARS = 500


def _generate_title(coll, cid: str, uid: str, user_msg: str, reply: str) -> None:
    """Small LLM title from the first exchange; runs in the background."""
    from app.brain import background

    try:
        resp = background.call("title", [
            {"role": "system", "content": (
                "اكتب عنوانًا قصيرًا جدًا (كلمتين لأربع كلمات) يلخّص موضوع المحادثة. "
                "بنفس لغة المستخدم، بدون علامات اقتباس وبدون نقطة في الآخر."
            )},
            {"role": "user", "content": f"المستخدم: {user_msg[:_TITLE_INPUT_CHARS]}\n"
                                        f"ساندي: {reply[:_TITLE_INPUT_CHARS]}"},
        ], priority=background.BACKGROUND, user_id=uid, max_tokens=20)
        title = (resp.choices[0].message.content or "").strip().strip('"').strip("«»").strip()
        if title:
            coll.update_one({"_id": cid, "user_id": uid},
                            {"$set": {"title": title[:60], "title_generated": True}})
    except Exception:  # noqa: BLE001 — العنوان تحسين، فشله يترك عنوان أول رسالة
        logger.debug("[conversations] title generation failed", exc_info=True)


def _generate_title_async(coll, cid: str, uid: str, user_msg: str, reply: str) -> None:
    from app.utils.thread_pool import submit_background

    submit_background(_generate_title, coll, cid, uid, user_msg, reply,
                      _label="conversation-title")


def _semantic_hits(uid: str, query: str, limit: int = 30):
    """[(conversation_id, summary)] from the caller's own conversation summaries, by meaning.

    Any failure yields [] (text search still answers).
    """
    from app.brain.context import similar_entries

    try:
        with active_user_profile_context({"chat_id": uid}):
            rows = similar_entries(query, k=limit, kind="summary")
    except Exception:  # noqa: BLE001 — text search is the floor
        logger.warning("[conversations] summary search failed", exc_info=True)
        return []
    return [(str((r.get("data") or {}).get("thread_id") or ""), r.get("text", "")) for r in rows]


def keep_line(mongo_db, uid: str, cid: str, role: str, text: str, *, cmid: str = "",
              files: Optional[list] = None, live: Any = None, boards: Any = None,
              reply_parts: Any = None) -> bool:
    """A line of a turn kept in its conversation, once: the server writes both lines of a turn
    as it ends (a reply the app never got is there too) and the app sends the same ones. A user
    line is known by its message's id, her reply by the id of the message it answers
    (``reply_to``), which an older app does not send: the line it follows names it then. False
    when the conversation is not his. PyMongoError passes through."""
    if not ensure_conversation(mongo_db, uid, cid):
        return False
    coll = _conversations(mongo_db, uid)
    d = coll.find_one({"_id": cid}, {"title": 1, "title_generated": 1, "messages": {"$slice": -2}}) or {}
    *before, last = d.get("messages") or [{}]
    text = text[:_MAX_MESSAGE_CHARS]        # every message is pushed onto one document (16 MB cap)
    cmid = cmid if valid_client_id(cmid) else ""
    if role == "user" and not cmid and before and last.get("role") == "sandy":
        # An older app's own copy of the turn the server has just kept whole.
        said = before[-1]
        if (said.get("role"), said.get("text")) == ("user", text) and said.get("client_msg_id") \
                and said["client_msg_id"] == last.get("reply_to") and _since(last.get("ts")) < _SAME_TURN_S:
            return True
    message = {"role": role, "text": text, "ts": _now()}
    if files:
        message["attachments"] = files
    named = "client_msg_id"
    if role == "sandy":
        named = "reply_to"
        if last.get("role") == "sandy" and last.get("reply_to") and last.get("text") == text:
            return True
        cmid = cmid or (str(last.get("client_msg_id") or "") if last.get("role") == "user" else "")
        # The fill her reply named and the pages it made, for «خليني أشوف» and «افتح الصفحة»
        # when the chat is opened again.
        if live_of(live):
            message["live"] = live_of(live)
        if boards_of(boards):
            message["boards"] = boards_of(boards)
        # Its notes, charts and links. Never its buttons: a «yes» or an undo from days ago must
        # not come back.
        kept_parts = [p for p in parts.clean(reply_parts) if p["type"] != "action"]
        if kept_parts:
            message["parts"] = kept_parts
    where = {"_id": cid}
    if cmid:
        # In one step with the write: the app's and the server's may land together.
        message[named] = cmid
        where[f"messages.{named}"] = {"$ne": cmid}
    fields = {"updated_at": _now()}
    # First user message is the fallback title.
    if role == "user" and not (d.get("title") or "").strip():
        fields["title"] = _title_from(text)
    if not coll.update_one(where, {"$push": {"messages": message}, "$set": fields}).matched_count:
        return True

    # First Sandy reply: generate a smart title from the first exchange, once. The
    # claim is atomic and kept on failure, so a model that is down is not asked again
    # with every reply (the first message stays the title).
    if role == "sandy" and not d.get("title_generated") and coll.update_one(
            {"_id": cid, "title_requested": {"$ne": True}},
            {"$set": {"title_requested": True}}).modified_count:
        _generate_title_async(coll, cid, uid, last.get("text", "") if last.get("role") == "user" else "",
                              text)
    return True


# Mongo's codes for an update that would take a document past its 16 MB.
_TOO_LARGE = (10334, 17419, 17420)


def _is_full(exc: PyMongoError) -> bool:
    return isinstance(exc, DocumentTooLarge) or (
        isinstance(exc, OperationFailure) and exc.code in _TOO_LARGE)


def is_full(mongo_db, uid: str, cid: str) -> bool:
    """Whether what is said in this conversation is no longer kept in it."""
    coll = _conversations(mongo_db, uid) if cid and mongo_db is not None else None
    try:
        return coll is not None and coll.find_one({"_id": cid, "full": True}, {"_id": 1}) is not None
    except PyMongoError:   # a sentence about the chat never costs him the answer
        logger.warning("[conversations] whether %s is full was not read", cid, exc_info=True)
        return False


def mark_full(mongo_db, uid: str, cid: str) -> None:
    """The conversation's document is at its end: nothing more is kept in it. Its turns say so
    (`is_full`) and he opens a new chat; what is in it stays."""
    try:
        _conversations(mongo_db, uid).update_one({"_id": cid}, {"$set": {"full": True}})
    except PyMongoError:
        logger.warning("[conversations] %s is full and could not be marked", cid, exc_info=True)


def keep_turn(mongo_db, uid: str, cid: str, cmid: str, said: str, said_files: list,
              result: dict, shown: Optional[str]) -> None:
    """A turn's two lines in its conversation, as it ends: what he said (unless it is there: the
    app's, or a line answered again) and her reply, or what was ``shown`` of one he stopped."""
    if mongo_db is None or not uid or not cid or not valid_client_id(cmid):
        return
    try:
        coll = _conversations(mongo_db, uid)
        d = coll.find_one({"_id": cid}, {"messages": {"$slice": -1}}) or {}
        last = (d.get("messages") or [{}])[-1]
        if (last.get("role"), last.get("text")) == ("user", said[:_MAX_MESSAGE_CHARS]):
            named = last.get("client_msg_id")
            if named and named != cmid:
                # Answered again: memory has that turn under the new id, for a rewind of the line.
                coll.update_one({"_id": cid, "messages.client_msg_id": named},
                                {"$set": {"messages.$.answered_as": cmid}})
        elif said or said_files:
            keep_line(mongo_db, uid, cid, "user", said, cmid=cmid, files=_attachment_refs(said_files))
        if shown is not None:
            if shown.strip():
                keep_line(mongo_db, uid, cid, "sandy", shown.strip(), cmid=cmid)
            return
        made = [{**result["image"], "kind": "image"}] if result.get("image") else []
        made += [{**f, "kind": "file"} for f in result.get("files") or []]
        text = str(result.get("reply") or "").strip()
        if text or made:
            keep_line(mongo_db, uid, cid, "sandy", text, cmid=cmid, files=_attachment_refs(made),
                      live=result.get("live"), boards=result.get("boards"), reply_parts=result.get("parts"))
    except PyMongoError as exc:
        logger.warning("[conversations] a turn's lines were not kept", exc_info=True)
        if _is_full(exc):
            mark_full(mongo_db, uid, cid)


def _cut_line(mongo_db, uid: str, cid: str, cmid: str, partial: str) -> None:
    """A reply stopped after its turn had ended and kept it whole: only what was shown stays."""
    coll = _conversations(mongo_db, uid)
    if coll is None or not valid_client_id(cmid):
        return
    if partial.strip():
        coll.update_one({"_id": cid, "messages.reply_to": cmid},
                        {"$set": {"messages.$.text": partial.strip()},
                         "$unset": {f"messages.$.{k}": "" for k in ("attachments", "live", "boards", "parts")}})
    else:
        coll.update_one({"_id": cid}, {"$pull": {"messages": {"reply_to": cmid}}})


def register_conversations_api(app, mongo_db=None):
    def _coll():
        return None if mongo_db is None else mongo_db["conversations"]

    @app.route("/api/conversations", methods=["GET"])
    @require_auth
    def list_conversations(claims):
        """The newest `_PAGE` first; `before` (a row's `updated_at`) gives the ones from there back,
        that moment's own included, since two rows may share it."""
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"items": []}), 200
        items = []
        query: dict = {"user_id": uid}
        before = str(request.args.get("before") or "")[:40]
        if before:
            query["updated_at"] = {"$lte": before}
        for d in coll.find(
            query,
            {"title": 1, "created_at": 1, "updated_at": 1},
        ).sort([("updated_at", -1), ("_id", 1)]).limit(_PAGE):
            items.append({
                "id": str(d["_id"]),
                "title": d.get("title", "") or lang.say("chat_untitled"),
                "created_at": d.get("created_at", ""),
                "updated_at": d.get("updated_at", ""),
            })
        return jsonify({"items": items}), 200

    @app.route("/api/conversations/<cid>", methods=["GET"])
    @require_auth
    def get_conversation(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "not_found"}), 404
        d = coll.find_one({"_id": cid, "user_id": uid})
        if not d:
            return jsonify({"error": "not_found"}), 404
        return jsonify({
            "id": str(d["_id"]),
            "title": d.get("title", ""),
            "created_at": d.get("created_at", ""),
            "updated_at": d.get("updated_at", ""),
            "messages": d.get("messages", []),
        }), 200

    @app.route("/api/conversations/<cid>", methods=["PATCH"])
    @require_auth
    def rename_conversation(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "no_user"}), 403
        body = request.get_json(silent=True) or {}
        title = str(body.get("title") or "").strip()[:_TITLE_MAX]
        coll.update_one({"_id": cid, "user_id": uid},
                        {"$set": {"title": title, "updated_at": _now()}})
        return jsonify({"ok": True}), 200

    @app.route("/api/conversations/<cid>", methods=["DELETE"])
    @require_auth
    def delete_conversation(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "no_user"}), 403
        coll.delete_one({"_id": cid, "user_id": uid})
        return jsonify({"ok": True}), 200

    @app.route("/api/conversations/<cid>/messages", methods=["POST"])
    @require_auth
    def append_message(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "no_user"}), 403
        body = request.get_json(silent=True) or {}
        role = str(body.get("role") or "").strip()
        text = str(body.get("text") or "").strip()
        files = _attachment_refs(body.get("attachments"))
        if role not in ("user", "sandy") or not (text or files):
            return jsonify({"error": "bad_message"}), 400
        cmid = str(body.get("client_msg_id") or "")
        if not cmid:
            # An older app names no message, so only the order tells its line from the server's
            # own: the turn that just answered finishes writing first.
            wait_for_saves(mongo_db, uid)
        try:
            kept = keep_line(mongo_db, uid, cid, role, text, cmid=cmid,
                             files=files, live=body.get("live"), boards=body.get("boards"),
                             reply_parts=body.get("parts"))
        except PyMongoError as exc:
            if not _is_full(exc):
                raise
            mark_full(mongo_db, uid, cid)
            return jsonify({"error": "chat_full", "message": lang.say("chat_full")}), 409
        if not kept:
            # Its id is new and the app's, or it is someone else's.
            return jsonify({"error": "not_found"}), 404
        return jsonify({"ok": True}), 200

    @app.route("/api/conversations/<cid>/rewind", methods=["POST"])
    @require_auth
    def rewind_conversation(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "no_user"}), 403
        body = request.get_json(silent=True) or {}
        keep_user = bool(body.get("keep_user"))
        # The line he edits or has answered again. An older app does not name it.
        about = str(body.get("client_msg_id") or "")
        if turn_running(mongo_db, uid):
            return jsonify({"error": "turn_running",
                            "message": lang.say("still_stopping")}), 409
        d = coll.find_one({"_id": cid, "user_id": uid}, {"messages": {"$slice": -_REWIND_LINES if about else -2}})
        if not d:
            return jsonify({"error": "not_found"}), 404
        msgs = d.get("messages") or []
        tail = [m.get("role") for m in msgs]
        drop = 0
        if tail and tail[-1] == "sandy":
            drop += 1
        if not keep_user and len(tail) > drop and tail[-1 - drop] == "user":
            drop += 1
        # The user line whose turn goes: the one before the reply, or the last one.
        line = next((m for m in reversed(msgs) if m.get("role") == "user"), None)
        if about:
            if (line or {}).get("client_msg_id") != about:
                # It never got here, or this very rewind did already: another line's turn stays.
                return jsonify({"ok": True, "dropped": 0, "undone": 0}), 200
            after = len(msgs) - 1 - max(i for i, role in enumerate(tail) if role == "user")
            drop = after + (0 if keep_user else 1)
        for _ in range(drop):
            coll.update_one({"_id": cid, "user_id": uid}, {"$pop": {"messages": 1}})
        undone, kept = 0, ""
        if drop and line is not None:
            from app.blocks import _base as blocks_base
            from app.brain import stm
            # What the dropped reply did (added, changed, deleted) goes back; devices stay
            # as they are. Memory forgets the turn only when it is this line's.
            effects = stm.rewind(cid, uid, msg_id=str(line.get("answered_as") or line.get("client_msg_id") or ""),
                                 text=str(line.get("text") or ""))
            from app.blocks.tables import TableError
            with active_user_profile_context({"chat_id": uid}):
                try:
                    undone = blocks_base.undo(effects, mongo_db)
                except TableError as exc:  # it would pass his tables' limits: it all stays
                    logger.warning("[conversations] the dropped reply's writes stay: %s", exc.code)
                    kept = lang.say("rewind_kept")
        body = {"ok": True, "dropped": drop, "undone": undone}
        if kept:  # never silent: what the old reply wrote stays, and he is told so
            body["kept"] = kept
        return jsonify(body), 200

    @app.route("/api/conversations/<cid>/stop", methods=["POST"])
    @require_auth
    def stop_reply(claims, cid):
        """{partial, client_msg_id}: the reply was stopped after `partial`. A turn still
        running stops before its next tool; either way memory keeps only `partial`, cut."""
        uid = _uid(claims)
        if not uid:
            return jsonify({"error": "no_user"}), 403
        body = request.get_json(silent=True) or {}
        partial = str(body.get("partial") or "")[:_MAX_MESSAGE_CHARS]
        from app.brain import stm, stops
        cmid = str(body.get("client_msg_id") or "")
        status, _ = turn_status(mongo_db, uid, cmid, cid)
        if status == "processing":
            stops.request(uid, cid, partial)
        else:
            stm.cut_last(cid, uid, stops.cut(partial))
            _cut_line(mongo_db, uid, cid, cmid, partial)
        return jsonify({"ok": True}), 200

    @app.route("/api/conversations/search", methods=["GET"])
    @require_auth
    def search_conversations(claims):
        uid = _uid(claims)
        coll = _coll()
        q = (request.args.get("q") or "").strip()[:MAX_SEARCH_QUERY]
        if not uid or coll is None or not q:
            return jsonify({"items": []}), 200
        items = []
        seen = set()
        # 1) Text match over titles + messages, in the database.
        in_title = contains("title", q)
        in_message = contains("text", q)
        title_hit = re.compile(in_title["title"]["$regex"], re.IGNORECASE)
        for d in coll.find(
            {"user_id": uid, "$or": [in_title, {"messages": {"$elemMatch": in_message}}]},
            {"title": 1, "updated_at": 1, "messages": {"$elemMatch": in_message}},
        ).sort("updated_at", -1).limit(_MAX_SEARCH_RESULTS):
            title = d.get("title", "") or ""
            matched = d.get("messages") or []
            if title_hit.search(title) or not matched:
                snippet = title
            else:
                snippet = matched[0].get("text", "") or ""
            items.append({
                "id": str(d["_id"]),
                "title": title or lang.say("chat_untitled"),
                "snippet": snippet[:120],
                "updated_at": d.get("updated_at", ""),
            })
            seen.add(str(d["_id"]))

        # 2) Match over the caller's conversation summaries, limited to their own threads.
        if len(items) >= _MAX_SEARCH_RESULTS:
            return jsonify({"items": items}), 200
        from app.features.usage_store import within_minute_limit
        if not within_minute_limit(uid, "search", SEARCH_EMBEDS_PER_MIN):
            return jsonify({"items": items}), 200
        hits = [(cid, s) for cid, s in _semantic_hits(uid, q) if cid and cid not in seen]
        owned = {
            str(c["_id"]): c
            for c in coll.find(
                {"_id": {"$in": [cid for cid, _ in hits]}, "user_id": uid},
                {"title": 1, "updated_at": 1},
            ).limit(len(hits))
        } if hits else {}
        for cid, summary in hits:
            c = owned.get(cid)
            if c is None or cid in seen or len(items) >= _MAX_SEARCH_RESULTS:
                continue
            items.append({
                "id": cid,
                "title": c.get("title", "") or lang.say("chat_untitled"),
                "snippet": (summary or "")[:120],
                "updated_at": c.get("updated_at", ""),
            })
            seen.add(cid)
        return jsonify({"items": items}), 200
