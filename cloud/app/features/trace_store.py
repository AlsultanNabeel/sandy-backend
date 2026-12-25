"""The turn trace: one row per turn of chat, voice or background work, kept thirty days.

What a turn was asked, what it answered, every tool it ran (arguments, result, time) and
every model call (tokens, time, cost). The words — the request, the reply, tools'
arguments and results — are sealed with the memory key (`ltm_crypto`); without the key
none are kept, only the numbers, never plain text.

A turn collects into a `Trace` that is current for its thread (`using`, a context
variable, so the side-by-side tools of one step see it); the model client and the tools
report into whatever is current (`note_model_call`, `note_tool`) and do nothing when
nothing is, except on the month's sum: `finish` writes the row and adds its cost to the user's
month (`allowance`), a call that ends after it (a background job begun in the turn) is added to
both, and a paid call with no trace is added to the month alone. None of it ever raises: a
trace never breaks a turn.

Rows are written under their user (`ScopedCollection`). Only the owner reads them
(`api/owner_api.py`), across users, and the words open for the owner's own turns only.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

from pymongo.errors import PyMongoError

from app.blocks._base import new_id
from app.db import get_db
from app.features import allowance, pricing
from app.utils import ltm_crypto
from app.utils.tenant_db import ScopedCollection
from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

COLLECTION = "sandy_traces"
KEEP_DAYS = 30
SOURCES = ("chat", "voice", "background", "board")

_current: ContextVar[Optional["Trace"]] = ContextVar("sandy_trace", default=None)
# The kind of work a model call outside a turn is for (`background.call`: "task_review", …),
# kept on the call so a task's review is told apart from its thinking.
_doing: ContextVar[Optional[str]] = ContextVar("sandy_trace_doing", default=None)


def init_trace_store(mongo_db) -> None:
    if mongo_db is None:
        return
    for keys, extra in (([("expire_at", 1)], {"expireAfterSeconds": 0}),
                        ([("user_id", 1), ("at", -1)], {}),
                        ([("at", -1)], {}),
                        ([("source", 1), ("at", -1)], {})):
        try:
            mongo_db[COLLECTION].create_index(keys, background=True, **extra)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[traces] index %s skipped: %s", keys, exc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _seal(value: Any) -> Optional[str]:
    """The value sealed with the memory key, or None: never plain text."""
    if value is None or not ltm_crypto.encryption_ready():
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    sealed = ltm_crypto.encrypt_field(text)
    return sealed if sealed.startswith(ltm_crypto._PREFIX) else None


def _open(value: Optional[str], as_json: bool) -> Any:
    if not value:
        return None
    text = ltm_crypto.decrypt_field(value)
    if text.startswith(ltm_crypto._PREFIX):
        return None
    if not as_json:
        return text
    try:
        return json.loads(text)
    except ValueError:
        return text


def _collection(user_id: str):
    return ScopedCollection(get_db()[COLLECTION], user_id, bump=False)


class Trace:
    """What one turn did, gathered while it runs."""

    def __init__(self, user_id: str, source: str, *, thread_id: str = "",
                 turn_id: Optional[str] = None, task_id: Optional[str] = None):
        self.id = turn_id or new_id()
        self.task_id = str(task_id) if task_id else None
        # Something found wrong outside a turn (`note_error`), kept on its row.
        self.error: Optional[str] = None
        self.user_id = str(user_id or "")
        self.source = source if source in SOURCES else "chat"
        self.thread_id = str(thread_id or "")
        self.at = _now()
        self._t0 = time.perf_counter()
        self._lock = threading.Lock()
        self.model_calls: List[Dict[str, Any]] = []
        self.tools: List[Dict[str, Any]] = []
        # Calls to paid services that are not models (`pricing.FEES`): {what, usd}.
        self.fees: List[Dict[str, Any]] = []
        # The skills opened in it (`note_skill`): {id, version, status, via, blocked, name}.
        self.skills: List[Dict[str, Any]] = []
        # His rules that went into its prompt (`rules_store.rules_block`), by id.
        self.rules: List[str] = []
        # What became of a suggestion in it (`suggestions_store`): {id, did}.
        self.suggestion: Optional[Dict[str, str]] = None
        # His day's brief given in it (`features/day_brief`): how long it took to read, in ms.
        self.brief_ms: Optional[int] = None
        # A turn the server began on an open call (`api/voice_ws/inbox`): who spoke first, and
        # for which of his background jobs. Every other turn is his.
        self.spoken_by: Optional[str] = None
        self.job_id: Optional[str] = None
        # The live model's turn being counted (`note_live_usage`); one voice turn of ours can
        # span two of its turns, each billed on its own.
        self._live: Optional[Dict[str, Any]] = None
        # Its row is being written, or never will be (`skip`): what is counted after that waits in
        # ``_late`` until the row is there (``_kept``), then is added to it (`_add_late`).
        self._closed = False
        self._kept: Optional[bool] = None
        self._late: List["tuple[str, Dict[str, Any]]"] = []
        self._routed_by = ""

    def end_live_turn(self) -> None:
        """The live model's turn ended: its next usage is a model call of its own."""
        with self._lock:
            self._live = None

    def add_model_call(self, provider: str, model: str, *, tokens_in: int = 0,
                       tokens_out: int = 0, tokens_cached: int = 0, tokens_reasoning: int = 0,
                       ms: float = 0, what: Optional[str] = None) -> None:
        """``tokens_reasoning`` is the part of ``tokens_out`` a reasoning model thought; ``what``
        the kind of work outside a turn it was for."""
        call = {"provider": provider, "model": str(model or ""), "tokens_in": int(tokens_in or 0),
                "tokens_out": int(tokens_out or 0), "tokens_cached": int(tokens_cached or 0),
                "tokens_reasoning": int(tokens_reasoning or 0), "ms": round(float(ms or 0))}
        if what:
            call["what"] = what
        self._count("model_calls", call)

    def _count(self, field: str, entry: Dict[str, Any]) -> None:
        """One more model call or fee (``field``), also after the row was written."""
        with self._lock:
            if not self._closed:
                getattr(self, field).append(entry)
                return
            self._late.append((field, entry))
            if self._kept is None:
                return
        self._add_late()

    def _add_late(self) -> None:
        with self._lock:
            late, self._late = self._late, []
        if not late or not self.user_id or get_db() is None:
            return
        calls = [e for f, e in late if f == "model_calls"]
        fees = [e for f, e in late if f == "fees"]
        spent = _spent(self.source, self._routed_by, calls, fees)
        allowance.add(self.user_id, spent)
        if not self._kept:
            return
        try:
            _collection(self.user_id).update_one({"_id": self.id}, {
                "$push": {"model_calls": {"$each": calls}, "fees": {"$each": fees}},
                "$inc": {"cost_usd": round(sum(spent.values()), 8),
                         **{k: sum(c.get(k, 0) for c in calls)
                            for k in ("tokens_in", "tokens_out", "tokens_reasoning")}}})
        except PyMongoError as exc:  # a trace never breaks the work it counts
            logger.warning("[traces] a late call of %s not kept: %s", self.id, exc)

    def add_tool(self, name: str, args: Any, result: Any, ms: float = 0) -> None:
        ok = bool(result.get("ok")) if isinstance(result, dict) else False
        with self._lock:
            self.tools.append({"name": name, "args": args, "result": result, "ok": ok,
                               "ms": round(float(ms or 0))})

    def add_skill(self, skill: Dict[str, Any]) -> None:
        with self._lock:
            self.skills.append(dict(skill))

    def add_fee(self, what: str, usd: float) -> None:
        self._count("fees", {"what": str(what), "usd": float(usd or 0)})

    def cost(self) -> float:
        """What it has cost so far, in dollars: its model calls and its fees."""
        with self._lock:
            calls, fees = list(self.model_calls), list(self.fees)
        return sum(_spent(self.source, self._routed_by, calls, fees).values())

    def _row(self, request: str, reply: str, routed_by: str, error: Optional[str]) -> Dict[str, Any]:
        with self._lock:
            calls = list(self.model_calls)
            used = list(self.tools)
            fees = list(self.fees)
            skills = list(self.skills)
        cost = self.cost()
        return {
            "_id": self.id, "at": self.at, "source": self.source, "thread_id": self.thread_id,
            "routed_by": routed_by,
            "request": _seal(request or None), "reply": _seal(reply or None),
            "tools": [{**t, "args": _seal(t["args"]), "result": _seal(t["result"])} for t in used],
            "model_calls": calls,
            "fees": fees,
            "tokens_in": sum(c["tokens_in"] for c in calls),
            "tokens_out": sum(c["tokens_out"] for c in calls),
            "tokens_reasoning": sum(c.get("tokens_reasoning", 0) for c in calls),
            "cost_usd": round(cost, 8),
            "ms_total": round((time.perf_counter() - self._t0) * 1000),
            "skills": [{**k, "name": _seal(k.get("name") or None)} for k in skills], "rules": list(self.rules),
            "suggestion": self.suggestion, "task_id": self.task_id, "error": error,
            "brief_ms": self.brief_ms, "spoken_by": self.spoken_by, "job_id": self.job_id,
            "encrypted": ltm_crypto.encryption_ready(),
            "expire_at": self.at + timedelta(days=KEEP_DAYS),
        }

    def finish(self, *, request: str = "", reply: str = "", routed_by: str = "",
               error: Optional[str] = None) -> Optional[str]:
        """Write the row; its id, or None when it could not be written (logged, not raised)."""
        if not self.user_id:
            logger.warning("[traces] %s turn %s has no user — not kept", self.source, self.id)
            return None
        if get_db() is None:
            return None
        self._routed_by = routed_by
        with self._lock:
            self._closed = True
        kept = False
        try:
            _collection(self.user_id).insert_one(self._row(request, reply, routed_by, error))
            kept = True
        except Exception as exc:  # noqa: BLE001 — a trace never breaks the turn
            logger.warning("[traces] %s turn %s not kept: %s", self.source, self.id, exc)
        allowance.add(self.user_id, _spent(self.source, routed_by, self.model_calls, self.fees))
        self._settle(kept)
        return self.id if kept else None

    def skip(self, routed_by: str) -> None:
        """No row for it: nothing was counted. What is counted later still goes on the month."""
        self._routed_by = routed_by
        with self._lock:
            self._closed = True
        self._settle(False)

    def _settle(self, kept: bool) -> None:
        with self._lock:
            self._kept = kept
        self._add_late()


def _spent(source: str, doing: str, calls: List[Dict[str, Any]],
           fees: List[Dict[str, Any]]) -> Dict[str, float]:
    """What ``calls`` and ``fees`` cost in dollars, by the month's kinds (`allowance.KINDS`)."""
    out: Dict[str, float] = {}
    for c in calls:
        kind = allowance.kind_of(source, doing)
        out[kind] = out.get(kind, 0.0) + pricing.cost(
            c["model"], tokens_in=c["tokens_in"], tokens_out=c["tokens_out"],
            tokens_cached=c["tokens_cached"])
    for f in fees:
        kind = allowance.kind_of_fee(f["what"])
        out[kind] = out.get(kind, 0.0) + f["usd"]
    return out


@contextmanager
def using(trace: Optional[Trace]) -> Iterator[Optional[Trace]]:
    token = _current.set(trace)
    try:
        yield trace
    finally:
        _current.reset(token)


def current() -> Optional[Trace]:
    return _current.get()


def note_model_call(provider: str, model: str, *, tokens_in: int = 0, tokens_out: int = 0,
                    tokens_cached: int = 0, tokens_reasoning: int = 0, ms: float = 0) -> None:
    trace = _current.get()
    if trace is not None:
        trace.add_model_call(provider, model, tokens_in=tokens_in, tokens_out=tokens_out,
                             tokens_cached=tokens_cached, tokens_reasoning=tokens_reasoning, ms=ms,
                             what=_doing.get())
        return
    # Outside any trace (a memory looked up before the turn, an entry the app adds): no row of
    # its own, but still on his month.
    allowance.add(current_user_id() or "", {
        allowance.kind_of("", _doing.get() or ""): pricing.cost(
            model, tokens_in=tokens_in, tokens_out=tokens_out, tokens_cached=tokens_cached)})


def note_usage(provider: str, model: str, usage: Any, ms: float = 0) -> None:
    """An OpenAI-shaped ``usage`` (prompt / completion / cached tokens) into the current trace."""
    if usage is None:
        return
    details = getattr(usage, "prompt_tokens_details", None)
    note_model_call(provider, model, tokens_in=getattr(usage, "prompt_tokens", 0) or 0,
                    tokens_out=getattr(usage, "completion_tokens", 0) or 0,
                    tokens_cached=getattr(details, "cached_tokens", 0) or 0, ms=ms)


def _context_tokens(usage: Any) -> int:
    """The whole context a live message reports (`prompt_tokens_details`, per modality),
    else its top-level prompt count."""
    details = getattr(usage, "prompt_tokens_details", None) or []
    whole = sum(int(getattr(d, "token_count", 0) or 0) for d in details)
    return whole or int(getattr(usage, "prompt_token_count", 0) or 0)


def note_live_usage(trace: Optional[Trace], model: str, usage: Any) -> None:
    """A live voice message's ``usage_metadata`` into the call's turn, as one model call.

    Every server message carries one. Its top-level prompt count is a small slice; the
    whole context, which is billed once per turn, is in `prompt_tokens_details` and grows
    through the turn, so the turn's input is the largest one seen, not their sum. The
    answer's tokens are the message's own, so they add up."""
    if trace is None or usage is None:
        return
    seen_in = _context_tokens(usage)
    thought = int(getattr(usage, "thoughts_token_count", 0) or 0)
    out = int(getattr(usage, "response_token_count", 0) or 0) + thought   # billed as output
    cached = int(getattr(usage, "cached_content_token_count", 0) or 0)
    with trace._lock:
        call = trace._live
        if call is None:
            trace._live = {"provider": "gemini", "model": str(model or ""), "tokens_in": seen_in,
                           "tokens_out": out, "tokens_cached": cached, "tokens_reasoning": thought,
                           "ms": 0}
            trace.model_calls.append(trace._live)
            return
        call["tokens_in"] = max(call["tokens_in"], seen_in)
        call["tokens_cached"] = max(call["tokens_cached"], cached)
        call["tokens_out"] += out
        call["tokens_reasoning"] += thought


def note_tool(name: str, args: Any, result: Any, ms: float = 0) -> None:
    trace = _current.get()
    if trace is not None:
        trace.add_tool(name, args, result, ms)


def note_skill(skill_id: str, version: int, status: str, via: str, *, blocked: int = 0,
               name: str = "") -> None:
    """A skill opened in the current turn (`via` open) or read by a task's run (`via` task): its
    id, version and status, how many of its steps were blocked there; its name sealed."""
    trace = _current.get()
    if trace is not None:
        trace.add_skill({"id": str(skill_id or ""), "version": int(version or 0), "status": str(status or ""),
                         "via": via, "blocked": int(blocked or 0), "name": str(name or "")})
def note_rules(ids: List[str]) -> None:
    """His rules that went into the current turn's prompt."""
    trace = _current.get()
    if trace is not None:
        with trace._lock:
            trace.rules = list(dict.fromkeys([*trace.rules, *(str(i) for i in ids)]))


def note_suggestion(suggestion_id: str, did: str) -> None:
    """What became of a suggestion in the current turn: offered, accepted, refused, dropped, expired."""
    trace = _current.get()
    if trace is not None:
        trace.suggestion = {"id": str(suggestion_id), "did": str(did)}


def note_brief(ms: float) -> None:
    """His day's brief went into the current turn, read in ``ms``."""
    trace = _current.get()
    if trace is not None:
        trace.brief_ms = round(ms)


def note_fee(name: str, count: float = 1) -> None:
    """``count`` calls (or hours) of the paid service ``name`` (`pricing.FEES`) into the current trace."""
    trace = _current.get()
    if trace is not None:
        trace.add_fee(name, pricing.fee(name) * count)
    else:
        allowance.add(current_user_id() or "",
                      {allowance.kind_of_fee(name): pricing.fee(name) * count})


@contextmanager
def doing(what: str) -> Iterator[None]:
    """The model calls made inside are for ``what`` (kept on each call)."""
    token = _doing.set(what)
    try:
        yield
    finally:
        _doing.reset(token)


def note_error(error: str) -> None:
    """Something found wrong outside a turn, on the current background row."""
    trace = _current.get()
    if trace is not None:
        trace.error = str(error)[:2000]


@contextmanager
def background(user_id: str, what: str, task_id: Optional[str] = None,
               keep: bool = False) -> Iterator[Trace]:
    """Model calls made for a user outside a turn (a summary, a title, a task's run, which
    names its task): a row of numbers, written when a model call or a paid one was made or an error noted,
    or always with ``keep`` (a fill, whose every action on a page is on it)."""
    trace = Trace(user_id, "background", task_id=task_id)
    try:
        with using(trace):
            yield trace
    finally:
        # Also when the work raised: what it had spent by then was spent.
        if keep or trace.model_calls or trace.fees or trace.error:
            trace.finish(routed_by=what, error=trace.error)
        else:
            trace.skip(what)


def tools_between(user_id: str, since: datetime) -> List[Dict[str, Any]]:
    """His own chat and call tools since ``since`` that worked, oldest first: {at, name, args,
    request}, their words opened here (none without the memory key). What the night's routine
    scan reads (`features/routines.py`); his account only."""
    if get_db() is None or not user_id:
        return []
    out: List[Dict[str, Any]] = []
    # بلا سقف: a routine is every time he asked in the window (since is at most five weeks back,
    # his own rows, three fields); a cap would drop the oldest repeats and miss a weekly one.
    rows = _collection(user_id).find({"at": {"$gte": since}, "source": {"$in": ["chat", "voice"]}},
                                     {"at": 1, "tools": 1, "request": 1}).sort("at", 1)
    for row in rows:
        request = None
        for t in row.get("tools") or []:
            if not t.get("ok"):
                continue
            args = _open(t.get("args"), True)
            if not isinstance(args, dict):
                continue
            if request is None:
                request = _open(row.get("request"), False) or ""
            out.append({"at": row["at"], "name": t.get("name"), "args": args, "request": request})
    return out


def recent_tools(user_id: str, *, days: int = 7, turns: int = 60) -> List[Dict[str, Any]]:
    """His own newest tool runs, newest first: {at, source, name, ok, result}, from his last
    ``turns`` turns that ran one. ``result`` opens the sealed result when called (None without the
    memory key). A read that fails raises: nothing found and not read are two answers."""
    if get_db() is None or not user_id:
        return []
    rows = _collection(user_id).find(
        {"at": {"$gte": _now() - timedelta(days=days)}, "tools.0": {"$exists": True}},
        {"at": 1, "source": 1, "tools": 1}).sort("at", -1).limit(turns)
    return [{"at": row["at"], "source": row.get("source") or "", "name": t.get("name") or "",
             "ok": bool(t.get("ok")), "result": lambda sealed=t.get("result"): _open(sealed, True)}
            for row in rows for t in reversed(row.get("tools") or [])]


# ── the owner's reads, across users ──────────────────────────────────────────

def _raw():
    return get_db()[COLLECTION]


def _skills(row: Dict[str, Any], own: bool) -> List[Dict[str, Any]]:
    """The skills of a turn: a name opened for the owner's own turns only, else id and version."""
    out = []
    for k in row.get("skills") or []:
        shown = {f: v for f, v in k.items() if f != "name"}
        if own:
            shown["name"] = _open(k.get("name"), False)
        out.append(shown)
    return out


def _without_words(row: Dict[str, Any], owner_id: str = "") -> Dict[str, Any]:
    out = {k: v for k, v in row.items() if k not in ("request", "reply", "expire_at")}
    out["tools"] = [{k: v for k, v in t.items() if k not in ("args", "result")}
                    for t in row.get("tools") or []]
    out["skills"] = _skills(row, bool(owner_id) and row.get("user_id") == owner_id)
    return out


def list_traces(owner_id: str, *, limit: int = 50, user: Optional[str] = None,
                source: Optional[str] = None) -> List[Dict[str, Any]]:
    """The newest turns, numbers and names only, for the owner."""
    query: Dict[str, Any] = {}
    if user:
        query["user_id"] = str(user)
    if source:
        query["source"] = str(source)
    rows = _raw().find(query).sort("at", -1).limit(max(1, min(int(limit), 200)))
    return [_without_words(r, owner_id) for r in rows]


def get_trace(owner_id: str, trace_id: str) -> Optional[Dict[str, Any]]:
    """One turn whole; its words opened only when it is the owner's own."""
    row = _raw().find_one({"_id": str(trace_id)})
    if row is None:
        return None
    own = bool(owner_id) and row.get("user_id") == owner_id
    out = {k: v for k, v in row.items() if k != "expire_at"}
    out["request"] = _open(row.get("request"), False) if own else None
    out["reply"] = _open(row.get("reply"), False) if own else None
    out["tools"] = [{**t, "args": _open(t.get("args"), True) if own else None,
                     "result": _open(t.get("result"), True) if own else None}
                    for t in row.get("tools") or []]
    out["skills"] = _skills(row, own)
    return out


def _label(user_id: str) -> str:
    from app.features import users_store

    user = users_store.get_user(user_id) or {}
    return str(user.get("name") or user.get("email") or "")


def costs(days: int = 30) -> Dict[str, Any]:
    """What was spent in the last ``days``, by user and by source."""
    match = {"$match": {"at": {"$gte": _now() - timedelta(days=days)}}}
    users = [{"user_id": str(g["_id"] or ""), "label": _label(str(g["_id"] or "")),
              "turns": g["turns"], "tokens_in": g["tokens_in"], "tokens_out": g["tokens_out"],
              "tokens_reasoning": g["tokens_reasoning"],
              "usd": round(g["usd"], 6)}
             for g in _raw().aggregate([match, {"$group": {
                 "_id": "$user_id", "turns": {"$sum": 1}, "tokens_in": {"$sum": "$tokens_in"},
                 "tokens_out": {"$sum": "$tokens_out"},
                 "tokens_reasoning": {"$sum": {"$ifNull": ["$tokens_reasoning", 0]}},
                 "usd": {"$sum": "$cost_usd"}}}])]
    sources = [{"source": str(g["_id"] or ""), "turns": g["turns"], "usd": round(g["usd"], 6)}
               for g in _raw().aggregate([match, {"$group": {
                   "_id": "$source", "turns": {"$sum": 1}, "usd": {"$sum": "$cost_usd"}}}])]
    by_task = [{"task_id": str(g["_id"]["task"]), "user_id": str(g["_id"]["user"] or ""),
                "runs": g["runs"], "usd": round(g["usd"], 6)}
               for g in _raw().aggregate([
                   {"$match": {"at": {"$gte": _now() - timedelta(days=days)},
                               "task_id": {"$nin": [None, ""]}}},
                   {"$group": {"_id": {"task": "$task_id", "user": "$user_id"},
                               "runs": {"$sum": 1}, "usd": {"$sum": "$cost_usd"}}}])]
    return {"days": days, "total_usd": round(sum(u["usd"] for u in users), 6),
            "by_user": sorted(users, key=lambda u: -u["usd"]),
            "by_source": sorted(sources, key=lambda s: -s["usd"]),
            "by_task": sorted(by_task, key=lambda t: -t["usd"])}
