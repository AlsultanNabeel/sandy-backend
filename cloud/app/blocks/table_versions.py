"""A table's versions (its fields in `history`, its rows in the log) and a step back to one
(`restore_plan`, `restore`). Split from `tables`."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from app import config
from app.blocks import _base
from app.blocks.table_fields import TableError
from app.blocks.tables import (
    ROWS, TABLES, _coll, _guarded, _live_name_taken, _now, dropped, get, retext,
)
from app.brain.matching import match_key

# ── versions: the fields in `history`, the rows in the log ───────────────────

def _changes_of(table_id: str, below: Optional[int], limit: int = 0) -> List[Dict[str, Any]]:
    from app.blocks import events
    coll = _base.coll(events.EVENTS)
    if coll is None:
        return []
    # Its making is no version: a step back from it is a delete, asked as one.
    query: Dict[str, Any] = {"$or": [{"coll": ROWS, "table": table_id},
                                     {"coll": TABLES, "row": table_id, "op": {"$ne": "added"}}]}
    if below is not None:
        query["seq"] = {"$lt": below}
    return list(coll.find(query).sort("seq", -1).limit(limit))


def versions(table: Mapping[str, Any], limit: int = 20) -> Dict[str, Any]:
    """The fields' versions kept, and the newest changes of its rows from the log."""
    return {"fields": [{"version": v.get("version"), "name": v.get("name"), "fields": v.get("fields"),
                        "at": v.get("at")} for v in reversed(table.get("history") or [])],
            "rows": [{"seq": e["seq"], "at": e.get("at"), "op": e.get("op"), "row": e.get("row"),
                      "label": e.get("label"), "before": e.get("before"), "after": e.get("after")}
                     for e in _changes_of(table["id"], None, limit) if e.get("coll") == ROWS]}


# What a step back sets again on the table's own row: what he sees of it.
_TABLE_KEYS = ("name", "fields", "key_field", "pinned", "deleted_at", "expire_at")


def restore_plan(table_id: str, steps: int = 1) -> List[Dict[str, Any]]:
    """The newest changes not yet stepped back from (a table deleted is found by its id too):
    each «restore» goes one step further, until something new is changed. A step is a request:
    everything it changed goes back together. The rows a table was made with are its making."""
    coll = _coll(TABLES)
    doc = coll.find_one({"_id": table_id}) if coll is not None else None
    if doc is None:
        return []
    mark = doc.get("restored") or {}
    newest = _changes_of(table_id, None, 1)
    below = mark.get("below") if newest and mark.get("upto") and newest[0]["seq"] <= mark["upto"] else None
    picked: List[Dict[str, Any]] = []
    left, turn, making = max(1, int(steps or 1)), None, _made_in(table_id)
    for e in _changes_of(table_id, below):
        if making and e.get("turn") == making:
            break
        if not picked or not turn or e.get("turn") != turn:
            if not left:
                break
            left -= 1
        turn = e.get("turn")
        picked.append(e)
    return picked


def _made_in(table_id: str) -> Optional[str]:
    """The request the table was made in, as the log keeps it."""
    from app.blocks import events
    coll = _base.coll(events.EVENTS)
    row = coll.find_one({"coll": TABLES, "row": table_id, "op": "added"}, {"turn": 1}) if coll is not None else None
    return (row or {}).get("turn")


Move = Tuple[str, Optional[bool], int, Optional[str]]


def _room(moves: Iterable[Move]) -> None:
    """A step back or an undo is refused before it writes when the table it brings back, or
    names again, has a name a newer live table took (`exists`), or when what it brings back (a
    dropped table with its waiting rows, rows put back) would pass a limit, as a new table or
    new rows are: `limit_tables`, `limit_rows`, `limit_total`. ``moves`` are (table id, live
    after or None, rows gained, name after or None), in the order they are made; a limit
    already passed may stay, not grow."""
    tables, rows = _coll(TABLES), _coll(ROWS)
    if tables is None or rows is None:
        return
    seen: Dict[str, Dict[str, Any]] = {}
    for table_id, live, step, name in moves:
        s = seen.get(table_id)
        if s is None:
            doc = tables.find_one({"_id": table_id}, {"name": 1, "deleted_at": 1}) or {}
            was = bool(doc) and not doc.get("deleted_at")
            # A dropped table's rows wait with it, marked to expire: they come back with it.
            n = rows.count_documents({"table": table_id, **({"expire_at": None} if was else {})})
            s = seen[table_id] = {"name": doc.get("name", ""), "was": was, "live": was,
                                  "here": n if was else 0, "n": n}
        if live is not None:
            s["live"] = live
        if name is not None:
            s["name"] = name
        s["n"] += step
    for table_id, s in seen.items():
        if s["live"] and _live_name_taken(s["name"], table_id):
            raise TableError("exists", name=s["name"])
    gained = sum(int(s["live"]) - int(s["was"]) for s in seen.values())
    if gained > 0 and tables.count_documents({"deleted_at": None}) + gained > config.TABLES_MAX:
        raise TableError("limit_tables", n=config.TABLES_MAX)
    for s in seen.values():
        if s["live"] and s["n"] > max(config.TABLE_ROWS_MAX, s["here"]):
            raise TableError("limit_rows", name=s["name"], n=config.TABLE_ROWS_MAX)
    more = sum((s["n"] if s["live"] else 0) - s["here"] for s in seen.values())
    if more > 0 and rows.count_documents({"expire_at": None}) + more > config.TABLE_ROWS_TOTAL_MAX:
        raise TableError("limit_total", n=config.TABLE_ROWS_TOTAL_MAX)


def undo_room(effects: List[Dict[str, Any]]) -> None:
    """`_base.undo`'s check before it writes (`_room`): ``effects`` as it takes them back."""
    rows = _coll(ROWS)
    if rows is None:
        return
    moves: List[Move] = []
    for e in effects:
        before = e.get("before") or {}
        if e.get("coll") == TABLES:
            if e.get("op") == "created":
                moves.append((e["id"], False, 0, None))
            elif before:
                moves.append((e["id"], not before.get("deleted_at"), 0, before.get("name")))
            continue
        there = rows.find_one({"_id": e["id"]}, {"table": 1})
        if e.get("op") == "created" and there is not None:
            moves.append((there["table"], None, -1, None))
        elif e.get("op") == "deleted" and before.get("table") and there is None:
            moves.append((before["table"], None, 1, None))
    _room(moves)


def renamed(table_ids: Iterable[str]) -> None:
    """Tables put back as they were: their rows are named by the key field they have now."""
    for table_id in dict.fromkeys(table_ids):
        table = get(table_id)
        if table is not None:
            retext(table_id, table["key_field"])


def restore(table_id: str, steps: int = 1) -> List[Dict[str, Any]]:
    """Step back from the changes `restore_plan` names, each through the one write (so a restore
    is in the log and undone like any change). The changes stepped back from; refused before
    anything is written when it would pass a limit (`_room`)."""
    from app.blocks import events
    picked = restore_plan(table_id, steps)
    if not picked:
        raise TableError("no_old_version")
    tables, rows = _coll(TABLES), _coll(ROWS)
    moves: List[Move] = []
    for e in picked:
        if e["coll"] == TABLES:
            was = e.get("before") or {}
            moves.append((table_id, not was["deleted_at"] if "deleted_at" in was else None, 0,
                          was.get("name")))
        elif rows.find_one({"_id": e["row"]}, {"_id": 1}) is None:
            moves.append((table_id, None, 1 if e["op"] == "removed" else 0, None))
        elif e["op"] == "added":
            moves.append((table_id, None, -1, None))
    _room(moves)

    def back(session):
        for e in picked:
            if e["coll"] == TABLES:
                was = {k: v for k, v in (e.get("before") or {}).items() if k in _TABLE_KEYS}
                if "name" in was:
                    was["name_key"] = match_key(was["name"])
                if "deleted_at" in was and was["deleted_at"] is None:
                    doc = tables.find_one({"_id": table_id}, {"name": 1}, session=session) or {}
                    was["name_key"] = match_key(was.get("name") or doc.get("name", ""))
                    was["expire_at"] = None
                if was:
                    _base.write("updated", TABLES, table_id, tables, text=str(was.get("name") or ""),
                                apply=lambda s, w=was: tables.update_one({"_id": table_id}, {"$set": w},
                                                                         session=s))
                continue
            row_id = e["row"]
            if e["op"] == "added":
                _base.write("deleted", ROWS, row_id, rows,
                            apply=lambda s, i=row_id: rows.delete_one({"_id": i}, session=s))
            elif e["op"] == "removed":
                was = dict(e.get("before") or {})
                values = dict(was.get("values") or {})
                text = str(was.get("text") or "")
                doc = {"_id": row_id, "table": table_id, "values": values, "text": text,
                       "text_key": match_key(text), "created_at": was.get("created_at") or _now(),
                       "updated_at": _now()}
                if rows.find_one({"_id": row_id}, {"_id": 1}, session=session) is None:
                    _base.write("created", ROWS, row_id, rows, created=doc, text=text,
                                apply=lambda s, d=doc: rows.insert_one(d, session=s))
            else:
                was = {k: v for k, v in (e.get("before") or {}).items() if k in ("values", "text")}
                if "text" in was:
                    was["text_key"] = match_key(str(was["text"] or ""))
                if was:
                    _base.write("updated", ROWS, row_id, rows,
                                apply=lambda s, i=row_id, w=was: rows.update_one({"_id": i}, {"$set": w},
                                                                                 session=s))

    _guarded(tables, back)
    tables.update_one({"_id": table_id}, {"$set": {"restored": {
        "below": min(e["seq"] for e in picked), "upto": events.last_seq()}}})
    if any(e["coll"] == TABLES for e in picked):
        renamed([table_id])
    return picked


def undrop(table_id: str) -> Dict[str, Any]:
    """A dropped table back with its rows: the step back from its drop. One that is back already
    stays as it is, so a second tap never steps further back."""
    live = get(table_id)
    if live is not None:
        return live
    gone = next((t for t in dropped() if t["id"] == table_id), None)
    if gone is None:
        raise TableError("gone_for_good")
    if _live_name_taken(gone["name"], table_id):
        raise TableError("name_taken", name=gone["name"])
    restore(table_id, 1)
    return get(table_id) or gone
