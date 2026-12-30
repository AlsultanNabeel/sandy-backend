"""A task at its time (`blocks/tasks.py`, fired by `services/schedule_runner.py`): the code
checks first, the model only when something changed, one review before anything is sent,
and the result goes out through `notify.deliver`. Never a word aloud.

1. The probe: one read tool with the task's fixed arguments (`READ_TOOLS`), run by the code;
   a web search gives its raw results (`research.web_results`), never a model's summary. Its
   fingerprint (of what the data says: what moves by itself between reads, a device's last
   seen or a period's end, and the order of a list are left out; of a web search, each
   result's title and link alone) is the same as the last
   run's: the run ends there, with no model call and no message.
2. The model, on what changed, with the task's own tools only (within `ALLOWED`; never his own
   data with a page, `tasks.step_tools`), at most
   `MAX_STEPS` steps: it answers what is worth telling him, or `NOTHING`.
3. The review: the model reads that once against the task and the data, and answers it as it
   should be sent, or `NOTHING`.
4. `notify.deliver`.

A task that is not urgent sends its model step as an Azure batch when batches are set up
(`brain/batch.py`, off by default), through `background` like every other model call: the run
submits it, and a later run collects the answer and goes on to the review. A batch that failed,
or could not be submitted, goes the ordinary way at once and is no failure of the task. A run that fails counts; `FAILURES_TO_STOP` in a row pause the task and say so (a service down for now, only past `PASSES_IN`). Both model
steps go through `background.call` ("task", "task_review": the deployment per step from the
settings), in one background trace row per run that names its task (`task_id`), each call
marked with its step (`what`: "task", "task_review"). Only an account with the `tasks` switch on
runs its tasks.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests
from openai import APIConnectionError, InternalServerError, OpenAIError, RateLimitError
from pymongo.errors import PyMongoError

from app import notify
from app.blocks import events, tasks
from app.brain import background, lang, task_diff, tools
from app.brain.ctx import TurnCtx
from app.brain.model import _from_message
from app.features import allowance, face_events, trace_store
from app.utils.circuit_breaker import CircuitOpenError

logger = logging.getLogger(__name__)

SWITCH, READ_TOOLS = tasks.SWITCH, tasks.READ_TOOLS
NOTHING = "NOTHING"
MAX_STEPS = 4
FAILURES_TO_STOP = 3
PASSES_IN = timedelta(hours=1)
# What a batch's submit or answer raises (Azure's client, a failed or expired job, its file read).
_BATCH_ERRORS = (OpenAIError, RuntimeError, OSError, ValueError, KeyError)

_THINK = (
    "You are Sandy, doing on your own a task the user set up; there is no conversation. "
    "The task, in his own words: {instructions}\n"
    "Worth telling him: {notify_when}\n"
    "What you told him last time: {last}\n"
    "Below is exactly what changed since the last check, computed by code: rows added, removed "
    "or changed, numbers before and after, paragraphs added or removed. Explain only that; "
    "never name anything that is not in it. Use your tools only if you need more. If nothing in "
    "it is worth telling him, answer exactly NOTHING. Otherwise answer the message to send him: "
    "short, in {language}, names and his words kept as they are. Never say how or when he "
    "is told; the way it reaches him is set apart. Only what changed.\n{now}")
_REPORT = (
    "You are Sandy, doing on your own a regular report the user set up; there is no conversation. "
    "The task, in his own words: {instructions}\n"
    "Below is what its check read just now. Answer the message to send him: what his words ask "
    "for, from that data, whether or not it changed; never invent what is not in it. Use your "
    "tools only if you need more. Short, in {language}, names and his words kept as they are. "
    "Never say how or when he is told.\n{now}")
_REVIEW = (
    "You check a message before it is sent to the user. The task, in his own words: "
    "{instructions}\nWorth telling him: {notify_when}\nRead the message against the task and "
    "what changed. If it is wrong, names anything that did not change, or says how or when he "
    "is told, fix it; if it is not worth sending, answer exactly NOTHING. "
    "Otherwise answer the message as it should be sent, in {language}, and nothing else.\n{now}")


def _clock() -> str:
    """Today and his clock, in his zone: what «today» and «this month» mean in the prompts."""
    from app.utils.time import USER_TZ, zone_name
    return f"Now, on his clock: {datetime.now(USER_TZ):%A %Y-%m-%d %H:%M} ({zone_name()})."


def _id(doc: Dict[str, Any]) -> str:
    """The row's id: `_id` as the runner reads it, `id` as `schedules.get` gives it."""
    return str(doc.get("_id") or doc.get("id") or "")


def _stable(found: Any) -> Any:
    """``found`` without what moves by itself (`task_diff.MOVES_BY_ITSELF`), its lists in one
    order."""
    if isinstance(found, dict):
        return {k: _stable(v) for k, v in found.items() if k not in task_diff.MOVES_BY_ITSELF}
    if isinstance(found, list):
        items = [_stable(v) for v in found]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False,
                                                      default=str))
    return found


# Of a web search's results, what stays put between two searches of the same page; the snippet
# under each moves («posted 2 minutes ago») and is shown to the model, never compared.
_WEB_KEPT = ("title", "url")


def fingerprint(found: Any, tool: str = "") -> str:
    """What the data says, not when it was read (`_stable`); a web search's results by their
    title and link alone, in one order. A page is read already as it is compared
    (`web_page.for_compare`)."""
    if tool == "web_search" and isinstance(found, dict):
        found = sorted({tuple(str(r.get(k) or "") for k in _WEB_KEPT)
                        for r in found.get("results") or [] if isinstance(r, dict)})
    text = json.dumps(_stable(found), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# A check on his own data reads what happened from the log (`blocks/events`), from where it
# stopped (`cursor`), and only the events of what it watches (`tools_recall.log_scope`: a
# summary's focus and period, a recall's kind or list and words); its rows come from there,
# never from two reads. Only its numbers (a month's spending) come from the read. A check
# that watches nothing in particular, a search, a page or a price is read and compared.
_FROM_LOG = ("recall", "summarize")


def _scope(spec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What the task's check watches in the log; None when it does not read the log."""
    from app.brain.tools_recall import log_scope
    probe = spec.get("probe") or {}
    tool = str(probe.get("tool") or "")
    return log_scope(tool, dict(probe.get("args") or {})) if tool in _FROM_LOG else None


def _of(scope: Dict[str, Any], log: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from app.brain.tools_recall import in_scope
    opened = (events.opened(e) for e in log)
    return [e for e in opened if in_scope(scope, e)]


# A task made before this moved to the log quietly on its first run there (where it starts,
# nothing told); one made since keeps where the log is from its start (`start`).
LOG_FROM = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _where_it_starts(doc: Dict[str, Any], before: Dict[str, Any]) -> Optional[int]:
    """The log's place for a task on the log with no pointer: None for one made before
    `LOG_FROM` (it moves to the log quietly), else where the log was as it was made
    (`made_seq`, counted, so the same millisecond never decides it; by its time for a task
    saved before that was kept)."""
    made = doc.get("created_at")
    if not isinstance(made, datetime):
        return None
    made = made if made.tzinfo else made.replace(tzinfo=timezone.utc)
    if made < LOG_FROM:
        return None
    return before["made_seq"] if isinstance(before.get("made_seq"), int) else events.seq_at(made)


def _gone_by(ran_at: Any) -> bool:
    """Whether its last run is older than what the log keeps (`events.KEEP_DAYS`)."""
    if not isinstance(ran_at, datetime):
        return False
    ran_at = ran_at if ran_at.tzinfo else ran_at.replace(tzinfo=timezone.utc)
    return _now() - ran_at > timedelta(days=events.KEEP_DAYS)


# Once a day a check on the log is checked against a full read: a change with no event is an
# error in the trace (the log is the truth only while every write goes through it).
AUDIT_EVERY = timedelta(days=1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# What the system writes on his rows with no event, never compared by the audit: a schedule's
# time and state move as it rings and repeats, a message to himself is opened when delivered
# (and leaves the pending ones it is read from), and his clock renders every time (compared as
# the instant it is).
_SCHEDULES = ("reminder", "message_to_future_self")
_TIMES = ("at", "due")


def _instant(value: Any) -> Any:
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return value
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def _his(row: Dict[str, Any]) -> Dict[str, Any]:
    """A row as only he changes it."""
    if row.get("kind") in _SCHEDULES:
        keep = ("id", "kind", "recurrence") if row["kind"] == "message_to_future_self" else (
            "id", "kind", "text", "recurrence")
        return {k: row[k] for k in keep if k in row}
    return {k: _instant(v) if k in _TIMES and v else v for k, v in row.items()}


def _audited(found: Any) -> Dict[str, Any]:
    if not isinstance(found, dict):
        return {}
    return {k: [_his(r) if isinstance(r, dict) else r for r in v]
            for k, v in found.items() if isinstance(v, list)}


def _audit(scope: Dict[str, Any], before: Dict[str, Any], found: Any, task_id: str) -> Dict[str, Any]:
    """Once a day: the rows that changed since the last full read and have no event in the log.
    What to keep for the next audit."""
    keep = {"audit_at": _now(), "audit_seen": found, "audit_cursor": events.last_seq()}
    at = before.get("audit_at")
    if at is None or before.get("audit_seen") is None:
        return keep
    if _now() - (at if at.tzinfo else at.replace(tzinfo=timezone.utc)) < AUDIT_EVERY:
        return {}
    diff = task_diff.compute(_audited(before.get("audit_seen")), _audited(found))
    logged = {e["row"] for e in _of(scope, events.since(before.get("audit_cursor") or 0))}
    # A schedule that left the pending ones rang or was delivered; one he removed is logged.
    gone = [r for r in diff["removed"] if r.get("kind") not in _SCHEDULES]
    missed = sorted({str(r.get("id")) for r in [*diff["added"], *gone,
                                                *(c["after"] for c in diff["changed"])]} - logged)
    if missed:
        logger.error("[tasks] task %s: changes with no event in the log: %s", task_id, missed)
        trace_store.note_error(f"changes with no event in the log: {', '.join(missed)}")
    return keep


def _page(url: str, spec: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """One page of a check: a listing by its links, else its words, without what moves by itself."""
    from app.brain import tools_browser
    from app.features import web_page
    if not tools_browser.offered(ctx.user_id):
        raise RuntimeError("the browser is not on for this account")
    try:
        page = web_page.read(url, user_id=ctx.user_id)
    except web_page.PageError as exc:
        why = f"the page could not be read: {exc.code}"
        if exc.code in _NO_PAGE:
            raise Unreadable(why, lang.say(f"page_{exc.code}", site=exc.site)) from None
        raise (Passing if exc.code in _PASSING_CODES else RuntimeError)(why) from None
    # Its model reads on from this page only as a turn does after one (`tools_browser`).
    tools_browser.task_read(ctx, page, str(spec.get("instructions") or ""))
    return web_page.for_compare(page)


def _probe(spec: Dict[str, Any], ctx: TurnCtx) -> Any:
    probe = spec.get("probe") or {}
    tool, args = probe.get("tool"), dict(probe.get("args") or {})
    if tool not in READ_TOOLS:
        raise ValueError(f"a task's check reads only: {tool!r} is not one of {READ_TOOLS}")
    if tool == "web_search":
        from app.features.research import web_results
        return {"results": web_results(str(args.get("query") or ""))}
    if tool == "page_read":
        from app.features import web_page
        return web_page.together([_page(url, spec, ctx) for url in tasks.pages_of(args) or [""]])
    result = tools.execute(tool, args, ctx)
    if result.get("broke"):
        raise RuntimeError(f"the check's tool {tool} broke")
    if not result.get("ok", True):
        # A source down, a table or a device gone: the check failed, it read nothing, and what
        # the tool says of that is no news.
        why = str(result.get("error") or result.get("reply") or "")
        if result.get("passing"):
            raise Passing(f"{tool} could not read now: {why}")
        raise Unreadable(f"{tool} could read nothing: {why}", str(result.get("reply") or ""))
    return result


def _kept(found: Any) -> Any:
    """The read as it is kept to compare with the next (JSON, dates as text)."""
    return json.loads(json.dumps(found, ensure_ascii=False, default=str))


def _text(resp: Any) -> str:
    return (resp.choices[0].message.content or "").strip()


def _think(doc: Dict[str, Any], spec: Dict[str, Any], diff: Dict[str, Any], before: Dict[str, Any],
           ctx: TurnCtx, uid: str) -> str:
    """The model's message on what changed, or NOTHING."""
    return _asked(doc, spec, _think_messages(spec, diff, before), ctx, uid)


def _asked(doc: Dict[str, Any], spec: Dict[str, Any], messages: List[Dict[str, Any]], ctx: TurnCtx,
           uid: str) -> str:
    """The model's answer, with the task's own tools, at most `MAX_STEPS` steps."""
    allowed = tasks.step_tools(spec)
    specs = [s for s in tools.openai_tools(uid) if s["function"]["name"] in allowed]
    for _ in range(MAX_STEPS):
        reply = _from_message(background.call(
            "task", messages, priority=background.SCHEDULED, user_id=uid, tools=specs or None,
            max_tokens=700, temperature=0.3).choices[0].message)
        if not reply.tool_calls:
            return reply.text or NOTHING
        messages.append({"role": "assistant", "content": reply.text or None, "tool_calls": [
            {"id": c.id, "type": "function",
             "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
            for c in reply.tool_calls]})
        for call in reply.tool_calls:
            result = tools.execute(call.name, call.args, ctx) if call.name in allowed else {
                "ok": False, "error": f"{call.name} is not one of this task's tools"}
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": json.dumps(result, ensure_ascii=False, default=str)})
    logger.warning("[tasks] task %s reached the step cap", _id(doc))
    return NOTHING


def _his_way(uid: str, spec: Dict[str, Any]) -> str:
    """What the task's model adds to its words: the skill it works by, its active version, read now
    (`tools_skills.method`), and his rules, which shape the message he gets as they shape a reply
    (the review judges, it keeps none)."""
    from app.brain import tools_skills
    from app.features.rules_store import rules_block
    way, mine = tools_skills.method(spec, uid), rules_block(uid)
    return ("\n" + way if way else "") + (f"\n\n{mine}" if mine else "")


def _think_messages(spec: Dict[str, Any], diff: Dict[str, Any], before: Dict[str, Any]) -> List[Dict[str, Any]]:
    from app.brain.persona import spoken_arabic
    from app.brain.tools_tasks import without_way
    from app.utils.user_profiles import current_user_id
    language = "English" if spec.get("lang") == lang.EN else spoken_arabic(current_user_id())
    return [
        {"role": "system", "content": _THINK.format(
            instructions=without_way(spec.get("instructions", "")),
            notify_when=without_way(spec.get("notify_when", "")),
            last=before.get("last_result") or "nothing yet", language=language, now=_clock())
         + _his_way(current_user_id() or "", spec)},
        {"role": "user", "content": json.dumps({"changed": task_diff.shown(diff)},
                                               ensure_ascii=False, default=str)}]


def _review(spec: Dict[str, Any], diff: Dict[str, Any], message: str, uid: str) -> str:
    from app.brain.persona import spoken_arabic
    from app.brain.tools_tasks import without_way
    language = "English" if spec.get("lang") == lang.EN else spoken_arabic(uid)
    return _text(background.call("task_review", [
        {"role": "system", "content": _REVIEW.format(
            instructions=without_way(spec.get("instructions", "")),
            notify_when=without_way(spec.get("notify_when", "")),
            language=language, now=_clock())},
        {"role": "user", "content": json.dumps({"changed": task_diff.shown(diff), "message": message},
                                               ensure_ascii=False, default=str)}],
        priority=background.SCHEDULED, user_id=uid, max_tokens=500, temperature=0)) or NOTHING


# What a report's model is handed at most of what the check read.
MAX_READ = 12000


def _report(doc: Dict[str, Any], spec: Dict[str, Any], found: Any, ctx: TurnCtx, uid: str) -> str:
    """A regular report's message, on what the check read now, changed or not; how things are, in
    a line of the code's, when the model says nothing."""
    from app.brain.persona import spoken_arabic
    language = "English" if spec.get("lang") == lang.EN else spoken_arabic(uid)
    said = _asked(doc, spec, [
        {"role": "system", "content": _REPORT.format(instructions=spec.get("instructions", ""),
                                                     language=language, now=_clock()) + _his_way(uid, spec)},
        {"role": "user", "content": json.dumps(found, ensure_ascii=False, default=str)[:MAX_READ]}], ctx, uid)
    return task_diff.describe(found) if said.strip() in ("", NOTHING) else said


def _submitted(doc: Dict[str, Any], spec: Dict[str, Any], diff: Dict[str, Any],
               before: Dict[str, Any]) -> Optional[str]:
    """The batch job its model step went as; None when it goes at once (urgent, told at its hour,
    batches off, or the submit failed)."""
    if spec.get("urgent") or tasks.hour_of(doc) or not background.batching(background.SCHEDULED):
        return None
    try:
        return background.call("task", _think_messages(spec, diff, before),
                               priority=background.SCHEDULED, as_batch=True,
                               max_tokens=700, temperature=0.3)
    except _BATCH_ERRORS as exc:  # Azure's boundary: the ordinary way now
        logger.warning("[tasks] task %s: batch not submitted (%s); run at once", _id(doc), exc)
        return None


class Passing(RuntimeError):
    """A check that failed for now: the site did not answer."""


class Unreadable(RuntimeError):
    """A check that reads nothing now or later: what it names is not there (``reply`` says so)."""

    def __init__(self, why: str, reply: str = ""):
        super().__init__(why)
        self.reply = reply


# A page's reasons that are of its address: it will never open.
_NO_PAGE = ("bad_url", "blocked", "private", "missing")
# A page's reasons that pass on their own (`web_page.PageError`).
_PASSING_CODES = ("unreachable", "daily_cap")
_PASSING = (Passing, APIConnectionError, RateLimitError, InternalServerError, CircuitOpenError,
            requests.RequestException, ConnectionError, TimeoutError)


def _failed(doc: Dict[str, Any], before: Dict[str, Any], exc: Exception) -> None:
    """A run that failed: three in a row pause the task and say so; a service or a site that is
    down for now only once it has been down for `PASSES_IN`."""
    failures = int(before.get("failures") or 0) + 1
    since = before.get("failing_since") if failures > 1 else None
    since = (since if since.tzinfo else since.replace(tzinfo=timezone.utc)) if isinstance(since, datetime) else _now()
    error = f"{type(exc).__name__}: {exc}"
    tasks.save_state(_id(doc), {"failures": failures, "failing_since": since, "last_error": error[:300]})
    logger.warning("[tasks] task %s failed (%d in a row): %s", _id(doc), failures, error)
    if failures >= FAILURES_TO_STOP and (not isinstance(exc, _PASSING) or _now() - since >= PASSES_IN):
        tasks.pause(_id(doc))
        tasks.save_state(_id(doc), {"gave_up": True})
        notify.deliver(_id(doc), str(doc.get("text") or ""),
                       lang.say("task_stopped", title=str(doc.get("text") or "")), lang.current())


def first_read(tool: str, args: Dict[str, Any], uid: str) -> tuple:
    """(where the log is, taken before the read; what the check reads now, None when it could not
    be read this time). `Unreadable` when there is nothing there to read."""
    spec = {"probe": {"tool": tool, "args": args}}
    at = events.last_seq()
    try:
        return at, _kept(_probe(spec, TurnCtx(user_id=uid, source="app", whole=True)))
    except Unreadable:
        raise
    except (ValueError, RuntimeError, OSError, KeyError, PyMongoError) as exc:
        logger.warning("[tasks] a new check could not read now: %s", exc)
        return at, None


def start(task_id: str, uid: str, read: Optional[tuple] = None) -> Any:
    """As it is made: one read (``read``, `first_read`, when it was taken already; a check on the
    log reads again, past the task's own making), kept as where the task starts (nothing told, no
    email), with where the log was before it, so whatever he adds after is the next run's news;
    what it read, or None when the check could not read (its first run at its time keeps the
    read, and reads the log from here)."""
    row = tasks.get(task_id)
    spec = dict((row or {}).get("payload") or {})
    probe = spec.get("probe") or {}
    tool, logged = str(probe.get("tool") or ""), _scope(spec) is not None
    try:
        at, found = (None if logged else read) or first_read(tool, dict(probe.get("args") or {}), uid)
    except Unreadable as exc:
        logger.warning("[tasks] task %s: could not read at its start: %s", task_id, exc)
        at, found = events.last_seq(), None
    if logged:
        tasks.save_state(task_id, {"cursor": at, "audit_at": _now(), "audit_cursor": at})
    if found is None:
        return None
    tasks.save_state(task_id, {"fingerprint": fingerprint(found, tool), "last_seen": found,
                               "failures": 0, **_seen(row or {}, found, None),
                               **({"audit_seen": found} if logged else {})})
    return found


def _sites(found: Any, orders: bool = False) -> List[str]:
    """The sites a page check read (`web_page.together`); with ``orders``, those whose page gives orders."""
    from app.features.web_page import site_of
    if not isinstance(found, dict):
        return []
    one = [found["url"]] if found.get("url") else []
    urls = (found.get("warned", one if found.get("warning") else []) if orders else found.get("pages", one))
    return list(dict.fromkeys(site_of(str(u)) for u in urls))


def _seen(doc: Dict[str, Any], found: Any, before: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """For a «new only» task, what it has seen so far (`task_diff.remember`)."""
    if tasks.changes_of(doc) != tasks.NEW:
        return {}
    return {"seen_keys": task_diff.remember(found, (before or {}).get("seen_keys"), _now())}


def _still_his(doc: Dict[str, Any], uid: str) -> bool:
    """Whether the task may still tell: not stopped with everything, paused or deleted since its
    run began (a run asks a model and the web, and takes a while)."""
    from app.features import stop_all
    row = tasks.get(_id(doc))
    return row is not None and row.get("status") != "paused" and not stop_all.stopped(uid)


def run(doc: Dict[str, Any], uid: str) -> Optional[str]:
    """One run of a due task, in the current tenant: the id of what it delivered, or None."""
    from app.utils import flags

    if not flags.on(SWITCH, uid):
        return None
    from app.brain import tools_skills
    from app.features import stop_all
    if stop_all.stopped(uid):
        # The emergency stop: nothing runs, and that is no failure.
        return None
    if allowance.over(uid):
        # It waits for the new month, and goes on from where it was: no failure either.
        logger.info("[tasks] task %s waits: the month's allowance is used", _id(doc))
        return None
    if tasks.to_his_hour(doc):
        # Made before a daily summary was checked at its own hour: it runs then, from now on.
        return None
    spec = dict(doc.get("payload") or {})
    before = tasks.state(_id(doc))
    # The check reads the whole of what it reads (a list past the chat's thirty rows).
    ctx = TurnCtx(user_id=uid, source="app", whole=True)
    tool = str((spec.get("probe") or {}).get("tool") or "")
    with lang.using(spec.get("lang") or lang.for_user(uid), uid), \
            trace_store.background(uid, "task", task_id=_id(doc)):
        try:
            message, found, seen, diff, direct, listed = None, None, None, None, False, None
            coded = None        # the message when the code wrote it
            report = tasks.changes_of(doc) == tasks.REPORT
            cursor = before.get("cursor")
            if report:
                cursor = events.last_seq() if _scope(spec) is not None else cursor
                found = _kept(_probe(spec, ctx))
                seen = fingerprint(found, tool)
                message = coded = _report(doc, spec, found, ctx, uid)
            elif before.get("batch_id"):
                # A batch this task submitted: its answer, once Azure has it.
                try:
                    message = background.collect("task", before["batch_id"], user_id=uid)
                except _BATCH_ERRORS as exc:  # Azure's boundary: the ordinary way now
                    logger.warning("[tasks] task %s: batch %s failed (%s); run at once",
                                   _id(doc), before["batch_id"], exc)
                    direct = True
                else:
                    if message is None:
                        return None
                    found, seen = before.get("batch_found"), before.get("batch_fingerprint")
                    diff, cursor = before.get("batch_diff") or {}, before.get("batch_cursor", cursor)
                tasks.save_state(_id(doc), {"batch_id": None})
            if message is None:
                found = _kept(_probe(spec, ctx))
                seen = fingerprint(found, tool)
                scope = _scope(spec)
                logged = scope is not None
                if logged and cursor is None:
                    cursor = _where_it_starts(doc, before)
                if logged and cursor is not None and _gone_by(before.get("ran_at")):
                    # Paused past what the log keeps: a hole in it is never told as news.
                    at = events.last_seq()
                    tasks.save_state(_id(doc), {"fingerprint": seen, "last_seen": found, "failures": 0,
                                                "cursor": at, "audit_at": _now(), "audit_seen": found,
                                                "audit_cursor": at, "ran_at": _now()})
                    title = str(doc.get("text") or "")
                    return notify.deliver(_id(doc), title, lang.say("task_restarted", title=title),
                                          lang.current(), state=task_diff.describe(found))
                if (not logged and before.get("last_seen") is None) or (logged and cursor is None):
                    # Its first run, or an old task's first on the log: where it starts,
                    # nothing told.
                    tasks.save_state(_id(doc), {"fingerprint": seen, "last_seen": found, "failures": 0,
                                                "ran_at": _now(), **_seen(doc, found, before),
                                                **({"cursor": events.last_seq(), "audit_at": _now(),
                                                    "audit_seen": found, "audit_cursor": events.last_seq()}
                                                   if logged else {})})
                    return None
                if logged:
                    audit = _audit(scope, before, found, _id(doc))
                    if audit:
                        tasks.save_state(_id(doc), audit)
                    log = events.since(cursor)
                    cursor = log[-1]["seq"] if log else cursor
                    diff = task_diff.from_events(_of(scope, log))
                    diff["numbers"] = task_diff.compute(before.get("last_seen"), found)["numbers"]
                elif seen == before.get("fingerprint"):
                    tasks.save_state(_id(doc), {"failures": 0})
                    return None
                else:
                    diff = task_diff.compute(before["last_seen"], found)
                if tasks.changes_of(doc) == tasks.NEW:
                    diff = task_diff.only_new(diff, before.get("seen_keys"))
                # A listing's items are told by the code, linked in the email: never the model's words.
                listed = task_diff.page_items(diff) if tool == "page_read" and not task_diff.empty(diff) else None
                from app.brain.tools_tasks import _every
                message = (NOTHING if task_diff.empty(diff) else
                           task_diff.page_body(listed, lang.say("sep").join(_sites(found)), _every(tasks.every_minutes(doc) or 1),
                                               tasks.changes_of(doc) == tasks.NEW) if listed else task_diff.template(diff))
                coded = message
                if listed and (_review(spec, diff, message, uid) or NOTHING).strip() == NOTHING:
                    # The model only says whether its items are worth telling him, never in its words.
                    message = NOTHING
                if message is None:
                    job = None if direct else _submitted(doc, spec, diff, before)
                    if job:
                        tasks.save_state(_id(doc), {"batch_id": job, "batch_fingerprint": seen,
                                                    "batch_found": found, "batch_diff": diff,
                                                    "batch_cursor": cursor, "failures": 0})
                        return None
                    message = _think(doc, spec, diff, before, ctx, uid)
                    if (message or NOTHING).strip() != NOTHING:
                        message = _review(spec, diff, message, uid)
            elif not report and (message or NOTHING).strip() != NOTHING:
                message = _review(spec, diff, message, uid)
            message = message or NOTHING
        except Exception as exc:  # noqa: BLE001 — a task's run is a background edge: it counts
            if _still_his(doc, uid):
                _failed(doc, before, exc)
            return None
        if not _still_his(doc, uid):
            # He stopped, paused or deleted it as it ran: nothing is told, and what it found is
            # the next run's, when there is one.
            return None
        if message not in (coded, NOTHING) and not task_diff.faithful(
                message, diff, before.get("last_seen"), found):
            # The model names what did not change: never sent.
            logger.warning("[tasks] task %s: a message naming what did not change was held back", _id(doc))
            message = NOTHING
        # What it saw now, and where it stopped in the log, is where the next run starts,
        # whatever was told.
        state = {"fingerprint": seen, "last_seen": found, "failures": 0, "ran_at": _now(),
                 **({"cursor": cursor} if cursor is not None else {}), **_seen(doc, found, before)}
        if message.strip() == NOTHING:
            tasks.save_state(_id(doc), state)
            return None
        notes: List[str] = []
        if tools_skills.lost(spec, uid):
            notes.append(lang.say("task_skill_gone"))
        sites = _sites(found) if tool == "page_read" else []
        site = lang.say("sep").join(sites)
        if sites:
            # Where it came from, and a page that tries to give orders: told with the result.
            if listed or not all(s in message for s in sites):
                notes.append(lang.say("sources_line", sites=site))
            notes += [lang.say("page_warning", site=s) for s in _sites(found, orders=True)]
        delivered = notify.deliver(_id(doc), str(doc.get("text") or ""), "\n\n".join([message, *notes]),
                                   lang.current(), state="" if report else task_diff.describe(found),
                                   items=listed, notes=notes, site=site)
        # Kept and told first, then where the next run starts: a result that could not be kept is
        # the next run's to tell (told twice at worst, never lost).
        tasks.save_state(_id(doc), {**state, "last_result": message})
        # His face, with no sound: worried for an urgent task, curious for the rest (`face_events`).
        face_events.on(uid, "urgent" if spec.get("urgent") else "result")
        return delivered
