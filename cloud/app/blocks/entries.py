"""LOG block (sandy_entries): everything that happened, or that Sandy learned.

{user_id, kind, text, data, at, source, embedding}
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from itertools import islice
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple

from app.blocks import _base
from app.blocks.kinds import LOG, validate
from app.integrations import embeddings
from app.utils.ltm_crypto import SEAL, decrypt_field, encrypt_field

logger = logging.getLogger(__name__)

# How the id of a listening session's note begins; the rest is the session's.
LISTEN_NOTE = "listen-"
SOURCES = ("chat", "voice", "app")


def init_entries_store(mongo_db) -> None:
    if mongo_db is None:
        return
    for keys in ([("user_id", 1), ("kind", 1), ("at", -1)],
                 [("user_id", 1), ("at", -1)]):
        try:
            mongo_db[_base.ENTRIES].create_index(keys, background=True)
        except Exception as exc:  # noqa: BLE001 — one failed index must not skip the rest
            logger.warning("[blocks] entries index %s skipped: %s", keys, exc)


def embed_text(text: str) -> Optional[List[float]]:
    """The repo's one embedding helper; None when embeddings are off or fail."""
    return embeddings.embed(text)


# Kept without a vector: a habit's day is found by its date, and a tick waited on the embedding
# call to store 20 KB nobody searches.
NO_VECTOR = ("habit",)
# His diary is sealed as it is written, and only its owner's reads open it; it keeps its vector, so
# what he wrote of still comes back to her.
SEALED = ("journal",)


def add(kind: str, text: str, data: Optional[Mapping[str, Any]] = None, *,
        at: Optional[datetime] = None, source: str = "app", embed: bool = True,
        embedding: Optional[List[float]] = None,
        doc_id: Optional[str] = None) -> str:
    """New entry id, or "" with no tenant. Bad kind/data raises KindError."""
    clean = validate(LOG, kind, data)
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, got {source!r}")
    coll = _base.coll(_base.ENTRIES)
    if coll is None:
        return ""
    text = str(text or "").strip()
    if embedding is None and embed and text and kind not in NO_VECTOR:
        embedding = embed_text(text)
    if kind in SEALED:
        sealed = encrypt_field(text)
        clean = {**clean, **({"encrypted": True} if sealed != text else {})}
        text = sealed
    doc = {
        "_id": doc_id or _base.new_id(),
        "kind": kind,
        "text": text,
        "data": clean,
        "at": at or _base.now(),
        "source": source,
        "embedding": embedding,
    }
    _base.write("created", _base.ENTRIES, doc["_id"], coll,
                lambda s: coll.insert_one(doc, session=s), created=doc, text=doc["text"])
    return doc["_id"]


def get(entry_id: str) -> Optional[Dict[str, Any]]:
    coll = _base.coll(_base.ENTRIES)
    if coll is None or not entry_id:
        return None
    return _base.out(coll.find_one({"_id": entry_id}))


def update(entry_id: str, *, text: Optional[str] = None,
           data: Optional[Mapping[str, Any]] = None,
           at: Optional[datetime] = None, embed: bool = True, merge: bool = False) -> bool:
    """Change text / data / at; True when the entry exists. ``data`` replaces the whole of it,
    as the app sends it; with ``merge`` only the keys given change, so a writer that read the row
    a while ago (the category asked of the model) never puts back what changed since."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None or not entry_id:
        return False
    current = coll.find_one({"_id": entry_id}, {"kind": 1, "data.encrypted": 1})
    if current is None:
        return False
    changes: Dict[str, Any] = {}
    sealed = bool((current.get("data") or {}).get("encrypted"))
    if text is not None:
        changes["text"] = str(text).strip()
        if current["kind"] in SEALED:
            changes["text"], embed = decrypt_field(changes["text"]), True
        # A stale vector would keep matching the old wording.
        changes["embedding"] = embed_text(changes["text"]) if embed else None
        if current["kind"] in SEALED:
            changes["text"] = encrypt_field(changes["text"])
            sealed = changes["text"].startswith(SEAL)
            if data is None:
                changes["data.encrypted"] = sealed
    if data is not None and merge:
        changes.update({f"data.{k}": v for k, v in validate(LOG, current["kind"], data).items()})
    elif data is not None:
        # That it is sealed is the row's own: a writer that leaves it out does not take it off.
        changes["data"] = validate(LOG, current["kind"], {**data, **({"encrypted": True} if sealed else {})})
    if at is not None:
        changes["at"] = at
    if changes:
        _base.write("updated", _base.ENTRIES, entry_id, coll,
                    lambda s: coll.update_one({"_id": entry_id}, {"$set": changes}, session=s))
        if current["kind"] == "fact":
            _base.fact_changed()
    return True


def of_thread(thread_id: str, since: Optional[datetime] = None) -> List[str]:
    """The ids of the summaries made of one conversation (`brain/stm`), or only those made from
    ``since`` on."""
    coll = _base.coll(_base.ENTRIES)
    query: Dict[str, Any] = {"kind": "summary", "data.thread_id": thread_id}
    if since is not None:
        query["at"] = {"$gte": since}
    return [] if coll is None or not thread_id else [d["_id"] for d in coll.find(query, {"_id": 1})]


def delete(entry_id: str) -> bool:
    coll = _base.coll(_base.ENTRIES)
    if coll is None or not entry_id:
        return False
    current = coll.find_one({"_id": entry_id}, {"kind": 1})
    gone = _base.write("deleted", _base.ENTRIES, entry_id, coll,
                       lambda s: coll.delete_one({"_id": entry_id}, session=s).deleted_count > 0)
    if gone and (current or {}).get("kind") == "fact":
        _base.fact_changed()
    if gone and entry_id.startswith(LISTEN_NOTE):
        # The note of a listening session: every word she heard goes with it.
        from app.features import listen_store
        listen_store.discard(entry_id[len(LISTEN_NOTE):])
    return gone


def list_entries(kind: Optional[str] = None, *, since: Optional[datetime] = None,
                 until: Optional[datetime] = None, text: str = "",
                 exclude: Tuple[str, ...] = (),
                 limit: int = 100) -> List[Dict[str, Any]]:
    """Newest first; every filter optional. ``exclude`` drops kinds when no kind is given."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None:
        return []
    query: Dict[str, Any] = {}
    if kind:
        query["kind"] = kind
    elif exclude:
        query["kind"] = {"$nin": list(exclude)}
    rng = _base.range_filter(since, until)
    if rng:
        query["at"] = rng
    if text:
        return saying(coll, query, [text], _base.clamp(limit))
    return [_base.out(d) for d in coll.find(query, {"embedding": 0}).sort("at", -1).limit(_base.clamp(limit))]


def saying(coll, query: Mapping[str, Any], texts: List[str], limit: int) -> List[Dict[str, Any]]:
    """The newest rows of ``query`` that say one of ``texts``. What is sealed is opened to be looked
    in: the database cannot."""
    either = [_base.text_filter(t) for t in texts] + [{"text": {"$regex": f"^{SEAL}"}}]
    cursor = coll.find({**query, "$or": either}, {"embedding": 0}).sort("at", -1)
    says = re.compile("|".join(_base.text_pattern(t) for t in texts), re.IGNORECASE)
    found = (d for d in cursor if not str(d.get("text")).startswith(SEAL) or says.search(decrypt_field(d["text"])))
    return [_base.out(d) for d in islice(found, limit)]


def of_receipt(marks: List[str]) -> List[Dict[str, Any]]:
    """The expenses recorded from a receipt that carries one of ``marks`` (`features/receipts`)."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None or not marks:
        return []
    cursor = coll.find({"kind": "expense", "data.receipt": {"$in": marks}}, {"embedding": 0})
    return [_base.out(d) for d in cursor.sort("at", -1).limit(20)]


def not_in(currency: str) -> List[Dict[str, Any]]:
    """His expenses whose value is in another currency than ``currency``, or not known yet; one that
    names no currency at all is left out (`features/money`)."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None:
        return []
    # بلا سقف: a changed currency is worked out for every expense, and a value found leaves the set.
    rows = coll.find({"kind": "expense", "$or": [
        {"data.currency": {"$gt": "", "$ne": currency}},
        {"data.paid_currency": {"$gt": ""}, "data.amount": None}]}, {"embedding": 0})
    return [_base.out(d) for d in rows.sort("at", -1)]


def name_currency(currency: str) -> None:
    """Every expense whose amount names no currency is in ``currency``: said on the row, so it is still
    known once he counts in another."""
    coll = _base.coll(_base.ENTRIES)
    # بلا سقف: every one of them, once, when he changes his currency for the first time.
    rows = coll.find({"kind": "expense", "data.amount": {"$type": "number"}, "data.currency": {"$in": [None, ""]}},
                     {"data": 1}) if coll is not None else []
    for row in list(rows):
        revalue(row["_id"], row["data"], {"currency": currency}, ("currency",))


def revalue(entry_id: str, old: Mapping[str, Any], new: Mapping[str, Any], fields: Iterable[str]) -> bool:
    """``fields`` of an expense's data from ``old`` to ``new``, only while they are still ``old``'s:
    what he changed meanwhile stands. Its other fields are not touched, and undo does not list it."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None:
        return False
    fields = tuple(fields)
    still = {"_id": entry_id, **{f"data.{k}": old.get(k) for k in fields}}
    change = {"$set": {f"data.{k}": new[k] for k in fields if k in new}}
    gone = {f"data.{k}": "" for k in fields if k not in new}
    if gone:
        change["$unset"] = gone
    return _base.write("updated", _base.ENTRIES, entry_id, coll,
                       lambda s: coll.update_one(still, change, session=s), journal=False).matched_count > 0


def each_in_range(kind: str, *, since: Optional[datetime] = None,
                  until: Optional[datetime] = None) -> Iterator[Dict[str, Any]]:
    """Every entry of a kind in the range, newest first, with no row cap: for totals that
    must cover the whole period (a capped read summed only the part that fit)."""
    coll = _base.coll(_base.ENTRIES)
    if coll is None:
        return
    query: Dict[str, Any] = {"kind": kind}
    rng = _base.range_filter(since, until)
    if rng:
        query["at"] = rng
    for d in coll.find(query, {"embedding": 0}).sort("at", -1):
        yield _base.out(d)


def in_currency(data: Mapping[str, Any], currency: str) -> bool:
    """Whether an expense's amount may be added to a sum in ``currency``: it is in it, or it names
    none (one from before a currency was asked for)."""
    return not currency or data.get("currency") in (None, "", currency)


def stats(*, now: Optional[datetime] = None, currency: str = "") -> Dict[str, Any]:
    """This month's spending in the user's zone, in all and per category, in ``currency``: an
    expense not in it (its value is on the way) is left out."""
    from app.utils.time import USER_TZ

    local_now = (now or _base.now()).astimezone(USER_TZ)
    month_start = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    out: Dict[str, Any] = {"spent": 0.0, "by_category": {}}
    coll = _base.coll(_base.ENTRIES)
    if coll is None:
        return out
    rows = coll.find({"kind": "expense", "at": {"$gte": month_start}},
                     {"_id": 0, "at": 1, "data.amount": 1, "data.category": 1, "data.currency": 1})
    for row in rows:
        at = row.get("at")
        if not isinstance(at, datetime):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)  # Mongo hands back naive UTC
        if at.astimezone(USER_TZ) < month_start:
            continue
        amount = (row.get("data") or {}).get("amount")
        if isinstance(amount, (int, float)) and in_currency(row["data"], currency):
            out["spent"] += float(amount)
            category = str((row.get("data") or {}).get("category") or "other")
            out["by_category"][category] = out["by_category"].get(category, 0.0) + float(amount)
    return out
