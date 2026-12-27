"""HIS PAGES (phase four, `board` in the code, «صفحة» / "page" to him; owner, 8 Dec 2026): Sandy
describes a page in words, this module checks the description and keeps it, and the app draws it
from pieces it already has. No code ever reaches the app: a page is data.

  sandy_boards          {_id, user_id, title, name_key, icon, spec, current, next_version,
                         next_piece, sources, rev, lang, created_at, updated_at, deleted_at,
                         expire_at}
  sandy_board_versions  {_id "<board>:<n>", user_id, board, version, title, icon, spec, reason
                         new|edit|restore|screen, restored_from?, prev? (the version it was
                         made on), at, expire_at?}
  sandy_board_presses   {_id the app's press id, user_id, board, version, piece, row, state
                         running|done|held|yes|no|let_go|refused, tool, args, ids, summary,
                         outcome, turn, at, expire_at}

A page keeps no numbers: every piece names its source (one of his tables, a task's results, or
his spending) and `resolve` works each one out when the page is opened, with the same functions
the chat asks (`table_query.select`), so a number on a page is the chat's number. The description is
kept by ids (a table's, a field's) and shown by names, so a rename breaks no page.

Every description goes through `clean_spec`: the tools, the routes and a step back alike. A key it
does not know, a piece it does not know, a value of the wrong type, a binding that does not hold
and a button outside `BUTTON_TOOLS` are refused, and nothing is written. The board's row changes
only through `_base.write` (its event, the turn's journal, the undo log); every write is a new
version (`sandy_board_versions`, written in the same transaction), and an undo puts the row back
without ever giving a version number again (`undo_before`). Nothing here names a field of work.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any, Dict, List, Mapping, Optional, Tuple

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app import config
from app.blocks import _base, tables
from app.blocks.table_fields import TableError
from app.brain.matching import match_key, match_rows

logger = logging.getLogger(__name__)

BOARDS, VERSIONS, PRESSES = _base.BOARDS, "sandy_board_versions", "sandy_board_presses"
SWITCH = "boards"
SCHEMA = 1
KEEP_DAYS = 7
HOLD_S = 300
PRESS_DAYS = 1
READ_MS = 3000

PIECES = ("heading", "text", "stat", "table", "list", "chart", "rating", "button")
BOARD_ICONS = ("square.grid.2x2", "shippingbox", "cart", "person.2", "briefcase", "book",
               "graduationcap", "chart.bar", "chart.line.uptrend.xyaxis", "list.bullet",
               "checklist", "calendar", "clock", "star", "heart", "house", "dollarsign.circle",
               "creditcard", "bell", "tag")
# What a button may call (owner's decision 3): rows, lists, the log, a reminder and his devices.
# The browser, a search, an image and any change of shape are asked for in words.
BUTTON_TOOLS = ("table_rows_update", "table_rows_add", "table_rows_delete", "list_add",
                "list_update", "remember", "schedule", "device_control", "scene_apply",
                "room_restore")
ROW = "{row}"


class BoardError(TableError):
    """Refused, with its phrase (`board_<code>`, both languages) and its slots. A kind of
    `TableError`, so what an undo refuses is answered where his tables' refusals are."""

    KINDS = {"bad_piece": "bad_piece", "bad_key": "bad_key", "missing_key": "bad_key",
             "bad_value": "bad_key", "too_long": "bad_key", "schema": "bad_key",
             "bad_icon": "bad_key", "row_outside": "bad_key",
             "no_table": "bad_binding", "bad_field": "bad_binding", "bad_binding": "bad_binding",
             "no_task": "bad_binding", "bad_rating_field": "bad_binding",
             "bad_tool": "bad_tool", "bad_arg": "bad_tool", "arg_missing": "bad_tool",
             "limit_pieces": "limit", "limit_boards": "limit", "limit_buttons": "limit",
             "limit_size": "limit", "limit_sources": "limit",
             "exists": "exists", "name_taken": "exists", "gone_for_good": "not_found", "missing": "not_found", "no_piece": "not_found",
             "no_old_version": "not_found", "changed": "changed", "row_gone": "not_found",
             "busy": "busy", "not_a_button": "bad_key", "button_off": "bad_tool"}

    @property
    def kind(self) -> str:
        return self.KINDS.get(self.code, "bad_key")

    def message(self) -> str:
        from app.brain import lang
        # Its numbers in the digits of the language it is said in.
        slots = {k: lang.number(v) if isinstance(v, int) and not isinstance(v, bool) else v
                 for k, v in self.slots.items()}
        if self.code == "bad_piece":    # the kinds it knows, in the language it is said in
            slots["types"] = lang.say("sep").join(piece_said(p) for p in PIECES)
        return lang.say(f"board_{self.code}", **slots)


def _say(key: str, **slots: Any) -> str:
    from app.brain import lang
    return lang.say(key, **slots)


def piece_said(kind: str) -> str:
    """A piece's kind as he would name it: «جدول», "chart"."""
    return _say(f"board_piece_{kind}") if kind in PIECES else str(kind)


def init_boards(mongo_db) -> None:
    """The indexes, his own data first; a page's title is his once among his live pages."""
    if mongo_db is None:
        return
    for coll, keys, opts in (
            (BOARDS, [("user_id", 1), ("name_key", 1)],
             {"unique": True, "partialFilterExpression": {"name_key": {"$type": "string"}}}),
            (BOARDS, [("expire_at", 1)], {"expireAfterSeconds": 0}),
            (VERSIONS, [("user_id", 1), ("board", 1), ("version", -1)], {}),
            (VERSIONS, [("expire_at", 1)], {"expireAfterSeconds": 0}),
            (PRESSES, [("expire_at", 1)], {"expireAfterSeconds": 0})):
        try:
            mongo_db[coll].create_index(keys, background=True, **opts)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[boards] index %s on %s skipped: %s", keys, coll, exc)


def _coll(name: str):
    return _base.coll(name)


# ── the board's own row ──────────────────────────────────────────────────────

def _public(doc: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if doc is None:
        return None
    keep = ("title", "icon", "spec", "current", "rev", "lang", "sources", "created_at", "updated_at",
            "deleted_at", "next_piece")
    return {"id": doc["_id"], **{k: doc.get(k) for k in keep}}


def all_boards() -> List[Dict[str, Any]]:
    """His live pages, oldest first."""
    coll = _coll(BOARDS)
    if coll is None:
        return []
    try:
        return [_public(d) for d in coll.find({"deleted_at": None}).sort("created_at", 1).max_time_ms(READ_MS)]
    except PyMongoError as exc:
        raise BoardError("busy") from exc


def get(board_id: str) -> Optional[Dict[str, Any]]:
    """His live page by its id, or None (another user's is never found)."""
    coll = _coll(BOARDS)
    if coll is None or not board_id:
        return None
    return _public(coll.find_one({"_id": str(board_id), "deleted_at": None}))


def deleted() -> List[Dict[str, Any]]:
    """His deleted pages still waiting their seven days, newest deleted first, each with the day
    it goes for good (`expire_at`)."""
    coll = _coll(BOARDS)
    if coll is None:
        return []
    try:
        return [{**(_public(d) or {}), "expire_at": d["expire_at"]} for d in coll.find(
            {"deleted_at": {"$ne": None}, "expire_at": {"$gt": _base.now()}}).sort("deleted_at", -1)
            .max_time_ms(READ_MS)]
    except PyMongoError as exc:
        raise BoardError("busy") from exc


def _newest_by_title(boards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Dict[str, Dict[str, Any]] = {}
    for b in boards:
        seen.setdefault(match_key(b["title"] or ""), b)
    return list(seen.values())


def _named(said: str, boards: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    found = match_rows(said, [{**b, "text": b["title"]} for b in boards])
    if found["status"] == "matched" and found.get("tier") != "fuzzy":
        return {k: v for k, v in found["row"].items() if k != "text"}
    return None


def find(ref: Any, *, gone_too: bool = False) -> Dict[str, Any]:
    """A page by its id or his name for it (exact, then contained). With ``gone_too`` his deleted
    pages are found too, after the live ones, newest deleted first: how one comes back."""
    said = str(ref or "").strip()
    by_id = get(said) if re.fullmatch(r"[0-9a-f]{32}", said) else None
    if by_id is not None:
        return by_id
    live = all_boards()
    found = _named(said, live)
    if found is None and gone_too:
        gone = deleted()
        found = next((b for b in gone if b["id"] == said), None) or _named(said, _newest_by_title(gone))
    if found is not None:
        return found
    raise BoardError("missing", said=said[:60], boards=_say("sep").join(
        f"«{b['title']}»" for b in live) or _say("board_none_yet"))


def _title_taken(title: str, but: str = "") -> bool:
    coll = _coll(BOARDS)
    return coll is not None and coll.find_one(
        {"name_key": match_key(title), "deleted_at": None, **({"_id": {"$ne": but}} if but else {})},
        {"_id": 1}) is not None


def _version_row(board_id: str, n: int, spec: Mapping[str, Any], reason: str,
                 restored_from: Optional[int], prev: Optional[int] = None) -> Dict[str, Any]:
    return {"_id": f"{board_id}:{n}", "board": board_id, "version": n, "title": spec["title"],
            "icon": spec.get("icon"), "spec": dict(spec), "reason": reason,
            **({"restored_from": restored_from} if restored_from else {}),
            **({"prev": prev} if prev else {}), "at": _base.now()}


def _guarded(fn):
    try:
        return fn()
    except DuplicateKeyError as exc:
        raise BoardError("exists", title="") from exc
    except PyMongoError as exc:
        raise BoardError("busy") from exc


def create(raw: Any, *, doc_id: Optional[str] = None, language: str = "ar") -> Dict[str, Any]:
    """Make his page, version 1, or BoardError. The same id again gives back the page it made."""
    from app.blocks import board_spec
    coll, vers = _coll(BOARDS), _coll(VERSIONS)
    if coll is None or vers is None:
        raise BoardError("busy")
    if doc_id and get(doc_id) is not None:
        return get(doc_id) or {}
    spec, next_piece, _ = board_spec.clean_spec(raw)
    if _title_taken(spec["title"]):
        raise BoardError("exists", title=spec["title"])
    if coll.count_documents({"deleted_at": None}) >= config.BOARDS_MAX:
        raise BoardError("limit_boards", n=config.BOARDS_MAX)
    now = _base.now()
    doc = {"_id": doc_id or _base.new_id(), "title": spec["title"], "name_key": match_key(spec["title"]),
           "icon": spec.get("icon"), "spec": spec, "current": 1, "next_version": 2,
           "next_piece": next_piece, "sources": board_spec._source_keys(spec), "rev": 1, "lang": language,
           "created_at": now, "updated_at": now, "deleted_at": None}

    def apply(session):
        coll.insert_one(doc, session=session)
        vers.insert_one(_version_row(doc["_id"], 1, spec, "new", None), session=session)

    try:
        _guarded(lambda: _base.write("created", BOARDS, doc["_id"], coll, created=doc,
                                     text=doc["title"], apply=apply))
    except BoardError as exc:
        if exc.code == "exists":
            raise BoardError("exists", title=spec["title"]) from exc
        raise
    return get(doc["_id"]) or _public(doc) or {}


def save(board_id: str, raw: Any, *, reason: str = "edit", restored_from: Optional[int] = None,
         keep_broken: bool = False) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """A new version of his page from ``raw`` (checked whole by `clean_spec`, its pieces keeping
    their ids): (the page after, the pieces kept broken). The version number is taken with `$inc`
    in the write's own transaction, so two writers never share one and none is given twice."""
    from app.blocks import board_spec
    coll, vers = _coll(BOARDS), _coll(VERSIONS)
    doc = coll.find_one({"_id": str(board_id), "deleted_at": None}) if coll is not None else None
    if doc is None:
        raise BoardError("missing", said=str(board_id)[:60], boards="")
    keep = {p["id"] for p in (doc.get("spec") or {}).get("pieces") or []}
    if isinstance(raw, Mapping):
        keep |= {p.get("id") for p in raw.get("pieces") or [] if isinstance(p, Mapping)
                 and isinstance(p.get("id"), str) and board_spec._PIECE_ID.match(p["id"])
                 and int(p["id"][1:]) < int(doc.get("next_piece") or 1)}
    spec, next_piece, broken = board_spec.clean_spec(raw, next_piece=int(doc.get("next_piece") or 1), keep=keep,
                                          keep_broken=keep_broken)
    if match_key(spec["title"]) != doc.get("name_key") and _title_taken(spec["title"], doc["_id"]):
        raise BoardError("exists", title=spec["title"])

    def apply(session):
        before = coll.find_one_and_update(
            {"_id": doc["_id"], "deleted_at": None},
            {"$inc": {"next_version": 1, "rev": 1},
             "$set": {"title": spec["title"], "name_key": match_key(spec["title"]), "icon": spec.get("icon"),
                      "spec": spec, "next_piece": next_piece, "sources": board_spec._source_keys(spec),
                      "updated_at": _base.now()}},
            return_document=ReturnDocument.BEFORE, session=session)
        if before is None:
            raise BoardError("busy")
        n = int(before.get("next_version") or 2)
        coll.update_one({"_id": doc["_id"]}, {"$set": {"current": n}}, session=session)
        vers.insert_one(_version_row(doc["_id"], n, spec, reason, restored_from, before.get("current")),
                        session=session)
        kept = list(vers.find({"board": doc["_id"]}, {"version": 1}, session=session).sort("version", 1))
        extra = [v["_id"] for v in kept if v["version"] != n][:max(0, len(kept) - config.BOARD_VERSIONS_MAX)]
        if extra:
            vers.delete_many({"_id": {"$in": extra}}, session=session)

    _guarded(lambda: _base.write("updated", BOARDS, doc["_id"], coll, text=spec["title"], apply=apply))
    return get(doc["_id"]) or {}, broken


def remove(board_id: str) -> Dict[str, Any]:
    """The page goes, softly: back by an undo or `undelete` within `KEEP_DAYS`, its versions with it."""
    coll = _coll(BOARDS)
    doc = coll.find_one({"_id": str(board_id), "deleted_at": None}) if coll is not None else None
    if doc is None:
        raise BoardError("missing", said=str(board_id)[:60], boards="")
    now = _base.now()
    _guarded(lambda: _base.write("updated", BOARDS, doc["_id"], coll, text=doc["title"], apply=lambda s: coll.update_one(
        {"_id": doc["_id"]}, {"$set": {"deleted_at": now, "expire_at": now + timedelta(days=KEEP_DAYS),
                                       "name_key": None, "updated_at": now}, "$inc": {"rev": 1}}, session=s)))
    return _public(doc) or {}


def undelete(board_id: str) -> Dict[str, Any]:
    """A deleted page back as it was, while it waits its seven days."""
    coll = _coll(BOARDS)
    doc = coll.find_one({"_id": str(board_id), "deleted_at": {"$ne": None}}) if coll is not None else None
    if doc is None:
        raise BoardError("gone_for_good")
    if _title_taken(doc["title"]):
        raise BoardError("name_taken", title=doc["title"])
    if coll.count_documents({"deleted_at": None}) >= config.BOARDS_MAX:
        raise BoardError("limit_boards", n=config.BOARDS_MAX)
    _guarded(lambda: _base.write("updated", BOARDS, doc["_id"], coll, text=doc["title"], apply=lambda s: coll.update_one(
        {"_id": doc["_id"]}, {"$set": {"deleted_at": None, "expire_at": None, "name_key": match_key(doc["title"]),
                                       "updated_at": _base.now()}, "$inc": {"rev": 1}}, session=s)))
    return get(doc["_id"]) or {}


def versions(board_id: str) -> List[Dict[str, Any]]:
    """His page's versions kept, newest first: {version, at, reason, restored_from, pieces, title}."""
    vers = _coll(VERSIONS)
    if vers is None:
        return []
    return [{"version": v["version"], "at": v.get("at"), "reason": v.get("reason"),
             "restored_from": v.get("restored_from"), "prev": v.get("prev"), "title": v.get("title"),
             "pieces": len((v.get("spec") or {}).get("pieces") or [])}
            for v in vers.find({"board": str(board_id)}).sort("version", -1)]


def version(board_id: str, n: int) -> Optional[Dict[str, Any]]:
    vers = _coll(VERSIONS)
    row = vers.find_one({"board": str(board_id), "version": int(n)}) if vers is not None else None
    return {k: row.get(k) for k in ("version", "title", "icon", "spec", "reason", "restored_from", "at")} if row else None


def restore(board_id: str, steps: int = 1, to_version: Optional[int] = None
            ) -> Tuple[Dict[str, Any], int, List[Dict[str, str]]]:
    """A new version copied from an older one (``to_version``, else ``steps`` back): each step
    goes to the version the one before it was made on, so what an undo took away is never
    walked into, and «again» goes on from where the last step back came. Checked again: a piece whose binding is
    gone stays, drawn as gone. (the page after, the version it came from, the pieces broken)."""
    board = get(board_id)
    if board is None:
        raise BoardError("missing", said=str(board_id)[:60], boards="")
    kept = versions(board_id)
    oldest = min((v["version"] for v in kept), default=1)
    if to_version is not None:
        target = int(to_version)
        if target == board["current"]:
            raise BoardError("no_old_version", n=oldest)
    else:
        rows = {v["version"]: v for v in kept}

        def stands_on(n: int) -> int:
            seen = rows.get(n) or {}
            return int(seen.get("restored_from") or n) if seen.get("reason") == "restore" else n

        target = stands_on(int(board["current"]))
        for _ in range(max(1, int(steps or 1))):
            target = stands_on(int((rows.get(target) or {}).get("prev") or target - 1))
    old = version(board_id, target)
    if old is None:
        raise BoardError("no_old_version", n=oldest)
    after, broken = save(board_id, old["spec"], reason="restore", restored_from=target, keep_broken=True)
    return after, target, broken


def written(op: str, doc_id: str, before: Optional[Mapping[str, Any]], session) -> None:
    """Inside the write's own transaction (`_base.write`): a page's versions wait with it while it
    is deleted (and come back with it), go with it when an undo takes back its making, and his
    phones are told."""
    vers = _base.coll(VERSIONS)
    if op == "deleted":
        vers.delete_many({"board": doc_id}, session=session)
    elif op == "updated":
        doc = _base.coll(BOARDS).find_one({"_id": doc_id}, {"deleted_at": 1, "expire_at": 1}, session=session) or {}
        if bool(doc.get("deleted_at")) != bool((before or {}).get("deleted_at")):
            vers.update_many({"board": doc_id}, {"$set": {"expire_at": doc.get("expire_at")}}
                             if doc.get("deleted_at") else {"$unset": {"expire_at": ""}}, session=session)
    from app.services import schedule_sync
    schedule_sync.changed("board")


def undo_before(handle, doc_id: str, before: Dict[str, Any]) -> Dict[str, Any]:
    """What an undo puts back on a page's row: the page as it was, but its counters as they are,
    so a version number or a piece id is never given again and the app sees the change."""
    now = handle.find_one({"_id": doc_id}, {"next_version": 1, "next_piece": 1, "rev": 1}) or {}
    return {**before, "next_version": max(int(now.get("next_version") or 0), int(before.get("next_version") or 0)),
            "next_piece": max(int(now.get("next_piece") or 0), int(before.get("next_piece") or 0)),
            "rev": int(now.get("rev") or before.get("rev") or 0) + 1}


def undo_room(effects: List[Dict[str, Any]]) -> None:
    """`_base.undo`'s check before it writes: a page brought back under a title a newer live page
    took, or past `BOARDS_MAX`, is refused, nothing written."""
    coll = _coll(BOARDS)
    if coll is None:
        return
    gained = 0
    for e in effects:
        before = e.get("before") or {}
        if e.get("op") == "updated" and before and not before.get("deleted_at"):
            doc = coll.find_one({"_id": e["id"]}, {"deleted_at": 1}) or {}
            if doc.get("deleted_at"):
                if _title_taken(before.get("title") or "", e["id"]):
                    raise BoardError("exists", title=before.get("title") or "")
                gained += 1
    if gained and coll.count_documents({"deleted_at": None}) + gained > config.BOARDS_MAX:
        raise BoardError("limit_boards", n=config.BOARDS_MAX)


def using(table_id: str, field_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """His live pages that read this table (and name this field): [{id, title}]."""
    out = []
    for b in all_boards():
        for p in (b.get("spec") or {}).get("pieces") or []:
            src = p.get("source") or {}
            parts = [src] if src.get("table") == table_id else []
            for btn in (p if p.get("type") == "button" else None, p.get("row_button")):
                args = {a["name"]: a["value"] for a in (btn or {}).get("args") or []}
                if args.get("table") == table_id or (btn is p.get("row_button") and src.get("table") == table_id):
                    parts.append(args)
            if "detail" in p and src.get("table") == table_id:
                parts.append({"detail": p["detail"]})
            if parts and (field_id is None or tables._names_field(
                    [{k: v for k, v in x.items() if k != "table"} for x in parts], field_id)):
                out.append({"id": b["id"], "title": b["title"]})
                break
    return out
