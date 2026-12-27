"""The people he talks about (phase nine, `ARCHITECTURE_MAP.md` §2.4e): who each is to him, what
they do, a few notes, and the last thing said of them.

``sandy_people`` rows, scoped to his account: {name (sealed), key (`matching.match_key` of the
name, plain, for the code's lookup), aka [keys], relation, work (sealed), notes [≤ `MAX_NOTES`,
sealed], last {at, about (sealed), via}, mentions, created_at, updated_at}. «أحمد» and «احمد» are
one key. At most `MAX_PEOPLE`.

Every write is kept for «تراجعي» (`blocks._base.noted`, the row as it was, under its key, never
its sealed name). Behind the ``people`` switch.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.blocks._base import new_id, noted
from app.brain.matching import match_key
from app.db import get_db
from app.utils import flags
from app.utils.one_at_a_time import one_at_a_time
from app.utils.tenant_db import scoped
from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

SWITCH = "people"
COLLECTION = "sandy_people"
MAX_PEOPLE = 300
MAX_NOTES = 10
FIELD_CHARS = 120
NOTE_CHARS = 200
# The names a call carries (the details are `person_recall`'s).
CALL_NAMES = 50
# In place of a person's id: someone new, by a name he already has.
ANOTHER = "another"


class Refused(ValueError):
    """``code`` names why (`lang` phrase «person_<code>»)."""

    def __init__(self, code: str, **slots: Any):
        super().__init__(code)
        self.code, self.slots = code, slots


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def init_people_store(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index([("user_id", 1), ("key", 1)], background=True)
        mongo_db[COLLECTION].create_index([("user_id", 1), ("aka", 1)], background=True)
    except PyMongoError as exc:
        logger.warning("[people] index skipped: %s", exc)


def _coll():
    return scoped(get_db(), COLLECTION)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _seal(value: str) -> str:
    from app.utils.ltm_crypto import encrypt_field
    return encrypt_field(value) if value else ""


def _open(value: Any) -> str:
    from app.utils.ltm_crypto import decrypt_field
    return decrypt_field(value) if isinstance(value, str) and value else ""


def _distinct(notes: List[str]) -> List[str]:
    """Each note once («عيد ميلاده ٣ أيار» said three times is one note), the first kept in its
    place; a note the same but for spelling or spaces is the same note."""
    seen, out = set(), []
    for n in notes:
        key = match_key(n) or n
        if n and key not in seen:
            seen.add(key)
            out.append(n)
    return out


def opened(row: Dict[str, Any]) -> Dict[str, Any]:
    """A row with its words opened, as he and she read it."""
    last = row.get("last") or {}
    return {"id": row["_id"], "name": _open(row.get("name")), "key": row.get("key") or "",
            "relation": _open(row.get("relation")), "work": _open(row.get("work")),
            "notes": _distinct([_open(n) for n in row.get("notes") or []]),
            "last": {"at": last.get("at"), "about": _open(last.get("about")), "via": last.get("via") or ""}
            if last else None,
            "mentions": int(row.get("mentions") or 0),
            "created_at": row.get("created_at"), "updated_at": row.get("updated_at")}


def _clean(value: Any, cap: int, part: str) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > cap:
        raise Refused("too_long", part=text[:24])
    return text


def find(name: str) -> List[Dict[str, Any]]:
    """Everyone he knows by this name (or another name of theirs), opened."""
    key = match_key(name)
    coll = _coll()
    if not key or coll is None:
        return []
    return [opened(r) for r in coll.find({"$or": [{"key": key}, {"aka": key}]}).limit(10)]


def get(person_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    row = coll.find_one({"_id": str(person_id)}) if coll is not None else None
    return opened(row) if row else None


def listed(limit: int = MAX_PEOPLE) -> List[Dict[str, Any]]:
    """Everyone, the most talked about first."""
    coll = _coll()
    if coll is None:
        return []
    return [opened(r) for r in coll.find({}).sort([("mentions", -1), ("updated_at", -1)]).limit(limit)]


def _raw(person_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    return coll.find_one({"_id": str(person_id)}, {"user_id": 0}) if coll is not None else None


def _another(found: List[Dict[str, Any]], relation: str) -> bool:
    """Whether ``relation`` is of someone else than everyone ``found`` by this name («جاره» beside
    «زميله»); the same one told another way («أخوي»، «أخوه») or with more is not."""
    def bare(value: str) -> str:
        return " ".join(re.sub(r"(?<=\w{2})(?:ها|ي|ه|ك)$", "", w) for w in match_key(value).split())

    new = bare(relation)
    return bool(new and found) and all(bare(p["relation"]) and new not in bare(p["relation"])
                                       and bare(p["relation"]) not in new for p in found)


def note(name: str, **what: Any) -> Dict[str, Any]:
    """`_note`, a name at a time: the same new one sent twice at once is one person."""
    with one_at_a_time(current_user_id() or "", COLLECTION, match_key(name)):
        return _note(name, **what)


def _note(name: str, *, relation: str = "", work: str = "", note_text: str = "", about: str = "",
         via: str = "chat", person_id: str = "") -> Dict[str, Any]:
    """Who ``name`` is, saved or brought up to date: the row, opened. ``person_id`` is the one
    he chose of two with this name, or ``ANOTHER`` for one more by it. Raises Refused: empty,
    too_long, full, ambiguous and another (with the candidates)."""
    name = _clean(name, FIELD_CHARS, "name")
    if not match_key(name):
        raise Refused("empty")
    relation, work = _clean(relation, FIELD_CHARS, "relation"), _clean(work, FIELD_CHARS, "work")
    note_text, about = _clean(note_text, NOTE_CHARS, "note"), _clean(about, NOTE_CHARS, "about")
    coll = _coll()
    if coll is None:
        raise Refused("busy")
    if person_id == ANOTHER:
        found = []
    elif person_id:
        found = [p for p in [get(person_id)] if p]
    else:
        found = find(name)
        if _another(found, relation):
            raise Refused("another", candidates=found)
    if len(found) > 1:
        raise Refused("ambiguous", candidates=found)
    now = _now()
    if not found:
        if coll.count_documents({}) >= MAX_PEOPLE:
            raise Refused("full")
        row = {"_id": new_id(), "name": _seal(name), "key": match_key(name), "aka": [],
               "relation": _seal(relation), "work": _seal(work),
               "notes": [_seal(note_text)] if note_text else [],
               "last": {"at": now, "about": _seal(about), "via": via} if about else None,
               "mentions": 1, "created_at": now, "updated_at": now}
        coll.insert_one(row)
        noted("created", COLLECTION, row["_id"], text=row["key"])
        return opened(row)
    pid = found[0]["id"]
    before = _raw(pid)
    change: Dict[str, Any] = {"updated_at": now}
    if relation:
        change["relation"] = _seal(relation)
    if work:
        change["work"] = _seal(work)
    if about:
        change["last"] = {"at": now, "about": _seal(about), "via": via}
    update: Dict[str, Any] = {"$set": change, "$inc": {"mentions": 1}}
    have = _distinct([_open(n) for n in (before or {}).get("notes") or []])
    if note_text and match_key(note_text) not in {match_key(n) for n in have}:
        # Sealed words differ each time, so the same note is told apart opened, not by $addToSet.
        change["notes"] = [_seal(n) for n in (have + [note_text])[-MAX_NOTES:]]
    if match_key(name) != (before or {}).get("key"):
        update["$addToSet"] = {"aka": match_key(name)}
    coll.update_one({"_id": pid}, update)
    noted("updated", COLLECTION, pid, before=before, text=(before or {}).get("key", ""))
    return get(pid)


def edit(person_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """From his People screen: name, relation, work, notes replaced as given; None when not his."""
    before = _raw(person_id)
    coll = _coll()
    if before is None or coll is None:
        return None
    change: Dict[str, Any] = {"updated_at": _now()}
    if "name" in fields:
        name = _clean(fields["name"], FIELD_CHARS, "name")
        if not match_key(name):
            raise Refused("empty")
        change.update(name=_seal(name), key=match_key(name))
    for part in ("relation", "work"):
        if part in fields:
            change[part] = _seal(_clean(fields[part], FIELD_CHARS, part))
    if "notes" in fields:
        notes = [_clean(n, NOTE_CHARS, "note") for n in list(fields["notes"] or [])]
        change["notes"] = [_seal(n) for n in _distinct(notes)[:MAX_NOTES]]
    coll.update_one({"_id": str(person_id)}, {"$set": change})
    noted("updated", COLLECTION, str(person_id), before=before, text=before.get("key", ""))
    return get(person_id)


def forget(person_id: str) -> bool:
    """Gone at once, kept seven days for «تراجعي»."""
    before = _raw(person_id)
    coll = _coll()
    gone = bool(before and coll is not None and coll.delete_one({"_id": str(person_id)}).deleted_count)
    if gone:
        noted("deleted", COLLECTION, str(person_id), before=before, text=before.get("key", ""))
    return gone


_WORD = re.compile(r"[\wً-ْٰـ]+")
# «لمحمود»، «وأحمد»: a letter written onto the name.
_JOINED = re.compile(r"^[ولبفعك](?=\w{3})")


def mentioned(message: str, limit: int = 3) -> List[Dict[str, Any]]:
    """The people this message names (one to three words, by key), at most ``limit``; nothing is
    read when it names no one he knows."""
    words = [w for w in map(match_key, _WORD.findall(message or "")) if w]
    said = {" ".join(words[i:i + n]) for n in (1, 2, 3) for i in range(len(words))}
    keys = said | {match_key(_JOINED.sub("", w)) for w in said if _JOINED.match(w)} - {""}
    coll = _coll()
    if not keys or coll is None:
        return []
    rows = coll.find({"$or": [{"key": {"$in": list(keys)}}, {"aka": {"$in": list(keys)}}]}).limit(limit)
    return [opened(r) for r in rows]


def names(limit: int = CALL_NAMES) -> List[str]:
    """The names he talks about most, for a call."""
    coll = _coll()
    if coll is None:
        return []
    return [_open(r.get("name")) for r in coll.find({}, {"name": 1}).sort("mentions", -1).limit(limit)]
