"""The tools that read and write the three blocks."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.blocks import _base, changes, entries, items, schedules
from app.blocks.kinds import LIST, LOG, KindError, get_kind, holds
from app.blocks.table_fields import TableError
from app.brain import budget, currency, lang, repeats, takeback
from app.brain import when as W
from app.brain.categorize import CATEGORIES, categorize_later
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_key, match_rows
from app.brain.tools_recall import MAX_ROWS, _without_lines, entry_row, list_name_of
from app.features import money, people_store
from app.utils.ltm_crypto import decrypt_field, encrypt_field
from app.utils.time import USER_TZ

logger = logging.getLogger(__name__)

# «احذفي كل المصاريف»: at most this many in one yes, each its own write that undo puts back.
DELETE_AT_ONCE = 500
# The moods strong enough to keep as an emotional moment.
SIGNIFICANT_MOODS = ("stressed", "frustrated", "sad", "angry", "happy", "excited")


# ── remember, undo, correct ────────────────────────────────────────────

def _mood(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """An emotional moment as a `mood` entry: a significant mood, the user's
    words (200 chars) encrypted and never embedded, at most once per turn."""
    mood = str((args.get("data") or {}).get("mood") or "")
    if mood not in SIGNIFICANT_MOODS:
        return refused(f"data.mood must be one of {SIGNIFICANT_MOODS}")
    if ctx.artifacts.get("mood_saved"):
        return {"ok": True, "id": ctx.artifacts["mood_saved"]}
    words = (ctx.message or str(args.get("text") or "")).strip()[:200]
    sealed = encrypt_field(words)
    eid = entries.add("mood", sealed, {"mood": mood, "encrypted": sealed != words},
                      source=ctx.source, embed=False)
    ctx.artifacts["mood_saved"] = eid
    return {"ok": bool(eid), "id": eid} if eid else refused("not saved")


def remember(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    kind, text = str(args.get("kind") or "note"), str(args.get("text") or "").strip()
    if not text:
        return refused("text is empty")
    if kind == "mood":
        return _mood(args, ctx)
    left: List[str] = []
    data, first = _known_data(LOG, kind, args.get("data"), left), ""
    day, wrong = _day_said(args)
    if wrong:
        return wrong
    if day is None and kind in ("expense", "health"):
        # He named it, and the call left it out: the row's own words, else what his line says of this one.
        day = W.day_told(text) or W.day_of_thing(ctx.message or ctx.heard, text, money.number(data.get("amount")))
    at = _moment(day) if day else None
    if kind == "expense":
        # Only the code links a purchase to its items, and works out its value.
        data = {k: v for k, v in data.items() if k in ("amount", "currency", "category", "note")
                and not (k == "category" and v not in CATEGORIES)}      # picked for it later instead
        wrong = currency.unclear(data, ctx)
        if wrong:
            return wrong
        priced, first = currency.priced(data, ctx, day)
        if priced is None:
            return currency.ask(ctx.user_id)
        data = priced
        bought = [r["id"] for r in _just_ticked() if _alike(text, r.get("text", ""))]
        if bought:
            data["item_ids"] = bought
    try:
        eid = entries.add(kind, text, data or None, at=at, source=ctx.source)
    except KindError as exc:
        return refused(str(exc))
    if not eid:
        return refused("not saved")
    said, on = {}, ""
    if day and day != money.day_of():
        said, on = {"day": W.said_day(day)}, "_on"
    out = {"ok": True, "id": eid, "at": W.iso(at or W.now_utc()), "reply": lang.say(f"logged{on}", text=text, **said)}
    _not_kept(out, left)
    categorize_later(eid, kind, text, {k: v for k, v in (args.get("data") or {}).items()
                                       if k != "category" or v == data.get(k)})
    if kind == "expense":
        currency.tell(out, data, first, lang.say(f"money_logged{on}", text=text, money="{money}", **said))
        currency.guessed(out, (args.get("data") or {}).get("currency"), data)
        budget.after_expense(ctx, out)
        # So `tools_tables` does not put it in a table of his too, unasked.
        ctx.artifacts.setdefault("spent", set()).update(
            float(data[k]) for k in ("amount", "paid") if data.get(k) is not None)
    return out


def _day_said(args: Dict[str, Any]) -> Tuple[Optional[date], Optional[Dict[str, Any]]]:
    """(the day `day` says a log row was on, what to answer when it says none that has come)."""
    if not args.get("day"):
        return None, None
    day = W.past_day(str(args["day"]))
    return (day, None) if day else (None, refused(
        "nothing saved: could not read the day, or it is still to come; day is when it happened, in his words "
        "(«مبارح», «قبل 3 ايام») or YYYY-MM-DD", day=args["day"]))


def _moment(day: date, was: Optional[datetime] = None) -> datetime:
    """When a log row of ``day`` is kept at: at the hour it had, at noon with none, now for today."""
    now = datetime.now(USER_TZ)
    hour = W.aware_utc(was).astimezone(USER_TZ).time() if was else time(12)
    if day == now.date() and was is None:
        return now
    return min(datetime.combine(day, hour, tzinfo=USER_TZ), now)


# An expense and the list item it paid for are one purchase («اشتريت خبز بخمسة»: a tick and
# an expense, in either order): ticked within this long of each other and named alike, the
# expense keeps the item's id (`item_ids`), so taking the expense back reopens that very item,
# never any «خبز» of two, and never asks which.
LINK_WINDOW = timedelta(minutes=10)


def _alike(a: str, b: str) -> bool:
    """One's words all in the other's («خبز» and «خبز عربي»), not a near spelling."""
    ka, kb = set(match_key(a).split()), set(match_key(b).split())
    return bool(ka and kb) and (ka <= kb or kb <= ka)


def _just_ticked() -> List[Dict[str, Any]]:
    since = _base.now() - LINK_WINDOW
    return [r for r in items.list_items(done=True, done_after=since, limit=50)
            if r.get("list") != "habits"]


def _bought(rows: List[Dict[str, Any]]) -> None:
    """Items just ticked: an expense logged a moment ago for the same thing keeps their ids."""
    since = _base.now() - LINK_WINDOW
    for e in entries.list_entries("expense", since=since, limit=20):
        have = list((e.get("data") or {}).get("item_ids") or [])
        text = decrypt_field(e.get("text") or "")
        new = [r["id"] for r in rows if r["id"] not in have and _alike(text, r.get("text", ""))]
        if new:
            entries.update(e["id"], data={"item_ids": have + new}, embed=False, merge=True)


def _reopen_bought(expenses: List[Optional[Dict[str, Any]]], ctx: TurnCtx) -> str:
    """The items the expenses taken back had ticked, open again; the sentence that says so."""
    ids = list(dict.fromkeys(i for e in expenses if e and e.get("kind") == "expense"
                             for i in ((e.get("data") or {}).get("item_ids") or [])))
    back = []
    for i in ids:
        row = items.get(i)
        if row and row.get("done") and items.update(i, done=False):
            back.append(row)
    if not back:
        return ""
    ctx.artifacts.setdefault("reopened", []).extend(r["id"] for r in back)
    return lang.say("bought_reopened", names=_names(back))


def _with_purchase(picked: List[Dict[str, Any]], recent: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """A purchase is one change: an expense or the tick it is linked to, taken back alone,
    takes the other of the same turn with it (newest first, as `recent` gives them)."""
    turns = {c.get("turn") for c in picked}
    rows = {c["row"] for c in picked}
    linked: set = set()
    for c in recent:
        if c.get("turn") in turns and c.get("coll") == _base.ENTRIES:
            ids = set(((entries.get(c["row"]) or {}).get("data") or {}).get("item_ids") or [])
            if ids and (rows & ids or c["row"] in rows):
                linked |= ids | {c["row"]}
    if not linked:
        return picked
    have = {c["_id"] for c in picked}
    return picked + [c for c in recent if c["_id"] not in have
                     and c.get("turn") in turns and c["row"] in linked]


def _redo(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«لا رجّعيهم»، «لا كان صح» after an undo: what it took back is made again (`changes.redo`),
    the last undo's, or the last ``count`` rows, or the one ``match_text`` names."""
    gone = changes.undone()
    if not gone:
        return refused("no undo to take back", reply=lang.say("undo_nothing"))
    said, count = str(args.get("match_text") or "").strip(), _minutes(args.get("count"))
    if said:
        rows = [{"id": c["_id"], "text": decrypt_field(c.get("label") or "")} for c in gone]
        m = match_rows(said, rows)
        if m["status"] not in ("matched", "ambiguous") or m.get("tier") == "fuzzy":
            return refused("nothing by that name was undone", reply=lang.say("undo_not_found", said=said))
        picked = [next(c for c in gone if c["_id"] == m["matches"][0]["id"])]
    elif count and count > 0:
        rows_back = list(dict.fromkeys(c["row"] for c in gone))[:count]
        picked = [c for c in gone if c["row"] in rows_back]
    else:
        picked = [c for c in gone if c["undone_in"] == gone[0]["undone_in"]]
    picked.sort(key=lambda c: (c["at"], c.get("seq") or 0))
    try:
        # The items that undo opened again with an expense it took away are ticked again first.
        bought = {i for c in picked for i in ((c.get("after") or {}).get("data") or {}).get("item_ids") or []}
        for turn in dict.fromkeys(c["undone_in"] for c in picked):
            changes.undo([c for c in changes.of_turn(turn) if c["coll"] == _base.ITEMS
                          and c["op"] == "updated" and c["row"] in bought], for_good=True)
        done = changes.redo(picked)
    except TableError as exc:
        return refused(exc.code, refused=exc.kind, reply=exc.message())
    if not done:
        return refused("nothing made again", reply=lang.say("undo_failed"))
    names = list(dict.fromkeys(decrypt_field(c.get("label") or "") for c in picked))
    return {"ok": True, "undone": done, "items": names,
            "reply": lang.say("undo_done", names=lang.say("sep").join(f"«{n}»" for n in names[:3] if n))}


def undo(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«تراجعي»، «لا رجّعيه»، «غلطت رجّعيها»، «رجّعي الحليب»، «رجّعي آخر تلاتة»: what was
    deleted comes back as it was, what was changed gets its old values, what was added
    goes. With nothing named, everything the last change did (one reply, or one tool of a
    call), however much was said since; `match_text` names a row, `count` takes the last
    that many rows; `again` takes the undo itself back. Seven days back (`blocks.changes`).
    Devices are not undone."""
    if args.get("again") is True:
        return _redo(args, ctx)
    recent = [c for c in changes.recent() if c.get("turn") != ctx.turn_id]
    if not recent:
        return refused("nothing to undo; if he wants back what an undo took away, again=true",
                       reply=lang.say("undo_nothing"))
    said = str(args.get("match_text") or "").strip()
    count = _minutes(args.get("count"))
    if said:
        rows = [{"id": c["_id"], "text": decrypt_field(c.get("label") or "")} for c in recent]
        m = match_rows(said, rows)
        if m["status"] not in ("matched", "ambiguous") or m.get("tier") == "fuzzy":
            return refused("nothing by that name to undo", reply=lang.say("undo_not_found", said=said))
        picked = [next(c for c in recent if c["_id"] == m["matches"][0]["id"])]
    elif count and count > 0:
        picked = recent[:count]
    else:
        picked = changes.of_turn(recent[0]["turn"])
    picked = _with_purchase(picked, recent)
    # An expense taken away takes its tick with it: the item it bought, by id.
    taken = [entries.get(c["row"]) for c in picked
             if c.get("op") == "created" and c.get("coll") == _base.ENTRIES]
    ticked = [c["row"] for c in picked if c.get("coll") == _base.ITEMS
              and (items.get(c["row"]) or {}).get("done")]
    try:
        done = changes.undo(picked)
    except TableError as exc:  # it would pass his tables' limits: nothing put back
        return refused(exc.code, refused=exc.kind, reply=exc.message())
    names = list(dict.fromkeys(decrypt_field(c.get("label") or "") for c in picked))
    if not done:
        return refused("nothing put back", reply=lang.say("undo_failed"))
    # What this undo reopened, so a «reopen the bread» beside it reopens no other «خبز».
    ctx.artifacts.setdefault("reopened", []).extend(
        i for i in ticked if not (items.get(i) or {"done": True}).get("done"))
    reopened = _reopen_bought(taken, ctx)
    # Taking back an add removes it, and says so («شلت «جبنة»»); anything else was put back.
    phrase = "undo_removed" if all(c.get("op") == "created" for c in picked) else "undo_done"
    reply = lang.say(phrase, names=lang.say("sep").join(f"«{n}»" for n in names[:3] if n))
    return {"ok": True, "undone": done, "items": names,
            "reply": f"{reply} {reopened}".strip()}


def log_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«لا قصدي أربعين مش خمسين»، «نقلت بيت جديد»: a log row is changed, not logged
    again. With no id and no text, the newest row of the kind. Encrypted rows are sealed
    again and never embedded. Deleting is `log_delete`."""
    kind, pool, getter = _log_pool(args)
    picked = _log_targets(args, ctx, kind, pool, getter)
    if "rows" not in picked:
        return picked
    rows = picked["rows"]
    amount = args.get("amount")
    if args.get("text") is not None and not str(args["text"]).strip():
        return refused("text is empty; to remove the row call log_delete")
    day, wrong = _day_said(args)
    if wrong:
        return wrong
    before, fixed = [entries.get(r["id"]) for r in rows], {}
    for r in rows:
        current = entries.get(r["id"]) or {}
        data = dict(current.get("data") or {})
        extra = _known_data(LOG, str(current.get("kind") or kind or ""), args.get("data"))
        if amount is not None:
            extra["amount"] = amount
        if extra.get("category") and current.get("kind") == "expense" and extra["category"] not in CATEGORIES:
            return refused(f"category is one of {'|'.join(CATEGORIES)}")
        if current.get("kind") == "mood" and extra.get("mood", SIGNIFICANT_MOODS[0]) not in SIGNIFICANT_MOODS:
            return refused(f"data.mood must be one of {SIGNIFICANT_MOODS}")
        if current.get("kind") == "expense":
            wrong = currency.unclear(extra, ctx)
            if wrong:
                return wrong
            fixed = currency.corrected(current, extra, ctx, day)
            data = {k: v for k, v in data.items() if not fixed or k not in money.FIELDS}
            extra = {**{k: v for k, v in extra.items() if k not in money.FIELDS}, **fixed}
        if extra:
            data.update(extra)
        else:
            data = None
        text, embed = args.get("text"), True
        if text is not None and (current.get("data") or {}).get("encrypted"):
            text, embed = encrypt_field(str(text)), False
        try:
            entries.update(r["id"], text=text, data=data, embed=embed,
                           at=_moment(day, current.get("at")) if day else None)
        except KindError as exc:
            return refused(str(exc))
    if _same([b for b in before if b], entries.get):
        return refused("nothing changed", reply=lang.say("nothing_changed"))
    takeback.corrected(ctx, rows)
    said = lang.say("edited", names=_names(rows))
    if day:
        said = lang.say("edited_to", names=_names(rows), time=W.said_day(day))
    out = {"ok": True, "changed": len(rows), "reply": said}
    if len(rows) == 1:
        currency.tell(out, fixed, "", out["reply"] + ": {money}")
    return out


def _log_pool(args: Dict[str, Any]):
    kind = str(args.get("kind") or "").strip() or None
    pool = [entry_row(e) for e in entries.list_entries(kind, exclude=("summary",), limit=MAX_ROWS * 2)]

    def getter(i):
        return entry_row(e) if (e := entries.get(i)) else None
    return kind, pool, getter


def _log_targets(args: Dict[str, Any], ctx: TurnCtx, kind: Optional[str], pool, getter):
    """The log rows a change or a delete names: by id, by name, else the newest of the kind."""
    picked = _held_rows(ctx, getter)
    if picked is not None:
        return picked
    if args.get("id") or args.get("ids") or args.get("match_text"):
        found = _named(args, pool, getter)
        if found.get("error") == "not found" and pool:
            # A shop printed in English and said in Arabic, a day other than today's: she has the
            # newest ones to pick from by id, instead of telling him it is not there.
            found["newest"] = [{k: r[k] for k in ("id", "kind", "text", "at", "data") if k in r}
                               for r in _without_lines(pool[:NEWEST])]
            found["tell"] = "If one of `newest` is the one he means, call again with its id"
        return found
    if pool:
        return {"rows": pool[:1]}
    return refused("nothing logged",
                   reply=lang.say("nothing_logged", kind=_kind_name(kind) or lang.say("something")))


# ── lists ────────────────────────────────────────────────────────────────────

def list_add(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    name, text = list_name_of(args), str(args.get("text") or "").strip()
    if not text:
        return refused("text is empty")
    if get_kind(LOG, name) and not get_kind(LIST, name):
        return refused(f"«{name}» is something that happened, not a list: "
                       f"call remember with kind={name}")
    due = None
    if args.get("due"):
        due = W.parse_when(args["due"], due=True)
        if due is None:
            return refused("could not read the due time", due=args["due"])
    qty = _number(args.get("qty"))
    if qty is not None and not 0 < qty < 1e6:
        return refused("qty is a number above 0")
    same = match_key(text)
    for row in items.match_pool(name, done=False):
        if match_key(row.get("text", "")) == same:
            return _add_to_existing(row, qty, due, _known_data(LIST, name, args.get("data")).get("notes"))
    left: List[str] = []
    given = {**(args.get("data") or {}), **({"qty": qty} if qty is not None else {})}
    data = _repeat(_known_data(LIST, name, given, left))
    try:
        iid = items.add(name, text, data or None, due=due,
                        priority=str(args.get("priority") or ""))
    except KindError as exc:
        return refused(str(exc))
    if not iid:
        return refused("not saved")
    return _not_kept({"ok": True, "id": iid, "reply": lang.say("added", text=text)}, left)


def _add_to_existing(row: Dict[str, Any], qty: Optional[float], due: Any, notes: Any) -> Dict[str, Any]:
    """The same open item again: «كمان حليب» adds to its quantity, a new time moves it, a note is
    put on it; with nothing new it is only reported."""
    had = row.get("data") or {}
    notes = None if notes == had.get("notes") else notes
    if qty is None and due is None and not notes:
        return {"ok": True, "id": row["id"], "already": True,
                "reply": lang.say("already_listed", text=row["text"])}
    data = None
    if qty is not None:
        have = _number(had.get("qty")) or 1
        data = {**had, "qty": have + qty}
    if notes:
        data = {**(data or had), "notes": notes}
    try:
        items.update(row["id"], data=data, due=due if due is not None else items._UNSET)
    except KindError as exc:
        return refused(str(exc))
    parts = ([lang.say("qty_now", qty=f"{data['qty']:g}")] if qty is not None else []) + (
        [W.said(due)] if due else []) + ([str(notes)] if notes else [])
    return {"ok": True, "id": row["id"], "updated": True,
            "reply": lang.say("existed_updated", text=row["text"], parts=lang.say("sep").join(parts))}


def _kind_name(kind: Optional[str]) -> str:
    row = get_kind(LOG, kind) if kind else None
    return (row.en if lang.current() == lang.EN else row.ar) if row else ""


def _not_found(said: str, closest: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Nothing by that name: said so, with the nearest spelling when there is one. A near
    spelling is never acted on («فاتورة المي» is not «فاتورة النت»)."""
    reply = lang.say("not_found_named", said=said) if said else lang.say("not_found")
    if closest is not None:
        return refused("not found", closest={"id": closest["id"], "text": closest["text"]},
                       reply=lang.say("not_found_closest", reply=reply, closest=closest["text"]))
    return refused("not found", reply=f"{reply}.")


def _pick(args: Dict[str, Any], rows: List[Dict[str, Any]], getter) -> Dict[str, Any]:
    """``{"rows": [...]}`` for the target(s), or a refusal the model can act on."""
    if args.get("id"):
        row = getter(str(args["id"]))
        return {"rows": [row]} if row else _not_found("")
    said = str(args.get("match_text") or "").strip()
    m = match_rows(said, rows)
    if m["status"] == "matched" and m["tier"] == "fuzzy":
        return _not_found(said, m["row"])
    if m["status"] == "matched":
        return {"rows": [m["row"]]}
    if m["status"] == "ambiguous":
        if args.get("all_matching") and m["tier"] != "fuzzy":
            return {"rows": m["matches"]}
        if m["tier"] == "fuzzy":
            return _not_found(said, m["matches"][0])
        return refused("ambiguous", needs_choice=True, candidates=[
            {"id": r["id"], "text": r["text"], **({"due": W.iso(r["due"])} if r.get("due") else {})}
            for r in m["matches"][:8]])
    return _not_found(said) if m["status"] == "not_found" else refused("say which one")


def _which_to_reopen(args: Dict[str, Any], pool: List[Dict[str, Any]],
                     ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    """«رجّعي الخبز» with two «خبز»: the one this turn's taken-back expense already reopened
    (``already``), else the one done of them, else the one the newest expense bought. None
    when the name is not two of a kind, or nothing tells them apart (then it asks)."""
    said = str(args.get("match_text") or "").strip()
    if args.get("id") or args.get("ids") or not said:
        return None
    m = match_rows(said, pool)
    if m["status"] != "ambiguous" or m["tier"] == "fuzzy":
        return None
    rows = m["matches"]
    just = set(ctx.artifacts.get("reopened") or ())
    if just & {r["id"] for r in rows}:
        return {"already": [r for r in rows if r["id"] in just]}
    done = [r for r in rows if r.get("done")]
    if len(done) == 1:
        return {"rows": done}
    for e in entries.list_entries("expense", limit=50):
        bought = [r for r in done if r["id"] in ((e.get("data") or {}).get("item_ids") or [])]
        if bought:
            return {"rows": bought}
    return None


def _named(args: Dict[str, Any], rows: List[Dict[str, Any]], getter) -> Dict[str, Any]:
    """`_pick`, and several rows named at once by `ids`; an id that is not there is counted
    (`missing`), and none there at all is «ما لقيت»."""
    ids = list(dict.fromkeys([str(i) for i in [args.get("id"), *(args.get("ids") or [])] if i]))
    if not ids:
        return _pick(args, rows, getter)
    found = [r for r in (getter(i) for i in ids) if r]
    if not found:
        return _not_found("")
    return {"rows": found, "missing": len(ids) - len(found)}


def _held_rows(ctx: TurnCtx, getter) -> Optional[Dict[str, Any]]:
    """On a yes, the rows the question named, by id: a row added since is never caught by
    a search run again. None when this is not such a replay."""
    if not (ctx.confirmed and ctx.held_ids):
        return None
    rows = [r for r in (getter(i) for i in ctx.held_ids) if r]
    return {"rows": rows} if rows else refused(
        "the rows asked about are gone", reply=lang.say("held_gone"))


def _names(rows: List[Dict[str, Any]]) -> str:
    """«a» و«b» وكمان 3 / «a», «b» and 3 more."""
    names = [f"«{r.get('text', '')}»" for r in rows[:3]]
    if len(rows) > 3:
        return lang.say("names_more", names=lang.say("sep").join(names), n=len(rows) - 3)
    if len(names) > 1:
        return lang.say("names_last", names=lang.say("sep").join(names[:-1]), last=names[-1])
    return "".join(names)


# More rows than this deleted in one turn is a big delete, and waits for a yes (as emptying a
# list or a kind does); an edit of any number of rows runs at once and is undone by «تراجعي».
BULK_ROWS = 5
# The log rows given back when the name he said is none of them.
NEWEST = 5


def _same(before: List[Dict[str, Any]], fetch) -> bool:
    """Every row is as it was before the edit: nothing the user asked for was changed."""
    return all(fetch(r["id"]) == r for r in before)


def _number(value: Any) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _check_in(row: Dict[str, Any], done: bool) -> str:
    """«خلصت الجيم اليوم», «لا ما عملتها»: today is ticked for the habit, or its tick taken off; the
    habit itself stays open."""
    today = datetime.now(USER_TZ).date().isoformat()
    ticks = [e["id"] for e in entries.list_entries("habit", since=W.now_utc() - timedelta(days=2), limit=200)
             if (e.get("data") or {}).get("habit_item_id") == row["id"] and e["data"].get("date") == today]
    if not done:
        for tick in ticks:
            entries.delete(tick)
        return lang.say("unchecked_today" if ticks else "unchecked_already", text=row["text"])
    if ticks:
        return lang.say("checked_already", text=row["text"])
    entries.add("habit", row.get("text", ""), {"habit_item_id": row["id"], "date": today})
    return lang.say("checked_today", text=row["text"])


def list_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    name = list_name_of(args) or None
    if args.get("text") is not None and not str(args["text"]).strip():
        return refused("text is empty; to remove the item call list_delete")
    if args.get("hide_done"):
        # «فضّي اللي تمّ»: hidden from the list, kept with their date; nothing deleted.
        if not name:
            return refused("hide_done needs the list")
        from app.brain.task_diff import list_name as shown_name
        n = items.hide_done(name)
        return {"ok": True, "changed": n,
                "reply": lang.say("list_hid_done", n=n, list=shown_name(name))}
    # Open items only, unless the ask is to reopen a done one.
    pool = items.match_pool(name, done=None if args.get("done") is False else False)
    reopen = _which_to_reopen(args, pool, ctx) if args.get("done") is False else None
    if reopen is not None and "already" in reopen:
        return {"ok": True, "changed": 0,
                "reply": lang.say("bought_reopened", names=_names(reopen["already"]))}
    picked = reopen or _named(args, pool, items.get)
    if "rows" not in picked:
        return picked
    rows = picked["rows"]
    due: Any = None if args.get("no_due") else items._UNSET
    if args.get("due") and not args.get("no_due"):
        due = W.parse_when(args["due"], due=True)
        if due is None:
            return refused("could not read the due time", due=args["due"])
    move = list_name_of({"list": args.get("move_to"), "project": args.get("move_to_project")}) or None
    extra = args.get("data") if isinstance(args.get("data"), dict) else {}
    qty = _number(args.get("qty"))
    replies: List[str] = []
    left: List[str] = []
    before = [items.get(r["id"]) for r in rows]
    for r in rows:
        if args.get("done") is not None and r.get("list") == "habits":
            replies.append(_check_in(r, bool(args["done"])))
            continue
        data = None
        if extra or qty is not None or move:
            # Merged into what the row has: days, time, qty, repeat, details; all of it as the list it
            # goes to can hold it.
            data = _repeat(_known_data(LIST, move or str(r.get("list") or ""), {
                **(r.get("data") or {}), **extra, **({"qty": qty} if qty is not None else {})}, left))
        try:
            items.update(r["id"], text=args.get("text"), done=args.get("done"), due=due, data=data,
                         priority=args.get("priority"), list_name=move, tick=ctx.turn_id)
        except KindError as exc:
            return refused(str(exc))
    if replies and len(replies) == len(rows):
        return {"ok": True, "changed": len(rows), "reply": "\n".join(replies)}
    if not replies and _same([b for b in before if b], items.get):
        return refused("nothing changed", reply=lang.say("nothing_changed"))
    takeback.corrected(ctx, rows)
    if args.get("done"):
        _bought(rows)
    said = lang.say("finished" if args.get("done") else "edited", names=_names(rows))
    return _not_kept({"ok": True, "changed": len(rows), "reply": "\n".join([*replies, said])}, left)


def _minutes(value: Any) -> Optional[int]:
    """Whole minutes from a number or a number written as text («30»); None otherwise."""
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _known_data(block: str, kind: str, data: Any, left: Optional[List[str]] = None) -> Dict[str, Any]:
    """The model's ``data`` without the fields the kind does not have («time» on a task): a row is
    never refused for a detail it cannot hold; its name goes in ``left``, for her to say so."""
    known, dropped = holds(block, kind, data if isinstance(data, dict) else {})
    if dropped:
        logger.info("[brain] %s %s: set aside data fields %s", block, kind, dropped)
        if left is not None:
            left.extend(d for d in dropped if d not in left)
    return known


def _repeat(data: Dict[str, Any]) -> Dict[str, Any]:
    """A task's repeat by its name, however the model sent it («كل يوم», FREQ=DAILY)."""
    rule = repeats.recurrence_rule(str(data.get("repeat") or ""))
    named = next((name for name in items.REPEATS if repeats.NAMED[name] == rule), None)
    return {**data, "repeat": named} if named else data


def _not_kept(out: Dict[str, Any], left: List[str]) -> Dict[str, Any]:
    if left:
        out["not_kept"] = left
        out["tell"] = "these were NOT kept, the list has no place for them: do not say they were"
    return out


# A reminder that rang this recently can still be snoozed («أجّليه ربع ساعة»).
# ── deleting: one tool per block, so a delete is never a flag an edit forgets ─────

def _remove(picked: Dict[str, Any], ctx: TurnCtx, ask: str, said: str, remove,
            everything: bool, whole: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Deletes (or cancels) the rows at once; a bulk one waits for his yes in a turn before,
    whatever the model decided: the whole list or kind (`everything`, or every open row of
    ``whole`` named one by one), or more than BULK_ROWS rows in this turn, in one call or
    several. Only the replay of that yes (`ctx.confirmed`, set by `confirm.run_held`) deletes it."""
    if "rows" not in picked:
        return picked
    rows = picked["rows"]
    if not rows:
        return refused("nothing there", reply=lang.say("nothing_there"))
    ids = {r["id"] for r in rows}
    emptied = whole is not None and len(whole) > 1 and {r["id"] for r in whole} <= ids
    so_far = int(ctx.artifacts.get("deleted_rows") or 0)
    if not ctx.confirmed and (everything or emptied or so_far + len(rows) > BULK_ROWS):
        return needs_confirmation(lang.say(ask, names=_names(rows)), [r["id"] for r in rows])
    gone = [r for r in rows if remove(r["id"])]
    ctx.artifacts["deleted_rows"] = so_far + len(gone)
    if not gone:
        return _not_found("")
    missing = picked.get("missing", 0) + len(rows) - len(gone)
    reply = lang.say(said, names=_names(gone)) + (lang.say("missing", n=missing) if missing else "")
    return {"ok": True, "changed": len(gone), "reply": reply}


def list_delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«شيلي الحليب»، «احذفي مهمة الجيم»، «فضّي قائمة التسوق»."""
    name = list_name_of(args) or None
    everything = bool(args.get("everything"))
    if everything and not name:
        return refused("everything needs a list", reply=lang.say("which_list"))
    pool = items.match_pool(name, done=False)
    picked = _held_rows(ctx, items.get) or (
        {"rows": pool} if everything else _named(args, pool, items.get))
    picked = takeback.not_corrected("list_delete", picked, ctx)
    return _remove(picked, ctx, "held_delete", "deleted", items.delete, everything, whole=pool)


def log_delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«احذفي آخر مصروف»، «احذفي هالمصروف»، «انسي إني بحب القهوة»."""
    kind, pool, getter = _log_pool(args)
    everything, left = bool(args.get("everything")), 0
    if everything and not kind:
        return refused("everything needs a kind", reply=lang.say("what_to_delete"))
    if everything:
        # All of them, not the newest few a name is looked for in; a very long log in several goes.
        whole = [entry_row(e) for e in entries.each_in_range(kind)]
        pool, left = whole[:DELETE_AT_ONCE], len(whole[DELETE_AT_ONCE:])
    picked = _held_rows(ctx, getter) or (
        {"rows": pool} if everything else _log_targets(args, ctx, kind, pool, getter))
    picked = takeback.not_corrected("log_delete", picked, ctx)
    out = _remove(picked, ctx, "held_delete", "deleted", entries.delete, everything)
    if everything and kind == "fact" and out.get("ok") and people_store.listed(1):
        # Whom he told her of is kept apart from what she knows of him (`features/people_store`).
        out["reply"] += "\n" + lang.say("people_stay")
    if left and out.get("needs_confirmation"):
        out["summary"] += lang.say("held_delete_left", n=lang.number(left))
    elif left and out.get("ok"):
        out["reply"] += "\n" + lang.say("deleted_left", n=lang.number(left))
    if out.get("ok"):
        # A purchase deleted reopens the very item it ticked («خبز» of two).
        reopened = _reopen_bought(picked.get("rows") or [], ctx)
        if reopened:
            out["reply"] = f"{out['reply']} {reopened}"
    return out


def schedule_cancel(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«الغي تذكير الدوا»، «الغي كل التذكيرات»."""
    from app.brain import tools_schedules
    pool = tools_schedules._reminders()

    def getter(i):
        return next((r for r in pool if r["id"] == i), None)

    def cancel(i):
        return schedules.update(i, status="cancelled")

    everything = bool(args.get("everything"))
    picked = _held_rows(ctx, getter) or (
        {"rows": pool} if everything else tools_schedules.picked_of(args, pool, getter))
    return _remove(picked, ctx, "held_cancel", "cancelled_rows", cancel, everything)
