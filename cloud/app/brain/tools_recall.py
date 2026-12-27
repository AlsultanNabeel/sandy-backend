"""Reading back what he keeps: `recall` and `summarize`, what a task's check watches of the log
(`log_scope`), and the row shapes the model sees."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.blocks import _base, entries, items, schedules
from app.blocks.kinds import LIST, LOG, SCHEDULE, by_alias, get_kind, names
from app.brain import budget, lang
from app.brain import when as W
from app.brain.ctx import TurnCtx, refused
from app.brain.matching import match_key
from app.features import money, users_store
from app.utils.ltm_crypto import decrypt_field
from app.utils.thread_pool import at_once
from app.utils.user_profiles import current_user_id

MAX_ROWS = 30
SUMMARY_ROWS = 200
# Up to this many rows found, a receipt's own lines come with it.
WITH_LINES = 3
# How far back a reminder he names is looked for once it has rung.
OLD_REMINDERS = timedelta(days=90)



# ── row shapes the model sees ────────────────────────────────────────────────

def entry_row(e: Dict[str, Any]) -> Dict[str, Any]:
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


def list_name_of(args: Dict[str, Any]) -> str:
    name = str(args.get("list") or "").strip()
    project = str(args.get("project") or "").strip()
    return f"project:{project}" if name == "project" and project else name


def _alias_filters(query: str) -> Tuple[Optional[str], Optional[str], str]:
    """(log/schedule kind, list, the rest of the query): «شو مهامي» is the tasks list,
    not the text «مهامي» — matched as text it filtered every task out."""
    kind = list_name = None
    rest = []
    for word in match_key(query).split():
        hit = None
        bare = word.rstrip("ي")
        # «قراءتي» is «قراءة».
        for form in (word, word[2:] if word.startswith("ال") else "", bare, bare[:-1] + "ه" if bare.endswith("ت") else ""):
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
    kind, list_name = _route(str(args.get("kind") or "") or None, list_name_of(args) or None)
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


def _period(args: Dict[str, Any]) -> str:
    return str(args.get("period") or "").strip().lower().removeprefix("this_")


def _bound(value: Any, end: bool = False) -> Optional[datetime]:
    """One end of a range: ISO, or a day in words («مبارح», «قبل 3 ايام»), whole."""
    text = str(value or "").strip()
    day = None if not text or W.parse_bound(text) else W.past_day(text) or W.parse_day(text)
    return W.parse_bound(day.isoformat() if day else text, end=end)


def _bounds(args: Dict[str, Any]) -> Tuple[Optional[datetime], Optional[datetime]]:
    """A recall's range: a named period by the code (`W.period_range`), else its dates."""
    if _period(args) in W.PERIODS:
        return W.period_range(_period(args))
    return _bound(args.get("since")), _bound(args.get("until"), end=True)


def _unread(args: Dict[str, Any], since: Optional[datetime], until: Optional[datetime]) -> str:
    """The end of the range that was sent and could not be read: leaving it out would answer for all
    time as if for the time he asked of."""
    if _period(args):
        return "" if _period(args) in W.PERIODS else "period"
    return "since" if args.get("since") and not since else "until" if args.get("until") and not until else ""


def _far(*bounds: Optional[datetime]) -> bool:
    now = W.now_utc()
    return any(b is not None and abs(b - now) > W.FAR for b in bounds)


def recall(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    kind, list_name, query = _recall_filters(args)
    since, until = _bounds(args)
    unread = _unread(args, since, until)
    if unread:
        return refused(f"could not read {unread}, nothing was looked up: period is one of {'|'.join(W.PERIODS)}, "
                       "since and until are YYYY-MM-DD", **{unread: args[unread]})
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
            reads.append(lambda k=k: [entry_row(e) for e in entries.list_entries(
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
        if match_key(query):
            # «شو كان موعد الدكتور؟»: one that has rung is still his to ask about.
            reads.append(lambda: _rung(since, until, query, OLD_REMINDERS))
    spends = not list_name and kind in (None, "expense")
    if spends:
        reads.append(lambda: _period_spending(since, until, lambda r: _matches_query(r, query),
                                              keep_all=bool(kind), period=_period(args)))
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


def _period_spending(since, until, keep, *, keep_all: bool = False, period: str = "") -> Optional[Dict[str, Any]]:
    """The spending of every expense in the range, read whole (not the capped rows shown),
    narrowed by `keep`; with `keep_all`, a filter that matches none leaves them all (the
    same rule `recall` uses for its rows). It says the time it is of: ``period`` by its name,
    else the days."""
    whole = [entry_row(e) for e in entries.each_in_range("expense", since=since, until=until)]
    rows = _without_lines(whole)
    kept = [r for r in rows if keep(r)]
    if not kept and any(keep(r) for r in whole):
        return None  # only a line of a receipt says it: its price is there, the receipt's total is not it
    money.settle_later()
    spent = budget.spent(kept if (kept or not keep_all) else rows, users_store.get_currency(current_user_id() or ""))
    if spent is None:
        return None
    # The end of a range is the first moment after it.
    days = {"from": since, "to": until and until - timedelta(seconds=1)}
    return {**({"period": period} if period else {k: W.iso(at)[:10] for k, at in days.items() if at}), **spent}


def _rang(since, until, query: str) -> Dict[str, Any]:
    """«شو فاتني؟»: reminders that already rang (the last day unless a range is given, or one is named)."""
    rows = _rung(since, until, query, OLD_REMINDERS if match_key(query) else timedelta(days=1))
    return {"ok": True, "count": len(rows), "rows": rows[:MAX_ROWS]}


def _rung(since, until, query: str, back: timedelta) -> List[Dict[str, Any]]:
    """The reminders of ``query`` that rang in the range (since ``back`` ago with none), the last first."""
    start, end = since or W.now_utc() - back, until or W.now_utc()
    rows = [(W.aware_utc(s["fired_at"]), _schedule_row(s)) for s in schedules.list_schedules(
        "reminder", fired_since=start, limit=_base.MAX_LIMIT) if s.get("status") != "cancelled"]
    rows = [{**row, "rang_at": W.iso(fired)} for fired, row in sorted(rows, key=lambda r: r[0], reverse=True)
            if fired <= end]
    return [r for r in rows if _matches_query(r, query)]


def _shared(parts: List[List[Dict[str, Any]]], room: int) -> List[Dict[str, Any]]:
    """Rows of every part within ``room``: a long log never pushes his tasks and reminders out."""
    out: List[Dict[str, Any]] = []
    for i, part in enumerate(sorted(parts, key=len)):
        out += part[:(room - len(out)) // (len(parts) - i)]
    return out


def summarize(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    period = str(args.get("period") or "today")
    if period not in W.PERIODS:
        return refused(f"period must be one of {W.PERIODS}")
    start, end = W.period_range(period)
    focus = str(args.get("focus") or "")
    kind, list_name = _route(focus or None, focus or None)
    words = ""
    if focus and kind == list_name:                       # no name of a kind or a list as it stands
        kind, list_name, words = _alias_filters(focus)    # «قراءتي هالشهر» is his reading
    named = {n for n in (kind, list_name) if n}

    def _of(r: Dict[str, Any]) -> bool:
        return not named or bool(named & {r.get("kind"), r.get("list")})
    parts = [[r for r in part if _of(r)] for part in (
        [_item_row(i) for i in items.touched_between(start, end, limit=_base.MAX_LIMIT)],
        [_schedule_row(s) for s in schedules.list_schedules(since=start, until=end, limit=_base.MAX_LIMIT)
         if s.get("kind") in USER_SCHEDULES],
        _without_lines([entry_row(e) for e in entries.list_entries(
            kind if get_kind(LOG, kind or "") else None, since=start, until=end, limit=_base.MAX_LIMIT)]))]
    said = [[r for r in part if _matches_query(r, words)] for part in parts]
    # A kind already chose the rows; words left over («هالشهر») must not empty them.
    parts, words = (said, words) if any(said) or not named else (parts, "")
    spent = _period_spending(start, end, lambda r: _of(r) and _matches_query(r, words), period=period)
    count = sum(map(len, parts))
    rows = _shared(parts, SUMMARY_ROWS)
    return {"ok": True, "period": period, "from": W.iso(start), "to": W.iso(end),
            "count": count, "rows": rows, **({"spending": spent} if spent else {}),
            **({"left_out": f"{count - len(rows)} rows of {count} are not here: say the summary is of part of them"}
               if count > len(rows) else {}),
            "instruction": "لخّصي هالصفوف للمستخدم بجمل قصيرة."}
