"""The tools that read and write the three blocks."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.blocks import _base, changes, entries, items, schedules
from app.blocks.kinds import LIST, LOG, SCHEDULE, KindError, by_alias, get_kind, names
from app.blocks.tables import TableError
from app.brain import budget, currency, lang, takeback
from app.brain import when as W
from app.brain.categorize import categorize_later
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_key, match_rows
from app.features import money, users_store
from app.utils.ltm_crypto import decrypt_field, encrypt_field
from app.utils.thread_pool import at_once
from app.utils.time import USER_TZ
from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

MAX_ROWS = 30
# «احذفي كل المصاريف»: at most this many in one yes, each its own write that undo puts back.
DELETE_AT_ONCE = 500
SUMMARY_ROWS = 200
# Up to this many rows found, a receipt's own lines come with it.
WITH_LINES = 3
# The moods strong enough to keep as an emotional moment.
SIGNIFICANT_MOODS = ("stressed", "frustrated", "sad", "angry", "happy", "excited")


# ── row shapes the model sees ────────────────────────────────────────────────

def _entry_row(e: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(e.get("data") or {})
    data.pop("receipt", None)  # a receipt's marks say nothing to read
    text = e.get("text", "")
    if data.pop("encrypted", False):
        text = decrypt_field(text)
    return {"id": e["id"], "kind": e.get("kind"), "text": text,
            "at": W.iso(e.get("at")), **({"data": data} if data else {})}


def _without_lines(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The rows with no receipt's lines: what was bought on it is told of one or a few, never a month's."""
    return [{**r, "data": {k: v for k, v in r["data"].items() if k != "lines"}}
            if "lines" in (r.get("data") or {}) else r for r in rows]


def _item_row(i: Dict[str, Any]) -> Dict[str, Any]:
    row = {"id": i["id"], "list": i.get("list"), "text": i.get("text", ""),
           "done": bool(i.get("done"))}
    if i.get("due"):
        row["due"] = W.iso(i["due"])
    if i.get("priority"):
        row["priority"] = i["priority"]
    return row


# The schedules that are the user's own; nudges and scene timers are the app's.
USER_SCHEDULES = ("reminder", "message_to_future_self")


def _schedule_row(s: Dict[str, Any]) -> Dict[str, Any]:
    # A message to his future self stays sealed until it is delivered.
    sealed = s.get("kind") == "message_to_future_self" and s.get("status") != "sent"
    row = {"id": s["id"], "kind": s.get("kind"),
           "text": lang.say("sealed_message") if sealed else decrypt_field(s.get("text", "")),
           "when": W.iso(s.get("fire_at")), "status": s.get("status")}
    if s.get("recurrence"):
        row["recurrence"] = s["recurrence"]
    return row


def _matches_query(row: Dict[str, Any], query: str) -> bool:
    words = [w for w in match_key(query).split() if len(w) >= 2]
    if not words:
        return True
    hay = match_key(" ".join(str(v) for v in row.values()))
    return any(w in hay for w in words)


def _list_name(args: Dict[str, Any]) -> str:
    name = str(args.get("list") or "").strip()
    project = str(args.get("project") or "").strip()
    return f"project:{project}" if name == "project" and project else name


# ── remember / recall / summarize ────────────────────────────────────────────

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
    data, first = _known_data(LOG, kind, args.get("data")), ""
    if kind == "expense":
        # Only the code links a purchase to its items, and works out its value.
        data = {k: v for k, v in data.items() if k in ("amount", "currency", "category", "note")}
        amount, named = _number(data.get("amount")), _his_currency(data.pop("currency", None), ctx)
        if amount is not None:
            priced, first = currency.priced(ctx.user_id, amount, named, money.day_of())
            if priced is None:
                return currency.ask(ctx.user_id)
            del data["amount"]
            data.update(priced)
        bought = [r["id"] for r in _just_ticked() if _alike(text, r.get("text", ""))]
        if bought:
            data["item_ids"] = bought
    try:
        eid = entries.add(kind, text, data or None, source=ctx.source)
    except KindError as exc:
        return refused(str(exc))
    if not eid:
        return refused("not saved")
    out = {"ok": True, "id": eid, "reply": lang.say("logged", text=text)}
    categorize_later(eid, kind, text, args.get("data"))
    if kind == "expense":
        if "currency" in data or "paid_currency" in data:
            out["money"] = currency.told(data)
            out["reply"] = " ".join([lang.say("money_logged", text=text, money=out["money"]),
                                     *currency.notes(data, first)])
            if first or "amount" not in data:
                out["tell"] = "tell him everything the reply says"
        budget.after_expense(ctx, out)
    return out


def _his_currency(code: Any, ctx: TurnCtx) -> str:
    """The currency the model took from his line, only when his line names it: never its guess."""
    code = money.code(code)
    return code if code and currency.his(ctx.user_id, code, ctx.message or ctx.heard) else ""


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


def undo(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«تراجعي»، «لا رجّعيه»، «غلطت رجّعيها»، «رجّعي الحليب»، «رجّعي آخر تلاتة»: what was
    deleted comes back as it was, what was changed gets its old values, what was added
    goes. With nothing named, everything the last change did (one reply, or one tool of a
    call), however much was said since; `match_text` names a row, `count` takes the last
    that many rows. Seven days back (`blocks.changes`). Devices are not undone."""
    recent = [c for c in changes.recent() if c.get("turn") != ctx.turn_id]
    if not recent:
        return refused("nothing to undo", reply=lang.say("undo_nothing"))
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
    before, fixed = [entries.get(r["id"]) for r in rows], {}
    for r in rows:
        current = entries.get(r["id"]) or {}
        data = dict(current.get("data") or {})
        extra = _known_data(LOG, str(current.get("kind") or kind or ""), args.get("data"))
        if _number(amount) is not None:
            extra["amount"] = amount
        if current.get("kind") == "expense":
            fixed = _corrected_money(current, extra, ctx)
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
            entries.update(r["id"], text=text, data=data, embed=embed)
        except KindError as exc:
            return refused(str(exc))
    if _same([b for b in before if b], entries.get):
        return refused("nothing changed", reply=lang.say("nothing_changed"))
    takeback.corrected(ctx, rows)
    out = {"ok": True, "changed": len(rows), "reply": lang.say("edited", names=_names(rows))}
    if len(rows) == 1 and (fixed.get("currency") or fixed.get("paid_currency")):
        out["money"] = currency.told(fixed)     # what it is now, in both currencies when there are two
        out["reply"] = " ".join([f"{out['reply']}: {out['money']}", *currency.notes(fixed)])
    return out


def _corrected_money(row: Dict[str, Any], said: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """An expense's money fields after his correction («لا ثلاثين», «بالدولار مش شيكل»); {} when it
    is about something else. A number alone is of what he paid, in the currency he paid it."""
    data, amount = row.get("data") or {}, _number(said.get("amount"))
    code = _his_currency(said.get("currency"), ctx)
    if amount is None and not code:
        return {}
    was, paid_in = money.paid(data)
    mine = users_store.get_currency(ctx.user_id)
    if amount is not None and code and code == mine and data.get("paid_currency") not in (None, "", mine):
        # «طلعت عليّ ٧٥ شيكل»: his own word for its value; what he paid stays.
        return {"amount": amount, "currency": mine, "paid": data["paid"], "paid_currency": data["paid_currency"]}
    amount, code = was if amount is None else amount, code or paid_in
    if amount is None:
        return {}
    if not code:
        return {"amount": amount}   # from before a currency was asked for
    return money.valued(amount, code, mine or code, money.day_of(row.get("at")))


def _log_pool(args: Dict[str, Any]):
    kind = str(args.get("kind") or "").strip() or None
    pool = [_entry_row(e) for e in entries.list_entries(kind, exclude=("summary",), limit=MAX_ROWS * 2)]

    def getter(i):
        return _entry_row(e) if (e := entries.get(i)) else None
    return kind, pool, getter


def _log_targets(args: Dict[str, Any], ctx: TurnCtx, kind: Optional[str], pool, getter):
    """The log rows a change or a delete names: by id, by name, else the newest of the kind."""
    picked = _held_rows(ctx, getter)
    if picked is not None:
        return picked
    if args.get("id") or args.get("ids") or args.get("match_text"):
        return _named(args, pool, getter)
    if pool:
        return {"rows": pool[:1]}
    return refused("nothing logged",
                   reply=lang.say("nothing_logged", kind=_kind_name(kind) or lang.say("something")))


def _alias_filters(query: str) -> Tuple[Optional[str], Optional[str], str]:
    """(log/schedule kind, list, the rest of the query): «شو مهامي» is the tasks list,
    not the text «مهامي» — matched as text it filtered every task out."""
    kind = list_name = None
    rest = []
    for word in match_key(query).split():
        hit = None
        for form in (word, word[2:] if word.startswith("ال") else "", word.rstrip("ي")):
            hit = hit or (by_alias(form) if form else None)
        if hit is not None and hit.block == LIST and list_name is None:
            list_name = hit.name
        elif hit is not None and hit.block != LIST and kind is None:
            kind = hit.name
        else:
            rest.append(word)
    return kind, list_name, " ".join(rest)


def _route(kind: Optional[str], list_name: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Put a name in the slot it belongs to: the model sends kind="tasks" as often
    as list="tasks", and an alias («مهام») as often as the name."""
    for name in (kind, list_name):
        if not name:
            continue
        row = by_alias(match_key(name))
        if row is None and not get_kind(LIST, name) and not get_kind(LOG, name) \
                and not get_kind(SCHEDULE, name):
            continue
        if row is None:
            if get_kind(LIST, name) and not (name == kind and (
                    get_kind(LOG, name) or get_kind(SCHEDULE, name))):
                return None, name
            return name, None
        return (None, row.name) if row.block == LIST else (row.name, None)
    return kind, list_name


def _recall_filters(args: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], str]:
    """(kind, list, the words left) a recall reads by."""
    query = str(args.get("query") or "")
    kind, list_name = _route(str(args.get("kind") or "") or None, _list_name(args) or None)
    if kind is None and list_name is None:
        kind, list_name, query = _alias_filters(query)
    return kind, list_name, query


def log_scope(tool: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What a task's check watches, to read its events from the log: {kind, list, words,
    since, until}; None when it watches nothing in particular (it then compares two reads).
    A summary's is its focus and its period, a recall's its kind or list and its words."""
    if tool == "summarize":
        focus = str(args.get("focus") or "").strip()
        kind, list_name = _route(focus or None, focus or None)
        words = "" if (kind or list_name) else focus
        period = str(args.get("period") or "")
        since, until = W.period_range(period) if period in W.PERIODS else (None, None)
    elif tool == "recall" and not args.get("rang"):
        kind, list_name, words = _recall_filters(args)
        since, until = _bounds(args)
    else:
        return None
    if not (kind or list_name or match_key(words).strip()):
        return None
    return {"kind": kind, "list": list_name, "words": words, "since": since, "until": until}


def in_scope(scope: Dict[str, Any], event: Dict[str, Any]) -> bool:
    """Whether an event of the log (its words opened) is of what ``scope`` watches. A table's
    events never are: a row of «المخزون» is no item of a list (`blocks/tables.py`), nor are a
    page's (`blocks/boards.py`)."""
    if event.get("table") or event.get("coll") in (_base.TABLES, _base.TABLE_ROWS, _base.BOARDS):
        return False
    if scope["list"] and scope["list"] not in (event.get("list"), event.get("from_list")):
        return False
    if scope["kind"] and event.get("kind") != scope["kind"]:
        return False
    at = event.get("at")
    if at is not None and ((scope["since"] and W.aware_utc(at) < scope["since"])
                           or (scope["until"] and W.aware_utc(at) >= scope["until"])):
        return False
    return _matches_query({"text": event.get("label") or ""}, scope["words"])


def _bounds(args: Dict[str, Any]) -> Tuple[Optional[datetime], Optional[datetime]]:
    """A recall's range: a named period by the code (`W.period_range`), else its dates."""
    period = str(args.get("period") or "")
    if period in W.PERIODS:
        return W.period_range(period)
    return W.parse_bound(args.get("since")), W.parse_bound(args.get("until"), end=True)


def _far(*bounds: Optional[datetime]) -> bool:
    now = W.now_utc()
    return any(b is not None and abs(b - now) > W.FAR for b in bounds)


def recall(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    kind, list_name, query = _recall_filters(args)
    since, until = _bounds(args)
    if _far(since, until):
        return refused("a date more than a year from today: ask him which date he means before "
                       "reading; for «this month», «last week» send period, never dates")
    if args.get("rang"):
        return _rang(since, until, query)
    # Every read at once, each put where it always stood: one after another they were a round
    # trip each, ten for «قديش صرفت؟» (20 Dec 2026). Each job hands back its rows.
    reads: List[Any] = []
    if not list_name and (kind is None or get_kind(LOG, kind)):
        # Chat summaries are most of the log; they only come back when asked for.
        for k in [kind] if kind else [k for k in names(LOG) if k not in ("summary", "fact")]:
            # Every expense of the period, so the total is the server's, not the model's sum.
            reads.append(lambda k=k: [_entry_row(e) for e in entries.list_entries(
                k, since=since, until=until,
                limit=_base.MAX_LIMIT if k == "expense" else SUMMARY_ROWS)])
    if not kind:
        if list_name and args.get("done"):
            # «شو اشتريت هالشهر؟»: what was done in the period, hidden or not. A period alone
            # («لحد الجمعة») is the list as he sees it.
            def listed() -> List[Dict[str, Any]]:
                return items.list_items(list_name, done=True, done_after=since,
                                        done_before=until, limit=SUMMARY_ROWS)
        else:
            # The list as he sees it; a task's check reads it whole.
            def listed() -> List[Dict[str, Any]]:
                return items.list_items(list_name, limit=SUMMARY_ROWS, visible=not ctx.whole)
        reads.append(lambda: [_item_row(i) for i in sorted(listed(), key=lambda i: bool(i.get("done")))])
    if not list_name and (kind is None or kind in USER_SCHEDULES):
        reads.append(lambda: [_schedule_row(s) for s in schedules.list_schedules(
            kind, status="pending", since=since, until=until, limit=SUMMARY_ROWS)
            if s.get("kind") in USER_SCHEDULES])
    spends = not list_name and kind in (None, "expense")
    if spends:
        reads.append(lambda: _period_spending(since, until, lambda r: _matches_query(r, query),
                                              keep_all=bool(kind)))
    done = [f.result() for f in at_once(*reads)]
    spent = done.pop() if spends else None
    rows: List[Dict[str, Any]] = [r for found in done for r in found]
    narrowed = [r for r in rows if _matches_query(r, query)]
    # A filter already chose the rows; leftover words ("هالشهر") must not empty them.
    if narrowed or not (kind or list_name):
        rows = narrowed
    if len(rows) > WITH_LINES:
        rows = _without_lines(rows)
    out = {"ok": True, "count": len(rows), "rows": rows if ctx.whole else rows[:MAX_ROWS]}
    if spent:
        out["spending"] = spent
    return out


def _period_spending(since, until, keep, *, keep_all: bool = False) -> Optional[Dict[str, Any]]:
    """The spending of every expense in the range, read whole (not the capped rows shown),
    narrowed by `keep`; with `keep_all`, a filter that matches none leaves them all (the
    same rule `recall` uses for its rows)."""
    whole = [_entry_row(e) for e in entries.each_in_range("expense", since=since, until=until)]
    rows = _without_lines(whole)
    kept = [r for r in rows if keep(r)]
    if not kept and any(keep(r) for r in whole):
        return None  # only a line of a receipt says it: its price is there, the receipt's total is not it
    money.settle_later()
    return _spent(kept if (kept or not keep_all) else rows, users_store.get_currency(current_user_id() or ""))


def _spent(rows: List[Dict[str, Any]], mine: str = "") -> Optional[Dict[str, Any]]:
    """«قديش صرفت؟»: the total, count and per-category sums of every expense row, ready, in his
    currency; ``waiting`` are those whose value in it is not known yet, outside the sums."""
    total, count, waiting = 0.0, 0, 0
    by_category: Dict[str, float] = {}
    for r in rows:
        amount = _number((r.get("data") or {}).get("amount"))
        if r.get("kind") != "expense":
            continue
        if amount is None or not entries.in_currency(r["data"], mine):
            waiting += bool((r.get("data") or {}).get("paid_currency") or amount is not None)
            continue
        total, count = total + amount, count + 1
        cat = str((r.get("data") or {}).get("category") or "other")
        by_category[cat] = by_category.get(cat, 0) + amount
    if not count and not waiting:
        return None
    return {"total": round(total, 2), "count": count,
            **({"currency": mine} if mine else {}), **({"waiting_for_a_rate": waiting} if waiting else {}),
            "by_category": {k: round(v, 2) for k, v in by_category.items()},
            "note": "هاد المجموع الصح من كل الصفوف؛ استعمليه ولا تجمعي بنفسك."}


def _rang(since, until, query: str) -> Dict[str, Any]:
    """«شو فاتني؟»: reminders that already rang (the last day unless a range is given)."""
    start = since or W.now_utc() - timedelta(days=1)
    end = until or W.now_utc()
    rows = []
    for s in schedules.list_schedules("reminder", fired_since=start, limit=SUMMARY_ROWS):
        fired = W.aware_utc(s["fired_at"])
        if s.get("status") != "cancelled" and fired <= end:
            rows.append({**_schedule_row(s), "rang_at": W.iso(fired)})
    rows = [r for r in rows if _matches_query(r, query)]
    return {"ok": True, "count": len(rows), "rows": rows[:MAX_ROWS]}


def summarize(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    period = str(args.get("period") or "today")
    if period not in W.PERIODS:
        return refused(f"period must be one of {W.PERIODS}")
    start, end = W.period_range(period)
    focus = str(args.get("focus") or "")
    rows = _without_lines([_entry_row(e) for e in entries.list_entries(since=start, until=end,
                                                                       limit=SUMMARY_ROWS)])
    rows += [_item_row(i) for i in items.touched_between(start, end, limit=SUMMARY_ROWS)]
    rows += [_schedule_row(s) for s in schedules.list_schedules(since=start, until=end,
                                                                limit=SUMMARY_ROWS)
             if s.get("kind") in USER_SCHEDULES]
    def _focused(r: Dict[str, Any]) -> bool:
        return not focus or (r.get("kind") == focus or r.get("list") == focus
                             or _matches_query(r, focus))
    rows = [r for r in rows if _focused(r)]
    spent = _period_spending(start, end, _focused)
    return {"ok": True, "period": period, "from": W.iso(start), "to": W.iso(end),
            "count": len(rows), "rows": rows[:SUMMARY_ROWS], **({"spending": spent} if spent else {}),
            "instruction": "لخّصي هالصفوف للمستخدم بجمل قصيرة."}


# ── lists ────────────────────────────────────────────────────────────────────

def list_add(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    name, text = _list_name(args), str(args.get("text") or "").strip()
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
    same = match_key(text)
    for row in items.match_pool(name, done=False):
        if match_key(row.get("text", "")) == same:
            return _add_to_existing(row, qty, due)
    data = {**_known_data(LIST, name, args.get("data")), **({"qty": qty} if qty is not None else {})}
    try:
        iid = items.add(name, text, data or None, due=due,
                        priority=str(args.get("priority") or ""))
    except KindError as exc:
        return refused(str(exc))
    if not iid:
        return refused("not saved")
    return {"ok": True, "id": iid, "reply": lang.say("added", text=text)}


def _add_to_existing(row: Dict[str, Any], qty: Optional[float], due: Any) -> Dict[str, Any]:
    """The same open item again: «كمان حليب» adds to its quantity, a new time moves it;
    with nothing new it is only reported."""
    if qty is None and due is None:
        return {"ok": True, "id": row["id"], "already": True,
                "reply": lang.say("already_listed", text=row["text"])}
    data = None
    if qty is not None:
        have = _number((row.get("data") or {}).get("qty")) or 1
        data = {**(row.get("data") or {}), "qty": have + qty}
    try:
        items.update(row["id"], data=data, due=due if due is not None else items._UNSET)
    except KindError as exc:
        return refused(str(exc))
    parts = ([lang.say("qty_now", qty=f"{data['qty']:g}")] if data else []) + (
        [W.local_text(due)] if due else [])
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


def _same(before: List[Dict[str, Any]], fetch) -> bool:
    """Every row is as it was before the edit: nothing the user asked for was changed."""
    return all(fetch(r["id"]) == r for r in before)


def _number(value: Any) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _check_in(row: Dict[str, Any]) -> Dict[str, Any]:
    """«خلصت الجيم اليوم»: today is ticked for the habit; the habit itself stays open."""
    today = datetime.now(USER_TZ).date().isoformat()
    for e in entries.list_entries("habit", limit=200):
        data = e.get("data") or {}
        if data.get("habit_item_id") == row["id"] and data.get("date") == today:
            return {"ok": True, "already": True,
                    "reply": lang.say("checked_already", text=row["text"])}
    entries.add("habit", row.get("text", ""), {"habit_item_id": row["id"], "date": today})
    return {"ok": True, "reply": lang.say("checked_today", text=row["text"])}


def list_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    name = _list_name(args) or None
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
    move = _list_name({"list": args.get("move_to"), "project": args.get("move_to_project")}) or None
    extra = args.get("data") if isinstance(args.get("data"), dict) else {}
    qty = _number(args.get("qty"))
    replies = []
    before = [items.get(r["id"]) for r in rows]
    for r in rows:
        if args.get("done") and r.get("list") == "habits":
            replies.append(_check_in(r)["reply"])
            continue
        data = None
        if extra or qty is not None:
            # Merged into what the row has: days, time, qty, repeat, details.
            data = {**(r.get("data") or {}), **_known_data(LIST, str(r.get("list") or ""), extra),
                    **({"qty": qty} if qty is not None else {})}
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
    return {"ok": True, "changed": len(rows), "reply": "\n".join([*replies, said])}


def _minutes(value: Any) -> Optional[int]:
    """Whole minutes from a number or a number written as text («30»); None otherwise."""
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _known_data(block: str, kind: str, data: Any) -> Dict[str, Any]:
    """The model's ``data`` without the fields the kind does not have («time» on a task):
    set aside quietly, so a row is never refused for a detail it cannot hold."""
    row = get_kind(block, kind) if kind else None
    data = dict(data) if isinstance(data, dict) else {}
    if row is None:
        return data
    dropped = sorted(k for k in data if k not in row.fields)
    if dropped:
        logger.info("[brain] %s %s: set aside data fields %s", block, kind, dropped)
    return {k: v for k, v in data.items() if k in row.fields}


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
    name = _list_name(args) or None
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
        whole = [_entry_row(e) for e in entries.each_in_range(kind)]
        pool, left = whole[:DELETE_AT_ONCE], len(whole[DELETE_AT_ONCE:])
    picked = _held_rows(ctx, getter) or (
        {"rows": pool} if everything else _log_targets(args, ctx, kind, pool, getter))
    picked = takeback.not_corrected("log_delete", picked, ctx)
    out = _remove(picked, ctx, "held_delete", "deleted", entries.delete, everything)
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
        {"rows": pool} if everything else _named(args, pool, getter))
    return _remove(picked, ctx, "held_cancel", "cancelled_rows", cancel, everything)
