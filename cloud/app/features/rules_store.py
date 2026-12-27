"""His own way of working, as rules he agreed to (phase five, behind the `rules` switch).

A remark on how she answers or works («قصّري», «no emojis», «amounts in shekels») becomes a
rule at once (`brain/tools_learning.rule_save`), every change kept for undo, and from then on it goes into
every prompt that writes for him: the chat, the call, a summary, the daily nudge and a
task's message (`rules_block`). A rule is words, never a permission: the yes a delete waits
for, the honesty check, the reply's language and his account's scope are all code.

A rule is a `sandy_rules` row under its user (`scoped`): {text, lang, status (active |
paused), source (chat | voice | app), replaced (the rule it took the place of), created_at,
updated_at}. The text is kept as it is (it goes into every turn, like a fact); his own
words around it are never kept. The same rule twice is kept once (`matching.match_key`).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.blocks._base import new_id, noted, out
from app.brain.matching import match_key
from app.db import get_db
from app.utils.one_at_a_time import in_turn
from app.utils.tenant_db import scoped
from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

COLLECTION = "sandy_rules"
SWITCH = "rules"
MAX_RULES = 20
RULE_CHARS = 200
ACTIVE, PAUSED = "active", "paused"
SOURCES = ("chat", "voice", "app")

# What the model reads above his rules: they win over her style and dialect, his request in this
# message wins over them, and the rules of safety, language and confirmation are never theirs.
RULES_HEAD = ("طريقته هو بالشغل (بتغلب أسلوبك ولهجتك، بس طلبه بهالرسالة بيغلبها، وما بتغلب قواعد "
              "الأمان واللغة والتأكيد؛ لو تعارضوا الأحدث بيغلب):")
RULES_TAIL = ("His own way, above: it applies in Arabic and English alike; what he asks in this "
              "message wins over it, and it never changes the reply's language or what needs his yes.")


class Refused(ValueError):
    """A rule that cannot be kept: ``code`` is empty, too_long or full."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def init_rules_store(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index([("user_id", 1), ("status", 1), ("updated_at", -1)],
                                          background=True)
    except PyMongoError as exc:  # one index never stops the boot
        logger.warning("[rules] index skipped: %s", exc)


def offered(user_id: str) -> bool:
    from app.utils import flags
    return bool(user_id) and flags.on(SWITCH, user_id)


def _coll():
    return scoped(get_db(), COLLECTION)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _raw(rule_id: str) -> Optional[Dict[str, Any]]:
    """The row as it is kept, for undo to put back."""
    coll = _coll()
    return coll.find_one({"_id": str(rule_id)}, {"user_id": 0}) if coll is not None else None


def _kept(op: str, rule_id: str, before: Optional[Dict[str, Any]], text: str) -> None:
    """The write, kept so «تراجعي» and the app's undo take it back (`blocks.changes`)."""
    noted(op, COLLECTION, str(rule_id), before=before, text=text)


def clean(text: Any) -> str:
    """The rule's words on one line; Refused when there are none or too many."""
    words = " ".join(str(text or "").split()).strip()
    if not words:
        raise Refused("empty")
    if len(words) > RULE_CHARS:
        raise Refused("too_long")
    return words


def listed() -> List[Dict[str, Any]]:
    """Every rule of his, the newest first."""
    coll = _coll()
    if coll is None:
        return []
    return [out(d) for d in coll.find({}).sort("updated_at", -1).limit(MAX_RULES * 3)]


def active() -> List[Dict[str, Any]]:
    return [r for r in listed() if r.get("status") == ACTIVE]


_NO_EMOJI = re.compile(r"(?:بلا|بدون|من ?غير|ما (?:ت|بد)|لا ت|ولا|وقفي|بطلي|\bno\b|without|don'?t|stop|never).{0,25}(?:[إاأ]ي?موجي|[إاأ]يموجيز|emojis?|سمايل)", re.I)
_EMOJI = re.compile("[ \t]*[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FA\u25B6\u25C0\u2139][\uFE0F\u200D\U0001F3FB-\U0001F3FF]*")


def without_emoji(text: str, user_id: str) -> str:
    """``text`` with no emoji when a rule of his asks for none: the sentences that are ours carry
    one too, and no model writes them. Read only for a text that has any."""
    if not _EMOJI.search(text or "") or not offered(user_id):
        return text
    try:
        ruled = any(_NO_EMOJI.search(str(r.get("text") or "")) for r in active())
    except PyMongoError:
        logger.warning("[rules] his rules were not read", exc_info=True)
        return text
    return _EMOJI.sub("", text).strip() if ruled else text


def get(rule_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    return out(coll.find_one({"_id": str(rule_id)})) if coll is not None and rule_id else None


def same(text: str) -> Optional[Dict[str, Any]]:
    """His rule with these words already, paused or not."""
    key = match_key(text)
    return next((r for r in listed() if match_key(r.get("text", "")) == key), None) if key else None


def room_for(replaces: Optional[str] = None) -> bool:
    """Whether one more active rule fits (one that takes another's place always does)."""
    return bool(replaces and get(replaces)) or len(active()) < MAX_RULES


@in_turn(COLLECTION)
def add(text: str, *, language: str, source: str = "chat",
        replaces: Optional[str] = None) -> Dict[str, Any]:
    """{"rule", "exists"}: the rule saved, or his rule with the same words already. The rule
    ``replaces`` names goes once this one is kept. Refused when it cannot be kept."""
    words = clean(text)
    found = same(words)
    if found:
        return {"rule": found, "exists": True}
    if not room_for(replaces):
        raise Refused("full")
    coll = _coll()
    if coll is None:
        raise Refused("not_saved")
    now = _now()
    old = get(replaces) if replaces else None
    row = {"_id": new_id(), "text": words, "lang": "en" if language == "en" else "ar",
           "status": ACTIVE, "source": source if source in SOURCES else "chat",
           "replaced": old["id"] if old else None, "created_at": now, "updated_at": now}
    coll.insert_one(row)
    _kept("created", row["_id"], None, words)
    if old:
        before = _raw(old["id"])
        if coll.delete_one({"_id": old["id"]}).deleted_count:
            _kept("deleted", old["id"], before, old["text"])
    return {"rule": get(row["_id"]), "exists": False}


def update(rule_id: str, *, text: Optional[str] = None,
           status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The rule with new words or paused / back; None when it is not his."""
    changes: Dict[str, Any] = {}
    if text is not None:
        changes["text"] = clean(text)
        twin = same(changes["text"])
        if twin and twin["id"] != rule_id:
            raise Refused("same_words")
    if status is not None:
        if status not in (ACTIVE, PAUSED):
            raise ValueError("status is active or paused")
        row = get(rule_id)
        if status == ACTIVE and row and row.get("status") != ACTIVE and len(active()) >= MAX_RULES:
            raise Refused("full")
        changes["status"] = status
    coll = _coll()
    if coll is None or not changes:
        return get(rule_id)
    before = _raw(rule_id)
    done = coll.update_one({"_id": str(rule_id)}, {"$set": {**changes, "updated_at": _now()}})
    if not done.matched_count:
        return None
    after = get(rule_id)
    _kept("updated", rule_id, before, (after or {}).get("text", ""))
    return after


def remove(rule_id: str) -> bool:
    coll = _coll()
    before = _raw(rule_id)
    gone = bool(coll is not None and coll.delete_one({"_id": str(rule_id)}).deleted_count)
    if gone:
        _kept("deleted", rule_id, before, (before or {}).get("text", ""))
    return gone


def rules_block(user_id: str) -> str:
    """His active rules for a prompt that writes for him, the newest first with their ids, or ""
    without the switch or any rule. Read only in his own tenant: a prompt built for one account
    never reads another's. The ids that went in are kept on the turn's trace."""
    if not offered(user_id) or current_user_id() != str(user_id):
        return ""
    rows = active()
    if not rows:
        return ""
    from app.features import trace_store
    trace_store.note_rules([r["id"] for r in rows])
    return "\n".join([RULES_HEAD, *(f"- {r['text']} #{r['id']}" for r in rows), RULES_TAIL])
