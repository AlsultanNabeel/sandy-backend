"""Chat conversations: many per user, each with a title and messages, plus the turn ledger.

Collection `conversations`: {_id, user_id, title, created_at, updated_at, msg_seq}
Collection `conversation_messages`: one document per line, {user_id, conversation_id, seq,
role, text, ts}, `seq` from the conversation's `msg_seq`, so a thread's lines keep the order
they were written in (a fill's progress line also has `progress`, its job id: `say_in`,
`drop_progress`). Until 21 Dec 2026 the lines were an array in the conversation's own
document: a long thread reached Mongo's 16 MB cap and every line after it failed to save.

  GET/POST /api/conversations · PATCH/DELETE /api/conversations/<cid>
  GET /api/conversations/<cid>?before=&limit=: the newest `PAGE` lines (at most `MAX_PAGE`),
       oldest first, and `next`, the `seq` to pass back as `before` for the page older than
       it, while there is one.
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
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError

from app.api.auth_handlers import require_auth
from app.utils.tenant_db import ScopedCollection, scoped
from app.utils.user_profiles import active_user_profile_context
from app.utils.text_query import contains
from app.brain import lang, parts

logger = logging.getLogger(__name__)


# Keeps one line, and a page of them, light.
_MAX_MESSAGE_CHARS = 20_000

LINES = "conversation_messages"
PAGE = 100
MAX_PAGE = 200

_MAX_SEARCH_RESULTS = 50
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

_index_lock = threading.Lock()
# (id(db), collection) -> db; holding the handle stops its id being recycled (tests build many).
_indexes_ready: dict = {}


def valid_client_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_ID_RE.match(value))


def _scoped_for(mongo_db, uid: str, name: str) -> Optional[ScopedCollection]:
    """scoped() for the route's caller; bump=False (threads and turns feed no cached persona)."""
    with active_user_profile_context({"chat_id": uid}):
        return scoped(mongo_db, name, bump=False)


def _conversations(mongo_db, uid: str) -> Optional[ScopedCollection]:
    return _scoped_for(mongo_db, uid, "conversations")


def _with_indexes(mongo_db, name: str, make) -> None:
    """`name`'s indexes, made once per database handle on the raw handle (tenant_db's rule);
    a failure is retried on the next call."""
    key = (id(mongo_db), name)
    if _indexes_ready.get(key) is not mongo_db:
        with _index_lock:
            if _indexes_ready.get(key) is not mongo_db:
                try:
                    make(mongo_db[name])
                    _indexes_ready[key] = mongo_db
                except Exception:  # noqa: BLE001 — retried on the next call
                    logger.warning("[conversations] index creation on %s failed", name, exc_info=True)


def _line_indexes(raw) -> None:
    raw.create_index([("user_id", 1), ("conversation_id", 1), ("seq", 1)],
                     unique=True, name="user_conv_seq_unique")
    # A line sent again under its own id («أعد المحاولة») is refused by the index, in the
    # same write that would keep it twice.
    raw.create_index([("user_id", 1), ("conversation_id", 1), ("client_msg_id", 1)],
                     unique=True, partialFilterExpression={"client_msg_id": {"$exists": True}},
                     name="user_conv_client_msg_unique")
    raw.create_index([("user_id", 1), ("conversation_id", 1), ("progress", 1)],
                     partialFilterExpression={"progress": {"$exists": True}},
                     name="user_conv_progress")


def _lines(mongo_db, uid: str) -> Optional[ScopedCollection]:
    _with_indexes(mongo_db, LINES, _line_indexes)
    return _scoped_for(mongo_db, uid, LINES)


def _add_line(mongo_db, uid: str, cid: str, message: dict) -> Optional[dict]:
    """Keep `message` as the conversation's next line. Returns the conversation's title fields
    and the line's `seq`, or None when the conversation is not his. DuplicateKeyError when the
    line's `client_msg_id` is in the conversation already."""
    conv = _conversations(mongo_db, uid).find_one_and_update(
        {"_id": cid}, {"$inc": {"msg_seq": 1}, "$set": {"updated_at": _now()}},
        projection={"title": 1, "title_generated": 1, "msg_seq": 1},
        return_document=ReturnDocument.AFTER)
    if conv is None:
        return None
    _lines(mongo_db, uid).insert_one({**message, "conversation_id": cid, "seq": conv["msg_seq"]})
    return conv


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
        if progress and _lines(mongo_db, uid).update_one(
                {"conversation_id": cid, "progress": progress},
                {"$set": {"text": message["text"]}}).matched_count:
            return True
        _add_line(mongo_db, uid, cid, message)
        return True
    except PyMongoError:
        logger.warning("[conversations] a message of Sandy's was not kept", exc_info=True)
        return False


def drop_progress(mongo_db, uid: str, cid: str, progress: str) -> None:
    """A fill's progress line taken out of his conversation, once what came of it is told."""
    if mongo_db is None or not uid or not progress or not valid_client_id(cid):
        return
    try:
        _lines(mongo_db, uid).delete_many({"conversation_id": cid, "progress": progress})
    except PyMongoError:
        logger.warning("[conversations] a fill's progress line was not taken out", exc_info=True)


def _turns(mongo_db, uid: str) -> ScopedCollection:
    def make(raw):
        raw.create_index([("user_id", 1), ("client_msg_id", 1)],
                         unique=True, name="user_client_msg_unique")
        _ensure_turn_ttl(mongo_db, raw)

    _with_indexes(mongo_db, _TURNS, make)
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


def register_conversations_api(app, mongo_db=None):
    def _coll():
        return None if mongo_db is None else mongo_db["conversations"]

    @app.route("/api/conversations", methods=["GET"])
    @require_auth
    def list_conversations(claims):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"items": []}), 200
        items = []
        for d in coll.find(
            {"user_id": uid},
            {"title": 1, "created_at": 1, "updated_at": 1},
        ).sort("updated_at", -1).limit(200):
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
        d = coll.find_one({"_id": cid, "user_id": uid}, {"title": 1, "created_at": 1, "updated_at": 1})
        if not d:
            return jsonify({"error": "not_found"}), 404
        limit = min(max(request.args.get("limit", PAGE, type=int), 1), MAX_PAGE)
        before = request.args.get("before", type=int)
        query: dict = {"conversation_id": cid}
        if before is not None:
            query["seq"] = {"$lt": before}
        rows = list(_lines(mongo_db, uid).find(query, {"_id": 0, "user_id": 0, "conversation_id": 0})
                    .sort("seq", -1).limit(limit + 1))
        page = rows[:limit][::-1]
        body = {
            "id": str(d["_id"]),
            "title": d.get("title", ""),
            "created_at": d.get("created_at", ""),
            "updated_at": d.get("updated_at", ""),
            "messages": page,
        }
        if len(rows) > limit:
            body["next"] = page[0]["seq"]
        return jsonify(body), 200

    @app.route("/api/conversations/<cid>", methods=["PATCH"])
    @require_auth
    def rename_conversation(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "no_user"}), 403
        title = (request.get_json(silent=True) or {}).get("title", "").strip()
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
        if coll.delete_one({"_id": cid, "user_id": uid}).deleted_count:
            _lines(mongo_db, uid).delete_many({"conversation_id": cid})
        return jsonify({"ok": True}), 200

    @app.route("/api/conversations/<cid>/messages", methods=["POST"])
    @require_auth
    def append_message(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "no_user"}), 403
        body = request.get_json(silent=True) or {}
        role = (body.get("role") or "").strip()
        text = (body.get("text") or "").strip()
        files = _attachment_refs(body.get("attachments"))
        if role not in ("user", "sandy") or not (text or files):
            return jsonify({"error": "bad_message"}), 400
        text = text[:_MAX_MESSAGE_CHARS]

        # A new chat whose id the app chose; 404 if the id is someone else's.
        if not ensure_conversation(mongo_db, uid, cid):
            return jsonify({"error": "not_found"}), 404

        message = {"role": role, "text": text, "ts": _now()}
        cmid = str(body.get("client_msg_id") or "")
        if role == "user" and valid_client_id(cmid):
            # The line's id, so a rewind takes back the turn of this line and no other, and a
            # line sent again under it is kept once.
            message["client_msg_id"] = cmid
        if files:
            message["attachments"] = files
        if role == "sandy" and live_of(body.get("live")):
            # The fill her reply named, for its «خليني أشوف» when the chat is opened again.
            message["live"] = live_of(body.get("live"))
        if role == "sandy" and boards_of(body.get("boards")):
            # The pages her reply made or changed, for its «افتح الصفحة» when the chat is opened again.
            message["boards"] = boards_of(body.get("boards"))
        kept_parts = [p for p in parts.clean(body.get("parts")) if p["type"] != "action"]
        if role == "sandy" and kept_parts:
            # Its notes, charts and links, for when the chat is opened again. Never its buttons:
            # a «yes» or an undo from days ago must not come back.
            message["parts"] = kept_parts
        try:
            d = _add_line(mongo_db, uid, cid, message)
        except DuplicateKeyError:
            # A line sent again under its own id («أعد المحاولة») is in this conversation already.
            return jsonify({"ok": True}), 200
        if d is None:  # deleted while this line was on its way
            return jsonify({"ok": True}), 200
        # First user message is the fallback title.
        if role == "user" and not (d.get("title") or "").strip():
            coll.update_one({"_id": cid, "user_id": uid}, {"$set": {"title": _title_from(text)}})

        # First Sandy reply: generate a smart title from the first exchange, once. The
        # claim is atomic and kept on failure, so a model that is down is not asked again
        # with every reply (the first message stays the title).
        if role == "sandy" and not d.get("title_generated") and coll.update_one(
                {"_id": cid, "user_id": uid, "title_requested": {"$ne": True}},
                {"$set": {"title_requested": True}}).modified_count:
            last = _lines(mongo_db, uid).find_one(
                {"conversation_id": cid, "seq": {"$lt": d["msg_seq"]}}, {"role": 1, "text": 1},
                sort=[("seq", -1)]) or {}
            last_user = last.get("text", "") if last.get("role") == "user" else ""
            _generate_title_async(coll, cid, uid, last_user, text)
        return jsonify({"ok": True}), 200

    @app.route("/api/conversations/<cid>/rewind", methods=["POST"])
    @require_auth
    def rewind_conversation(claims, cid):
        uid = _uid(claims)
        coll = _coll()
        if not uid or coll is None:
            return jsonify({"error": "no_user"}), 403
        keep_user = bool((request.get_json(silent=True) or {}).get("keep_user"))
        if turn_running(mongo_db, uid):
            return jsonify({"error": "turn_running",
                            "message": lang.say("still_stopping")}), 409
        if not coll.find_one({"_id": cid, "user_id": uid}, {"_id": 1}):
            return jsonify({"error": "not_found"}), 404
        lines = _lines(mongo_db, uid)
        msgs = list(lines.find({"conversation_id": cid}).sort("seq", -1).limit(2))[::-1]
        tail = [m.get("role") for m in msgs]
        drop = 0
        if tail and tail[-1] == "sandy":
            drop += 1
        if not keep_user and len(tail) > drop and tail[-1 - drop] == "user":
            drop += 1
        # The user line whose turn goes: the one before the reply, or the last one.
        line = next((m for m in reversed(msgs) if m.get("role") == "user"), None)
        if drop:
            lines.delete_many({"_id": {"$in": [m["_id"] for m in msgs[-drop:]]}})
        undone, kept = 0, ""
        if drop and line is not None:
            from app.blocks import _base as blocks_base
            from app.brain import stm
            # What the dropped reply did (added, changed, deleted) goes back; devices stay
            # as they are. Memory forgets the turn only when it is this line's.
            effects = stm.rewind(cid, uid, msg_id=str(line.get("client_msg_id") or ""),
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
        status, _ = turn_status(mongo_db, uid, str(body.get("client_msg_id") or ""), cid)
        if status == "processing":
            stops.request(uid, cid, partial)
        else:
            stm.cut_last(cid, uid, stops.cut(partial))
        return jsonify({"ok": True}), 200

    @app.route("/api/conversations/search", methods=["GET"])
    @require_auth
    def search_conversations(claims):
        uid = _uid(claims)
        coll = _coll()
        q = (request.args.get("q") or "").strip()[:MAX_SEARCH_QUERY]
        if not uid or coll is None or not q:
            return jsonify({"items": []}), 200
        # 1) Text match over titles, then over lines (each conversation's first matching
        # line is its snippet), in the database; a title match shows the title.
        found = {
            str(d["_id"]): (d, d.get("title", "") or "")
            for d in coll.find({"user_id": uid, **contains("title", q)}, {"title": 1, "updated_at": 1})
            .sort("updated_at", -1).limit(_MAX_SEARCH_RESULTS)
        }
        first_lines = {
            r["_id"]: r["text"]
            for r in _lines(mongo_db, uid).aggregate([
                {"$match": contains("text", q)},
                {"$sort": {"conversation_id": 1, "seq": 1}},
                {"$group": {"_id": "$conversation_id", "text": {"$first": "$text"}}},
            ])
        }
        for d in coll.find(
            {"_id": {"$in": [cid for cid in first_lines if cid not in found]}, "user_id": uid},
            {"title": 1, "updated_at": 1},
        ).sort("updated_at", -1).limit(_MAX_SEARCH_RESULTS):
            found[str(d["_id"])] = (d, first_lines[d["_id"]] or "")
        ranked = sorted(found.items(), key=lambda kv: kv[1][0].get("updated_at", ""), reverse=True)
        items = [{
            "id": cid,
            "title": d.get("title", "") or lang.say("chat_untitled"),
            "snippet": snippet[:120],
            "updated_at": d.get("updated_at", ""),
        } for cid, (d, snippet) in ranked[:_MAX_SEARCH_RESULTS]]
        seen = {i["id"] for i in items}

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
