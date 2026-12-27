"""His skills notebook: pages of instructions Sandy wrote and he approved, each change a version.

A skill is words only: when it is used, its steps (each may name a tool), the known pitfalls
and how to check it worked. It adds no tool, widens no list of tools and skips no question:
every guard stays the guard (`brain/tools_skills.py` reads its steps against the tools offered
where it is opened).

`sandy_skills`, one row per skill under its user (`scoped`):

  {_id, name, name_key, description, status (draft | active | paused), current, lang, tools,
   successes, trial, activated_by (yes | auto | screen), created_at, updated_at, last_used_at}

`sandy_skill_versions`, one row per version, never changed once written, `_id` "<skill>:<n>":

  {skill_id, version, when_to_use, steps [{text, tool?}], pitfalls, check, tools, description,
   author (sandy | screen), reason (new | edit | restore), restored_from, at}

The long words (when to use, the steps' text, the pitfalls, the check) are sealed with the
memory key; the name and the short description are not: they go in the prompt and the list.
A version's number comes from `$inc` on the skill's row, so two writers never share one, and
its fixed `_id` keeps the same write twice one version. At most `MAX_VERSIONS` are kept: the
oldest goes, never the current one. Every change of his (saved, new words, back to a version,
turned on, paused, deleted) is kept for undo (`blocks.changes`, `_kept`): «تراجعي» or the app's
undo puts the skill and its versions back as they were. Turning on by itself after two
clean trials is his account's own permission (`sandy_users.skills_auto`), set from the Skills
screen only (`set_auto` refuses while a tool runs). Erased with the account and with a reset.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.blocks._base import new_id, noted
from app.brain.matching import match_key
from app.db import get_db
from app.utils.ltm_crypto import decrypt_field, encrypt_field
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

COLLECTION = "sandy_skills"
VERSIONS = "sandy_skill_versions"
SWITCH = "skills"

DRAFT, ACTIVE, PAUSED = "draft", "active", "paused"
STATUSES = (DRAFT, ACTIVE, PAUSED)
MAX_SKILLS = 100
MAX_VERSIONS = 30
MAX_NAME = 50
MAX_DESCRIPTION = 80
MAX_STEPS = 15
MAX_STEP = 300
MAX_PITFALLS = 15
MAX_WORDS = 600              # when to use, a pitfall, the check
# Clean trials of a draft's current version before it turns on by itself (when he allows it).
TRIALS_TO_ACTIVATE = 2
# What, said right after a trial, means it went wrong (`brain/tools_skills.before_turn`).
CORRECTION = ("مش هيك", "مو هيك", "غلط", "مش صح", "مش هاد", "مش هذا", "not like that",
              "wrong", "that's not it", "thats not it", "that is not it", "not right")


class SkillError(ValueError):
    """Why a skill was not written: ``code`` names the phrase that says it (`skill_<code>`)."""

    def __init__(self, code: str, **slots: Any):
        super().__init__(code)
        self.code = code
        self.slots = slots

    def phrase(self) -> str:
        """The phrase that says it: what is missing or too long by its own name (`lang_small`)."""
        field = self.slots.get("field")
        if self.code == "empty":
            return f"skill_needs_{field}" if field in ("name", "description", "steps") else "skill_not_saved"
        if self.code == "too_long" and "most" in self.slots:
            return f"skill_long_{field}"
        return f"skill_{self.code}"


def init_skill_store(mongo_db) -> None:
    if mongo_db is None:
        return
    for name, keys, extra in ((COLLECTION, [("user_id", 1), ("name_key", 1)], {"unique": True}),
                              (VERSIONS, [("user_id", 1), ("skill_id", 1), ("version", -1)], {})):
        try:
            mongo_db[name].create_index(keys, background=True, **extra)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[skills] index %s skipped: %s", keys, exc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _skills():
    return scoped(get_db(), COLLECTION, bump=False)


def _versions():
    return scoped(get_db(), VERSIONS, bump=False)


def _raw(coll, row_id: str) -> Optional[Dict[str, Any]]:
    """A row as it is kept, for undo to put back."""
    return coll.find_one({"_id": row_id}, {"user_id": 0}) if coll is not None else None


def _kept(op: str, name: str, row_id: str, before: Optional[Dict[str, Any]], label: str) -> None:
    """The write, kept so «تراجعي» and the app's undo take it back (`blocks.changes`)."""
    noted(op, name, row_id, before=before, text=label)


def _changed() -> None:
    """His phones reload the Skills screen (`schedule_sync`)."""
    from app.services import schedule_sync
    schedule_sync.changed("skill")


# ── what a skill holds ─────────────────────────────────────────────────────

def _text(value: Any, most: int, field: str, *, needed: bool = False) -> str:
    text = " ".join(str(value or "").split())
    if needed and not text:
        raise SkillError("empty", field=field)
    if len(text) > most:
        raise SkillError("too_long", field=field, **({"most": most} if field in ("name", "description") else {}))
    return text


def clean(fields: Dict[str, Any]) -> Dict[str, Any]:
    """The skill's words, checked: SkillError (`empty`, `too_long`) when they cannot be kept."""
    steps = []
    raw = fields.get("steps") or []
    if not isinstance(raw, list) or not raw:
        raise SkillError("empty", field="steps")
    if len(raw) > MAX_STEPS:
        raise SkillError("too_long", field="steps", most=MAX_STEPS)
    for step in raw:
        step = step if isinstance(step, dict) else {"text": step}
        kept = {"text": _text(step.get("text"), MAX_STEP, "steps", needed=True)}
        tool = str(step.get("tool") or "").strip()
        if tool:
            kept["tool"] = tool
        steps.append(kept)
    pitfalls = fields.get("pitfalls") or []
    pitfalls = [pitfalls] if isinstance(pitfalls, str) else list(pitfalls) if isinstance(pitfalls, (list, tuple)) else [pitfalls]
    if len(pitfalls) > MAX_PITFALLS:
        raise SkillError("too_long", field="pitfalls")
    return {
        "name": _text(fields.get("name"), MAX_NAME, "name", needed=True),
        "description": _text(fields.get("description"), MAX_DESCRIPTION, "description", needed=True),
        "when_to_use": _text(fields.get("when_to_use"), MAX_WORDS, "when_to_use"),
        "steps": steps,
        "pitfalls": [p for p in (_text(p, MAX_WORDS, "pitfalls") for p in pitfalls) if p],
        "check": _text(fields.get("check"), MAX_WORDS, "check"),
        "tools": list(dict.fromkeys(s["tool"] for s in steps if s.get("tool"))),
    }


_WORDS = ("when_to_use", "check")


def _sealed(words: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(words)
    for k in _WORDS:
        out[k] = encrypt_field(out.get(k) or "")
    out["steps"] = [{**s, "text": encrypt_field(s["text"])} for s in out.get("steps") or []]
    out["pitfalls"] = [encrypt_field(p) for p in out.get("pitfalls") or []]
    return out


def _opened(row: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in row.items() if k != "user_id"}
    for k in _WORDS:
        out[k] = decrypt_field(out.get(k) or "")
    out["steps"] = [{**s, "text": decrypt_field(s.get("text") or "")} for s in out.get("steps") or []]
    out["pitfalls"] = [decrypt_field(p) for p in out.get("pitfalls") or []]
    return out


_CONTENT = ("when_to_use", "steps", "pitfalls", "check", "description")


def _same(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return all(a.get(k) == b.get(k) for k in _CONTENT)


# ── reading ────────────────────────────────────────────────────────────────

def all_skills() -> List[Dict[str, Any]]:
    """Every skill of his, newest first."""
    coll = _skills()
    if coll is None:
        return []
    try:
        return [{k: v for k, v in r.items() if k != "user_id"}
                for r in coll.find({}).sort("created_at", -1).limit(MAX_SKILLS)]
    except PyMongoError:
        logger.warning("[skills] could not read the skills", exc_info=True)
        return []


def get(skill_id: str) -> Optional[Dict[str, Any]]:
    coll = _skills()
    if coll is None or not skill_id:
        return None
    row = coll.find_one({"_id": str(skill_id)})
    return {k: v for k, v in row.items() if k != "user_id"} if row else None


def by_key(key: str) -> Optional[Dict[str, Any]]:
    """The skill whose name reads as ``key`` (`matching.match_key`)."""
    coll = _skills()
    if coll is None or not key:
        return None
    row = coll.find_one({"name_key": key})
    return {k: v for k, v in row.items() if k != "user_id"} if row else None


def version(skill_id: str, n: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Version ``n`` of the skill (its newest kept one with none), opened; None when it is gone.
    The newest kept, not the `current` number: a writer takes its number before its words are
    in, so another reading then would find nothing."""
    coll = _versions()
    if coll is None:
        return None
    if n is None:
        row = next(iter(coll.find({"skill_id": str(skill_id)}).sort("version", -1).limit(1)), None)
    else:
        row = coll.find_one({"_id": f"{skill_id}:{int(n)}"})
    return _opened(row) if row else None


def versions(skill_id: str) -> List[Dict[str, Any]]:
    """What versions are kept, newest first: number, when, by whom, why."""
    coll = _versions()
    if coll is None:
        return []
    return [{"version": r["version"], "at": r.get("at"), "author": r.get("author"),
             "reason": r.get("reason"), "restored_from": r.get("restored_from")}
            for r in coll.find({"skill_id": str(skill_id)}).sort("version", -1).limit(MAX_VERSIONS)]


def in_prompt(limit: int, when: int = 0) -> List[Dict[str, Any]]:
    """The active skills, the most recently used first, at most ``limit``. The first ``when`` of
    them also carry their current version's `when_to_use`, opened: the model matches a request by
    it, and a name and a short description alone miss a request put in other words."""
    coll = _skills()
    if coll is None:
        return []
    rows = list(coll.find({"status": ACTIVE}, {"name": 1, "description": 1, "last_used_at": 1,
                                               "created_at": 1, "current": 1}).limit(MAX_SKILLS))
    rows.sort(key=lambda r: (_stamp(r.get("last_used_at")), _stamp(r.get("created_at"))), reverse=True)
    rows = rows[:limit]
    if when > 0:
        _add_when(rows[:when])
    return rows


def _add_when(rows: List[Dict[str, Any]]) -> None:
    """Each row's `when_to_use` from its current version, in one read. A row whose version is not
    in yet (a writer took the number first) or cannot be opened goes without it."""
    kept = _versions()
    ids = [f"{r['_id']}:{int(r['current'])}" for r in rows if r.get("current")]
    if kept is None or not ids:
        return
    try:
        found = {v["skill_id"]: v for v in kept.find({"_id": {"$in": ids}},
                                                     {"skill_id": 1, "when_to_use": 1}).limit(len(ids))}
    except PyMongoError:
        logger.warning("[skills] could not read when to use", exc_info=True)
        return
    for r in rows:
        v = found.get(str(r["_id"]))
        if v and v.get("when_to_use"):
            r["when_to_use"] = decrypt_field(v["when_to_use"])


def _stamp(value: Any) -> float:
    if not isinstance(value, datetime):
        return 0.0
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


# ── writing ────────────────────────────────────────────────────────────────

def _write_version(skill_id: str, words: Dict[str, Any], *, author: str, reason: str,
                   restored_from: Optional[int] = None) -> int:
    """A new version of the skill, made its current one: its number. Two writers at once take
    two numbers (`$inc`); SkillError(`not_saved`) when it could not be kept."""
    skills, kept = _skills(), _versions()
    if skills is None or kept is None:
        raise SkillError("not_saved")
    before = _raw(skills, skill_id)
    row = skills.find_one_and_update({"_id": skill_id}, {"$inc": {"current": 1}},
                                     return_document=ReturnDocument.AFTER)
    if row is None:
        raise SkillError("not_saved")
    n = int(row["current"])
    try:
        kept.insert_one({"_id": f"{skill_id}:{n}", "skill_id": skill_id, "version": n,
                         **_sealed({k: words[k] for k in (*_CONTENT, "tools")}),
                         "author": author, "reason": reason, "restored_from": restored_from,
                         "at": _now()})
    except PyMongoError:
        logger.warning("[skills] version %s of %s not kept", n, skill_id, exc_info=True)
        skills.update_one({"_id": skill_id, "current": n}, {"$inc": {"current": -1}})
        raise SkillError("not_saved") from None
    skills.update_one({"_id": skill_id}, {"$set": {
        "description": words["description"], "tools": words["tools"], "successes": 0,
        "trial": None, "updated_at": _now()}})
    _kept("updated", COLLECTION, skill_id, before, row["name"])
    _kept("created", VERSIONS, f"{skill_id}:{n}", None, row["name"])
    _prune(skill_id, n, row["name"])
    return n


def _prune(skill_id: str, current: int, name: str) -> None:
    """At most `MAX_VERSIONS` kept: the oldest go, never the current one."""
    kept = _versions()
    numbers = [r["version"] for r in kept.find({"skill_id": skill_id}, {"version": 1}).limit(MAX_VERSIONS * 2)]
    extra = sorted(n for n in numbers if n != current)[:max(len(numbers) - MAX_VERSIONS, 0)]
    for n in extra:
        vid = f"{skill_id}:{n}"
        before = _raw(kept, vid)
        if kept.delete_one({"_id": vid}).deleted_count:
            _kept("deleted", VERSIONS, vid, before, name)


def add(fields: Dict[str, Any], *, activate: bool, lang: str, author: str = "sandy") -> str:
    """A new skill, its first version written as a draft, turned on at once unless he asked for
    a draft: its id. The same skill twice is the one already there."""
    words = clean(fields)
    coll = _skills()
    if coll is None:
        raise SkillError("not_saved")
    key = match_key(words["name"])
    there = by_key(key)
    if there is not None:
        if _same(version(there["_id"]) or {}, words):
            return there["_id"]
        raise SkillError("exists", name=there["name"])
    if coll.count_documents({}) >= MAX_SKILLS:
        raise SkillError("limit")
    sid = new_id()
    now = _now()
    try:
        coll.insert_one({"_id": sid, "name": words["name"], "name_key": key,
                         "description": words["description"], "status": DRAFT, "current": 0,
                         "lang": lang, "tools": words["tools"], "successes": 0, "trial": None,
                         "activated_by": None, "created_at": now, "updated_at": now,
                         "last_used_at": None})
    except DuplicateKeyError:
        return add(fields, activate=activate, lang=lang, author=author)
    try:
        _write_version(sid, words, author=author, reason="new")
    except SkillError:
        coll.delete_one({"_id": sid})
        raise
    _kept("created", COLLECTION, sid, None, words["name"])
    if activate:
        set_status(sid, ACTIVE, by="yes")
    _changed()
    return sid


def edit(skill_id: str, fields: Dict[str, Any]) -> int:
    """New words for the skill: a new version, made current; its status stays."""
    old = version(skill_id) or {}
    skill = get(skill_id)
    if not skill:
        raise SkillError("not_found")
    words = clean({**old, "name": skill["name"], **{k: v for k, v in fields.items() if v is not None}})
    renamed = words["name"] != skill["name"]
    if renamed:
        _rename(skill_id, words["name"])
    if _same(old, words):
        if renamed:
            _changed()
        return int(skill.get("current") or 0)
    n = _write_version(skill_id, words, author="sandy", reason="edit")
    _changed()
    return n


def _rename(skill_id: str, name: str) -> None:
    key = match_key(name)
    there = by_key(key)
    if there is not None and there["_id"] != skill_id:
        raise SkillError("exists", name=there["name"])
    coll = _skills()
    before = _raw(coll, skill_id)
    coll.update_one({"_id": skill_id}, {"$set": {"name": name, "name_key": key}})
    _kept("updated", COLLECTION, skill_id, before, name)


def restore(skill_id: str, to: Optional[int] = None) -> Dict[str, int]:
    """A new version copied from version ``to`` (the one before the current with none):
    {version, restored_from}. SkillError `no_older`, `is_current`, `no_version` (past the current)
    or `version_gone` (with the oldest kept)."""
    skill = get(skill_id)
    if not skill:
        raise SkillError("not_found")
    current = int(skill.get("current") or 0)
    to = current - 1 if to is None else int(to)
    if to < 1:
        raise SkillError("no_older")
    if to > current:
        raise SkillError("no_version", v=to, current=current)
    if to == current:
        raise SkillError("is_current", v=current)
    old = version(skill_id, to)
    if old is None:
        kept = [v["version"] for v in versions(skill_id)]
        raise SkillError("version_gone", v=to, oldest=min(kept) if kept else current)
    n = _write_version(skill_id, {**old, "tools": old.get("tools") or []}, author="sandy",
                       reason="restore", restored_from=to)
    _changed()
    return {"version": n, "restored_from": to}


def set_status(skill_id: str, status: str, *, by: Optional[str] = None) -> bool:
    """Paused, running again, or turned on (``by``: yes | screen | auto, kept as how)."""
    if status not in STATUSES:
        raise ValueError(f"status is one of {STATUSES}")
    coll = _skills()
    if coll is None:
        return False
    put: Dict[str, Any] = {"status": status, "updated_at": _now()}
    if status == ACTIVE and by:
        put["activated_by"] = by
    before = _raw(coll, str(skill_id))
    done = coll.update_one({"_id": str(skill_id)}, {"$set": put}).matched_count == 1
    if done:
        _kept("updated", COLLECTION, str(skill_id), before, (before or {}).get("name", ""))
        _changed()
    return done


def activate(skill_id: str, *, via: str = "yes") -> bool:
    """A draft turned on, by his words (`via` yes) or his button (`via` screen)."""
    return set_status(skill_id, ACTIVE, by=via)


def remove(skill_id: str) -> bool:
    """The skill and every version of it, kept for undo as they were."""
    coll, kept = _skills(), _versions()
    if coll is None or kept is None:
        return False
    before = _raw(coll, str(skill_id))
    if before is None:
        return False
    olds = list(kept.find({"skill_id": str(skill_id)}, {"user_id": 0}).limit(MAX_VERSIONS * 2))
    kept.delete_many({"skill_id": str(skill_id)})
    for v in olds:
        _kept("deleted", VERSIONS, v["_id"], v, before.get("name", ""))
    gone = coll.delete_one({"_id": str(skill_id)}).deleted_count == 1
    if gone:
        _kept("deleted", COLLECTION, str(skill_id), before, before.get("name", ""))
        _changed()
    return gone


def used(skill_id: str) -> None:
    coll = _skills()
    if coll is not None:
        coll.update_one({"_id": str(skill_id)}, {"$set": {"last_used_at": _now()}})


# ── trials, and turning on by itself ─────────────────────────────────────────

def auto_allowed(user_id: str) -> bool:
    from app.features import users_store
    return users_store.skills_auto(str(user_id or ""))


def set_auto(user_id: str, on: bool) -> bool:
    """His permission for a draft to turn on by itself after two clean trials. Only from his own
    signed-in session (the Skills screen): refused while any tool runs, so no tool, call or task
    ever gives it."""
    from app.brain.ctx import IN_TOOL
    from app.utils.user_profiles import current_user_id
    if IN_TOOL.get():
        raise PermissionError("the permission is never changed while a tool runs")
    if not user_id or str(user_id) != (current_user_id() or ""):
        raise PermissionError("the permission is changed only from his own session")
    from app.features import users_store
    return users_store.set_skills_auto(str(user_id), on)


def start_trial(skill_id: str, *, turn_id: str, thread_id: str, version_n: int) -> None:
    coll = _skills()
    if coll is not None:
        coll.update_one({"_id": str(skill_id), "status": DRAFT}, {"$set": {"trial": {
            "turn_id": turn_id, "thread_id": thread_id, "version": int(version_n), "at": _now()}}})


def trials_in(thread_id: str) -> List[Dict[str, Any]]:
    """The drafts whose trial waits for the next message of this conversation."""
    coll = _skills()
    if coll is None or not thread_id:
        return []
    return list(coll.find({"trial.thread_id": str(thread_id), "status": DRAFT}).limit(MAX_SKILLS))


def settle_trial(skill: Dict[str, Any], *, corrected: bool, user_id: str) -> bool:
    """The trial counted, failed or clean: True when it turned the draft on by itself."""
    coll = _skills()
    if coll is None:
        return False
    trial = skill.get("trial") or {}
    if corrected or trial.get("version") != skill.get("current"):
        coll.update_one({"_id": skill["_id"]}, {"$set": {"trial": None, "successes": 0}})
        return False
    row = coll.find_one_and_update({"_id": skill["_id"]}, {"$set": {"trial": None},
                                                           "$inc": {"successes": 1}},
                                   return_document=ReturnDocument.AFTER)
    if row and row.get("successes", 0) >= TRIALS_TO_ACTIVATE and auto_allowed(user_id):
        return set_status(skill["_id"], ACTIVE, by="auto")
    _changed()
    return False
