"""What of his memory is close to a message: his log's related entries, and what fell out of
this conversation and his others."""

from __future__ import annotations

import logging
import re
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from pymongo.errors import PyMongoError
from typing import Any, Dict, Iterator, List, Optional, Tuple

from app.blocks import _base, entries, vector_index
from app.brain.prompt_lines import plain, when_of
from app.utils.thread_pool import at_once, at_once_inner

logger = logging.getLogger(__name__)

TOP_ENTRIES = 8
# This conversation's newest summaries, and the other conversations' closest ones.
THREAD_SUMMARIES = 2
PAST_CONVERSATIONS = 2


def _words(message: str) -> List[str]:
    return [w for w in re.findall(r"\w+", message or "") if len(w) >= 3][:8]


def worth_looking_up(message: str) -> bool:
    """A greeting or a two-word order has nothing to look up."""
    return len((message or "").split()) >= 3


def similar_entries(message: str, k: int = TOP_ENTRIES, kind: Optional[str] = None,
                    vector: Optional[List[float]] = None) -> List[Dict[str, Any]]:
    """Top-k log entries for this message (of ``kind``, else every kind but facts,
    summaries and habit ticks): the vector index first, word search when it has nothing.
    ``vector`` is the message's embedding when the caller already has it."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None or not (message or "").strip():
        return []
    # An asked-for kind is always looked up.
    if kind is None and not worth_looking_up(message):
        return []
    vector = vector or entries.embed_text(message)
    # Facts are already in the prompt; summaries are recall's job; habit ticks are not memories.
    base_q: Dict[str, Any] = {"kind": kind or {"$nin": ["fact", "summary", "habit"]}}
    if vector:
        try:
            docs = coll.vector_search(vector, index=vector_index.NAME, k=k, filter=base_q)
        except (PyMongoError, NotImplementedError) as exc:  # no Atlas (tests)
            logger.warning("[context] vector search unavailable, word search instead: %s", exc)
            docs = []
        else:
            reason = None if docs else vector_index.not_ready_reason(coll)
            if reason:
                logger.warning("[context] vector index %s %s, word search instead", vector_index.NAME, reason)
        if docs:
            return [_base.out(d) for d in docs]
    words = _words(message)
    if not words:
        return []
    q = {**base_q, "$or": [_base.text_filter(w) for w in words]}
    return [_base.out(d) for d in coll.find(q, {"embedding": 0}).sort("at", -1).limit(k)]


def conversation_block(thread_id: str, message: str,
                       vector: Optional[List[float]] = None) -> str:
    """What fell out of this conversation's turns (its newest summaries, oldest first),
    then the other conversations closest to this message."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None:
        return ""
    parts: List[str] = []
    if thread_id:
        own = list(coll.find({"kind": "summary", "data.thread_id": str(thread_id)},
                             {"embedding": 0}).sort("at", -1).limit(THREAD_SUMMARIES))
        lines = [plain(_base.out(d)) for d in reversed(own)]
        if any(lines):
            parts.append("قبل هيك بهالمحادثة:\n" + "\n".join(f"- {t}" for t in lines if t))
    if worth_looking_up(message):
        others = [e for e in similar_entries(message, k=PAST_CONVERSATIONS + THREAD_SUMMARIES,
                                             kind="summary", vector=vector)
                  if str((e.get("data") or {}).get("thread_id")) != str(thread_id) and plain(e)]
        if others:
            parts.append("من محادثات قبل (ممكن تفيد):\n" + "\n".join(
                entry_line(e) for e in others[:PAST_CONVERSATIONS]))
    return "\n\n".join(parts)


def memory_lookup(message: str, thread_id: str, vector: Optional[List[float]],
                   fan=at_once) -> Tuple[List[Dict[str, Any]], str]:
    """(what in his log is related to this message, what fell out of this conversation and
    his others): the two searches, side by side on ``fan``'s pool, with one embedding."""
    related, conversation = fan(
        lambda: [e for e in similar_entries(message, vector=vector) if plain(e)],
        lambda: conversation_block(thread_id, message, vector))
    return related.result(), conversation.result()


# The memory lookup a chat request started before its own reads (`lookup_ahead`), for its
# turn's `build_system`: (the message, the conversation, the lookup's future).
_ahead: ContextVar[Optional[Tuple[str, str, Future]]] = ContextVar("context_ahead", default=None)


@contextmanager
def lookup_ahead(message: str, thread_id: str) -> Iterator[None]:
    """Starts this message's memory lookup (the embedding, then both vector searches) on the
    pool now, while the request still reads what the turn needs (the held question, the
    conversation, the turn's own checks), instead of after them in `build_system`. Inside the
    caller's profile: the searches are his tenant's. `build_system` takes it for the same
    message in the same conversation; anything else in the block looks up as before."""
    def lookup() -> Tuple[List[Dict[str, Any]], str]:
        vector = entries.embed_text(message) if worth_looking_up(message) else None
        # On the inner pool: this job is on the fan-out pool and waits on them.
        return memory_lookup(message, thread_id, vector or None, fan=at_once_inner)
    token = _ahead.set((message, thread_id, at_once(lookup)[0]))
    try:
        yield
    finally:
        _ahead.reset(token)


def looked_up_ahead(message: str, thread_id: str) -> Optional[Future]:
    ahead = _ahead.get()
    if ahead is None or ahead[0] != message or ahead[1] != thread_id:
        return None
    return ahead[2]


def entry_line(e: Dict[str, Any]) -> str:
    return f"- [{e.get('kind')} {when_of(e.get('at'))[:10]}] {plain(e)}"
