"""A fill: browser-use fills a form for him in a Steel session of his own, and nothing is sent
without his yes (behind the `browser` switch).

`sandy_browser_jobs`, one row per fill under its user, kept a day (TTL on `expire_at`):

  {site, url, goal, args, status, steel_id, live, action, summary, why, reason, hosts, thread_id,
   lang, detached, told, his, changes, changed, beat_at, closed_at, created_at, updated_at, expire_at}

with `live` (Steel's view of the session, which has no protection of its own), `summary` and
`why` sealed (`ltm_crypto`). `start` opens the session and runs the fill: our own gate goes on
first (`brain/browser_gate`, the safety net; no gate, no fill), his sign-in to the site goes in
(`browser_sites`), the page opens, and browser-use's agent works on it with our model
(`brain/browser_llm`), the site's own domains only, no frame of another site, at most `MAX_STEPS`
steps. The question is on the action: before a click on what sends (`_SENDS_JS`: a form's submit,
a button that names a send) or an Enter in a field, the agent stops (`_Asking`), and the fill
holds the page as it is, the gate still on it, for his yes (`HELD`, with what he filled read
back from the page and `action`, what would be clicked). His yes (`submit`) makes that real click
or Enter on the same element of the same page (`_act`), and the page that answers is the result.
Before each step it stops for the emergency stop, his taking over, or a field it must never touch
(`brain/browser_guard`); the gate stops it at once (`on_breach`). Every action on the page is a
tool on the run's trace (its own background row). The caller waits `WAIT_S` at most; a fill still
running then is `detached`, and once it stops its question is left on his chat (`pending`) and
its result goes out like a task's (`notify.deliver`). A fill that could not get through its page
while the page's scripts called other hosts the gate blocked ends asking him whether she may talk
to them for this site (`TRUST`, `hosts`, `_trusting`); his yes keeps them (`browser_sites.trust`)
and starts it again (`tools_browser._send`), his no is kept too (`browser_sites.refuse`), so a host
is asked about once per site; one he refused ends the fill told so (`UNTRUSTED`).

A search on a site (`BROWSE`, `tools_browser.page_browse`) is the same agent in the same session
under the same gate, asked to find what he wants there, not to fill a form: it types the words of
his request, picks from lists and calendars, filters, sorts and opens result pages on that site,
and ends with what it read (`result`, sealed), told to him as the page's words. It never types a
value of his (an email, a phone number, a card, a password), never signs in with his sign-in to the
site, and never clicks what would commit him (`_COMMITS_JS`: book, reserve, pay, buy, order, sign
in, sign up, subscribe, accept, agree, send): such a click is refused and the agent told to finish
with what it has. The gate lets the site's own requests go (`browser_gate.Gate.browsing`), so a
search goes without his yes; nothing of his is on the page for it to carry.

This file begins a job and drives it to its end. Its row is `browser_store`, its Steel session
`browser_sessions`, the page `browser_page`, the two ways it fills `browser_fast` and `browser_agent`,
the question and his yes `browser_ask`, what he sees of it `browser_view`, and what he is told of it
`browser_told`.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Dict, Iterable, Optional
from urllib.parse import urlsplit

from pymongo.errors import PyMongoError

from app import config
from app.db import get_db
from app.features import allowance
from app.features.browser_agent import NUDGES, STEP_S, _agent
from app.features.browser_ask import _asked_again, _breach, _first, _hold
from app.features.browser_fast import _fast
from app.features.browser_page import LOAD_S, _filled_now
from app.features.browser_sessions import (
    CLOSE_S, HOLDER, STOP_S, _HELD, _HELD_LOCK, _beating, _release, _session_left, _shut, _spent,
)
from app.features.browser_store import (
    APPROVED, BROWSE, COLLECTION, DONE, FAILED, FILL, HANDED, HELD, KEEP, RUNNING, STOPPED, WAIT_S,
    _HOLDING, _coll, _now, _on_her_face, _save, _state, get,
)
from app.features.browser_view import _last_look, _logged, _note
from app.utils import timed
from app.utils.tenant_db import scoped_for

logger = logging.getLogger(__name__)

# How often a fill in the background writes in his chat where it is (never spoken, never pushed).
PROGRESS_S = 20
# A fill's own work, its time waiting for his yes aside: three minutes for the form read and
# filled at once (`FAST`); once the agent takes the page, six minutes in all, the fast part
# counted in (a form in steps needs more than three), each of its steps within
# `browser_agent.STEP_S`. Past any of them it stops, its session closes, and he is told the limit
# it passed.
RUN_S = 3 * 60
AGENT_RUN_S = 6 * 60
# A page handed to him stays open, the gate on it, this long at most.
HANDED_S = 5 * 60
# A yes that only opened the next page of an order (a checkout's details) lets her go on, this
# many times in one fill.
MORE_PAGES = 2
# A fill that ended so, while the page's scripts called other hosts the gate blocked, asks him
# once whether she may talk to them for this site, at most `TRUST_ASKED` of them; the question
# names its fill as `TRUST_ID` + its id, so no other question's yes can keep a host.
TRUST, TRUST_ID, TRUST_ASKED = "trust", "trust:", 3
# A fill that ended so on hosts he already said no to for the site: not asked again, told why.
UNTRUSTED = "untrusted"
TRUST_AFTER = ("slow", "step_slow", "steps", "unfinished", "needs")


class Busy(RuntimeError):
    """No fill now: ``code`` says why (`lang` phrase «fill_<code>», «page_daily_cap»)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# Fills run on a pool of their own, never on the shared workers: a held fill keeps its thread
# while it waits for his yes. Its size is the server's limit for this process.
_POOL = ThreadPoolExecutor(max_workers=max(1, config.SANDY_BROWSER_FILLS), thread_name_prefix="SandyFill")
_SLOTS = threading.BoundedSemaphore(max(1, config.SANDY_BROWSER_FILLS))


# The versions a fill was proven on: it leans on the insides of browser-use (its tools' `act`, events, element
# lookup; the label is ours, `scripts/vendor_browser_use.py`) and of cdp-use (the gate). Pinned in requirements.txt.
PROVEN = {"browser-use": "0.13.14+sandy.1", "cdp-use": "1.4.5"}


def _proven() -> bool:
    import importlib.metadata
    try:
        found = {name: importlib.metadata.version(name) for name in PROVEN}
    except importlib.metadata.PackageNotFoundError:
        return False
    if found != PROVEN:
        logger.error("[browser] no fill: the libraries are %s, proven on %s", found, PROVEN)
        return False
    return True


def _admitted(job_id: str, user_id: str, began: datetime) -> None:
    """Busy unless this fill, already written down, is within his limit and the server's,
    counted with every fill written before it (by when, then by id): two begun at once never both
    get past a limit, whichever process they are on."""
    from app.blocks import _base
    held = {"status": {"$in": [*_HOLDING, HANDED]}, "closed_at": None,
            **_base.written_before(job_id, began)}
    db = get_db()
    try:
        if scoped_for(db, user_id, COLLECTION).count_documents(held) >= config.SANDY_BROWSER_FILLS_EACH:
            raise Busy("busy")
        # Across every account and every process of the server.
        if db[COLLECTION].count_documents(held) >= config.SANDY_BROWSER_FILLS:
            raise Busy("busy_server")
    except PyMongoError:
        logger.warning("[browser] could not count the open fills", exc_info=True)
        raise Busy("busy_server") from None


def _on_pool(job_id: str, user_id: str) -> None:
    def run():
        # `_run` tells every failure of its own; its slot is given back whatever happened.
        try:
            _run(job_id, user_id)
        finally:
            _SLOTS.release()
    try:
        _POOL.submit(contextvars.copy_context().run, run)
    except RuntimeError:
        # The process is ending: its pools take no more work («cannot schedule new futures after
        # interpreter shutdown»). The fill never begins: its slot given back, its session closed
        # now, never left to the sweep, and it ends as a restart, told as one.
        _SLOTS.release()
        _save(job_id, status=FAILED, reason="restart")
        _release(get(job_id) or {"_id": job_id}, timeout=CLOSE_S)
        logger.warning("[browser] a fill begun while the process ends never ran")


def start(args: Dict[str, Any], *, user_id: str, thread_id: str, language: str,
          said: Iterable[str] = (), name: str = "", mode: str = FILL) -> str:
    """A fill of ``args`` ({url, goal, details}) begun; its id. ``said`` are his own words, and
    ``name`` his own name: the only values it may write (`fill_values.his_values`). Raises Busy
    past a limit and SteelError when no session could be opened. It counts on the day's browser
    calls. A search (``mode`` `BROWSE`) is given none of his values: it types only his request."""
    from app.brain import fill_values
    from app.blocks import _base
    from app.features import web_page
    from app.integrations import steel_client
    url = web_page.check_url(str(args.get("url") or ""), session=True)
    if not _proven():
        raise Busy("unproven")
    if allowance.over(user_id):
        raise Busy(allowance.CODE)
    if not web_page.take_call(user_id):
        raise Busy("daily_cap")
    coll = _coll()
    if coll is None or get_db() is None:
        raise RuntimeError("no tenant")
    if not _SLOTS.acquire(blocking=False):
        raise Busy("busy_server")
    said = [str(m) for m in said if m] if mode != BROWSE else []
    name = name if mode != BROWSE else ""
    # Written down first, then counted with those before it: the limits hold for two at once.
    job_id, now = _base.new_id(), _now()
    try:
        coll.insert_one({"_id": job_id, "site": web_page.site_of(url), "url": url,
                         "goal": str(args.get("goal") or ""), "mode": BROWSE if mode == BROWSE else FILL,
                         "args": {k: args[k] for k in ("url", "goal", "details") if k in args},
                         "status": RUNNING, "steel_id": None, "thread_id": thread_id, "lang": language,
                         "detached": False, "beat_at": now, "closed_at": None, "created_at": now,
                         "began_us": _base.began_us(now),
                         "updated_at": now, "expire_at": now + KEEP})
        _admitted(job_id, user_id, now)
        session = steel_client.create_session()
        if not _save(job_id, steel_id=session["id"], live=session["debug_url"],
                     values=json.dumps(fill_values.his_values(said, name), ensure_ascii=False),
                     said=json.dumps([*said, *([f"name: {name}"] if name else [])], ensure_ascii=False)):
            # Not written down, no one could close it: closed now, not a quarter of an hour later.
            steel_client.release(session["id"])
            raise steel_client.SteelError("its session could not be kept")
    except BaseException:
        _SLOTS.release()
        try:
            coll.delete_one({"_id": job_id})
        except PyMongoError:
            logger.warning("[browser] could not drop a fill that never began", exc_info=True)
        raise
    _on_pool(job_id, user_id)
    _on_her_face()
    return job_id


def detach(job_id: str) -> None:
    """Its caller stopped waiting: once it stops, it tells him itself."""
    from app.features import browser_told
    _save(job_id, detached=True)
    row = get(job_id)
    if row and row.get("status") not in (RUNNING, APPROVED):
        browser_told._tell(row)


def _run(job_id: str, user_id: str) -> None:
    row = get(job_id) or {}
    with _HELD_LOCK:
        _HELD[job_id] = {"row": row, "user_id": user_id}
    _save(job_id, holder=HOLDER)
    try:
        _drive_and_tell(job_id, user_id, row)
    finally:
        with _HELD_LOCK:
            _HELD.pop(job_id, None)


def _drive_and_tell(job_id: str, user_id: str, row: Dict[str, Any]) -> None:
    from app.features import browser_told
    from app.brain import browser_gate
    from app.errors import SandyError
    from app.features import trace_store
    from openai import OpenAIError
    with trace_store.background(user_id, "browser_fill", keep=True):
        try:
            # Its session is closed in there, before the gate comes off it.
            outcome = _ran(_drive(row, user_id))
        except browser_gate.GateError as exc:
            outcome = {"status": FAILED, "reason": "gate", "error": _fault(exc)}
        # A browser call past `browser_cdp.CALL_S` (asyncio.TimeoutError, an OSError) is a fault,
        # never the fill's own time, which `_drive` tells itself.
        except (*browser_gate._WIRE_ERRORS, AttributeError, LookupError, PyMongoError, OpenAIError, SandyError) as exc:
            logger.warning("[browser] a fill failed: %s", type(exc).__name__)
            outcome = {"status": FAILED, "reason": "broke", "error": _fault(exc)}
        _save(job_id, **_ending(job_id, outcome))
        final = get(job_id)
        browser_told._forget_question(final)
        if final and (final.get("detached") or final.get("reason") == "expired" or final.get("his")):
            # A question let go, or a page he took over that closed, is told where he asked,
            # whoever waited for it.
            browser_told._tell(final)


# What a browser call past its own time is told as: a fault, never the fill's time (`_drive`).
CALL_FAULT = "TimeoutError: the browser did not answer a call in time"


def _fault(exc: BaseException) -> str:
    """What went wrong, for him: the error's kind and the first line of its message, an address
    cut to its host (an address can carry what was typed), 120 characters at most."""
    first = (str(exc).strip().splitlines() or [""])[0]
    first = re.sub(r"https?://([^/\s?#]+)\S*", r"\1", first)
    return f"{type(exc).__name__}: {first}"[:120] if first else type(exc).__name__


def _ran(work):
    """``work`` on a loop of its own, closed once it ends whatever is left on it: what is still
    running is cancelled and given `STOP_S`, never waited on for good. browser-use's event bus,
    cut mid-step by its time limit, swallows its cancel and polls on (bubus `_get_next_event`), and
    `asyncio.run` waited on it: on Steel, 6 Dec 2026, a fill stayed «running» past its time,
    its end never told."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(work)
    finally:
        try:
            left = asyncio.all_tasks(loop)
            for task in left:
                task.cancel()
            if left:
                _, stuck = loop.run_until_complete(asyncio.wait(left, timeout=STOP_S))
                if stuck:
                    logger.warning("[browser] a fill's loop closed with %d tasks that would not stop", len(stuck))
            loop.run_until_complete(timed.wait_for(loop.shutdown_asyncgens(), STOP_S))
        except (asyncio.TimeoutError, RuntimeError):
            logger.warning("[browser] a fill's loop did not close cleanly", exc_info=True)
        finally:
            asyncio.set_event_loop(None)
            loop.close()


def _ending(job_id: str, outcome: Dict[str, Any]) -> Dict[str, Any]:
    """What a fill ended as: his stop or his taking over, unless it was done or failed first."""
    now = get(job_id) or {}
    if now.get("status") in (STOPPED, HANDED) and outcome.get("status") not in (DONE, FAILED):
        return {"status": now["status"]}
    return outcome


async def _watching(job_id: str, user_id: str, stopped: asyncio.Event) -> None:
    """While the agent works: the emergency stop, his «no» or his taking over cuts the step it is
    on at once, not only before its next one."""
    from app.features import stop_all
    while not stopped.is_set():
        await asyncio.sleep(0.5)
        if _state(job_id).get("status") in (STOPPED, HANDED) or stop_all.stopped(user_id):
            stopped.set()


# A search's ends that say it read nothing he asked for.
NOTHING_READ = ("not_found", "unfinished")


async def _drive(row: Dict[str, Any], user_id: str) -> Dict[str, Any]:
    from app.brain import browser_gate, browser_gate_urls, browser_guard
    from app.features import browser_door, browser_sites, web_page, page_hidden
    from app.integrations import browser_cdp, driver_link, steel_client
    client, beat = None, asyncio.ensure_future(_beating(row["_id"]))
    driver_link.begin(row["_id"], row["steel_id"])
    tab: Optional[str] = None
    outcome: Dict[str, Any] = {"status": FAILED, "reason": "broke"}
    try:
        client = await browser_cdp.connect(steel_client.connect_url(row["steel_id"]))
        gate = browser_gate.Gate(row["site"], trusted=browser_sites.trusted(row["site"]))
        browsing = row.get("mode") == BROWSE
        gate.browsing = browsing
        stopped = asyncio.Event()
        asked: Dict[str, Any] = {}
        gate.on_breach = lambda why: stopped.set()
        # On a site she only fills, a value of hers to it is failed, never held for a yes.
        gate.asks = browser_sites.level(row["site"]) == browser_sites.SUBMIT

        def on_hold(held: Dict[str, Any]) -> None:
            # What the agent's click or key made is held (answered with nothing already): the
            # agent stops, and he is asked; his yes makes that same action again (`_act`).
            where, action = urlsplit(held["url"]), held.get("action") or {}
            asked.update(kind=action.get("kind") or "request", target=action.get("target"),
                         node=action.get("node"), session=gate.sessions.get(action.get("target")) or held["session"],
                         label=f"{where.hostname}{where.path}", filled=gate.filled,
                         request=(held["method"], held["url"]))
            _note("browser_asked", {"site": row["site"], "element": asked["label"]})
            _logged(row["_id"], "asked", asked["label"])
            stopped.set()
        gate.on_hold = on_hold
        for part in re.split(r"[,،;\n]", str(row.get("args", {}).get("details") or "")):
            gate.watch(part.split(":", 1)[-1].strip())
        await browser_gate.install(client, gate)
        tab = await browser_cdp.first_page(client)
        if not browsing:
            # A search never uses his sign-in to the site: it reads the site as anyone would.
            await browser_cdp.apply_state(client, tab, browser_sites.session(row["site"]))
        await browser_cdp.goto(client, tab, row["url"], LOAD_S)
        _note("browser_open", {"site": row["site"]})
        _logged(row["_id"], "open", page=row["url"])
        why = browser_guard.forbidden(json.loads(await browser_cdp.evaluate(client, tab, browser_guard.SNAPSHOT_JS) or "{}"))
        if why:
            _note("browser_forbidden", {"site": row["site"], "why": why}, ok=False)
            outcome = {"status": FAILED, "reason": why}
            return outcome
        shut = await browser_door.closed(row, gate, client, tab)
        if shut:
            outcome = shut
            return outcome
        # Read as the browser drew it: hidden words that give orders stop the fill before any step.
        seen = web_page.extract(str(await browser_cdp.evaluate(client, tab, page_hidden.MARK_HIDDEN_JS) or ""), row["url"])
        if web_page.warned(seen):
            _note("browser_orders", {"site": row["site"]}, ok=False)
            outcome = {"status": FAILED, "reason": "orders"}
            return outcome
        left = float(min(AGENT_RUN_S, _session_left(row)))
        waiting, fast, more = False, not browsing, 0
        while True:
            if not waiting:
                watch = asyncio.ensure_future(_watching(row["_id"], user_id, stopped))
                told = asyncio.ensure_future(_progressing(row["_id"]))
                began, cap, limit = time.monotonic(), left, AGENT_RUN_S
                try:
                    # Its own work: `AGENT_RUN_S` in all, however often he hands the page back. The
                    # form read and filled at once first, within `RUN_S`; the agent for what that
                    # does not take, within what is left.
                    outcome = None
                    if fast:
                        cap, limit = min(left, float(RUN_S)), RUN_S
                        outcome = await _first(FAST(row, gate, client, tab, user_id, asked), stopped, cap)
                    fast = False
                    if outcome is None and not asked and not stopped.is_set():
                        cap, limit = left, AGENT_RUN_S
                        outcome = await _first(AGENT(row, gate, client, tab, user_id, asked), stopped,
                                               left - (time.monotonic() - began))
                except asyncio.TimeoutError:
                    # Past its limit, or a browser call past its own `CALL_S` within it (a fault,
                    # never told as the fill's time): nothing it held is asked.
                    asked.clear()
                    outcome = {"status": FAILED, "reason": "broke", "error": CALL_FAULT}
                    if time.monotonic() - began >= cap:
                        outcome = {"status": FAILED, "reason": "slow", "limit_s": limit}
                finally:
                    left -= time.monotonic() - began
                    watch.cancel()
                    told.cancel()
                done_early = (outcome and outcome.get("status") == DONE and not asked
                              and not (browsing and outcome.get("result")))
                if done_early and not browsing and int(row.get("nudged") or 0) < NUDGES and not stopped.is_set() \
                        and gate.breach is None and not gate.backends() and left > STEP_S \
                        and _spent(row) < config.SANDY_BROWSER_FILL_USD:
                    # It called itself done with nothing asked: told to press the final send, which
                    # asks him (`_NUDGE`), up to `NUDGES` times, each from the page as it is now and
                    # within the fill's time and cost, before it is told unfinished. Not when the
                    # page's scripts were blocked on another host: that is asked as trust instead.
                    row["nudged"] = int(row.get("nudged") or 0) + 1
                    _note("browser_nudged", {"site": row["site"], "time": row["nudged"]})
                    _logged(row["_id"], "nudged")
                    continue
                if done_early:
                    # The agent stopped with nothing sent: its own words are never told as a result
                    # (a search's are its result: what it read on the page).
                    outcome = {"status": FAILED, "reason": "unfinished"}
            if gate.breach is None and asked:
                # A request held stopped the agent the same way: from here only a breach stops it.
                stopped.clear()
                outcome = await _hold(row, gate, client, tab, asked, stopped, user_id, again=waiting)
            waiting = False
            for method, url in gate.blocked:
                _note("browser_blocked", {"method": method, "site": browser_gate_urls.root_of(url)}, ok=False)
            if gate.breach is not None:
                _note("browser_gate_stop", {"site": row["site"], "why": gate.breach}, ok=False)
                outcome = _breach(gate)
            outcome = _ending(row["_id"], outcome or {"status": STOPPED})
            if outcome.get("status") == HANDED:
                before = await _filled_now(client, tab) if asked else []
                outcome = await _handing(row, gate, stopped, user_id)
                if outcome.get("status") == HELD and asked:
                    # What he typed himself while the question waited is what it asks about now.
                    await _asked_again(row, gate, asked, before, await _filled_now(client, tab))
            if outcome.get("status") in (HELD, APPROVED) and asked:
                # He gave the page back while his yes was awaited: the same question still waits.
                waiting = True
                continue
            if outcome.get("more"):
                # His yes opened the next page of the order: she goes on there, at most `MORE_PAGES`.
                more += 1
                row["steps_used"] = 0
                if more > MORE_PAGES:
                    return {"status": FAILED, "reason": "more"}
                gate.next_page()
                # Its next question is told again, though the first was (`_tell` tells a state once).
                _save(row["_id"], was=APPROVED, status=RUNNING, action="", told=None)
                _note("browser_next_page", {"site": row["site"], "page": more})
                left = min(left, _session_left(row))
                asked.clear()
                stopped.clear()
                continue
            if outcome.get("reason") in NOTHING_READ and browsing:
                # The page it ended on may be a refusal that came after the first page.
                outcome = await browser_door.closed(row, gate, client, tab, wait_s=0) or outcome
            if outcome.get("status") != RUNNING:
                # A search is never begun again as a fill: it is not asked about other hosts.
                return outcome if browsing else _trusting(row, gate, outcome)
            # He gave the page back (`give_back`): she goes on from where it is.
            left = min(left, _session_left(row))
            if left <= 0:
                return _trusting(row, gate, {"status": FAILED, "reason": "slow", "limit_s": AGENT_RUN_S})
            _note("browser_given_back", {"site": row["site"]})
            gate.go_on()
            asked.clear()
            stopped.clear()
    finally:
        # Whatever stopped it (a leak, the emergency stop, an error, its end, a handed page's
        # time): its last look kept, then Steel closes the session, and only then does the gate
        # come off it.
        driver_link.end(row["_id"])
        await _last_look(row["_id"], client, tab)
        await _shut(row)
        beat.cancel()
        if client is not None:
            await browser_cdp.closing(client.stop(), STOP_S, "gate connection")


def _trusting(row: Dict[str, Any], gate, outcome: Dict[str, Any]) -> Dict[str, Any]:
    """A fill that could not get through its page (`TRUST_AFTER`) while the page's scripts called
    other hosts the gate blocked, or a script, a style or a font from a new site once she wrote:
    it ends asking him about them (`TRUST`, `hosts`). Never a fill a gate stopped, and never a host
    a value of his was stopped on (`gate.to_trust`)."""
    from app.features import browser_sites
    if outcome.get("status") != FAILED or outcome.get("reason") not in TRUST_AFTER:
        return outcome
    met = [h for h in gate.to_trust() if browser_sites.trustable(h, row["site"])]
    # He is asked once per host and site: a host he said no to there is not asked about again.
    said_no = set(browser_sites.refused(row["site"]))
    hosts = [h for h in met if h not in said_no][:TRUST_ASKED]
    if hosts:
        _note("browser_trust_asked", {"site": row["site"], "hosts": hosts})
        return {"status": FAILED, "reason": TRUST, "hosts": hosts}
    if met:
        # Only hosts he refused stood in its way: told so, with where to change his mind.
        return {"status": FAILED, "reason": UNTRUSTED, "hosts": met[:TRUST_ASKED]}
    return outcome


def trust_question(row: Dict[str, Any]) -> str:
    """His question of a fill that ended on other hosts, in his language: what she asks first,
    why said before it (`confirm.question`)."""
    from app.brain import lang
    hosts = lang.say("sep").join(row.get("hosts") or [])
    return "\n".join([lang.say("fill_trust_ask", site=row.get("site", ""), hosts=hosts),
                      lang.say("fill_trust_why", site=row.get("site", ""), hosts=hosts)])


async def _progressing(job_id: str) -> None:
    """While a fill in the background works: one short line in the chat he asked from, where it
    is (`state_line`), looked at about every `PROGRESS_S` and rewritten in place only when it
    changed, until its end is told (`_tell`); written only, never spoken nor pushed."""
    from app.api.conversations_api import drop_progress, say_in
    from app.brain import lang
    await asyncio.sleep(WAIT_S)               # the reply that said it goes on is the first word
    said = ""
    while True:
        await asyncio.sleep(PROGRESS_S)
        now = get(job_id) or {}
        if now.get("status") != RUNNING:
            return
        if now.get("detached") and now.get("thread_id"):
            with lang.using(now.get("lang") or lang.AR):
                line = (lang.say("browse_progress", site=now.get("site", "")) if now.get("mode") == BROWSE
                        else lang.say("fill_progress", site=now.get("site", ""), where=_where(now)))
            if line != said and say_in(get_db(), str(now.get("user_id") or ""), now["thread_id"], line,
                                       live={"job": job_id}, progress=job_id):
                said = line
                if (get(job_id) or {}).get("status") != RUNNING:
                    # It ended while this was written: its end is told, so the line goes again.
                    drop_progress(get_db(), str(now.get("user_id") or ""), now["thread_id"], job_id)
                    return


def _where(row: Dict[str, Any]) -> str:
    """Where a running fill is, in words: the field it is on, when known, its label kept short."""
    from app.brain import lang, task_diff
    field = task_diff.short((row.get("progress") or {}).get("field"))
    return lang.say("fill_where_field", field=field) if field else ""


def state_line(row: Dict[str, Any]) -> str:
    """A fill's real state, in a line of his language, as its row says it."""
    from app.features import browser_told
    from app.brain import lang
    status, site = row.get("status"), row.get("site", "")
    if row.get("mode") == BROWSE and status == RUNNING:
        return lang.say("browse_state_running", site=site)
    if status in (RUNNING, APPROVED):
        return lang.say("fill_state_running", site=site, where=_where(row))
    if status == HELD:
        return lang.say("fill_state_held", site=site)
    if status == HANDED:
        return lang.say("fill_state_handed", site=site)
    return browser_told.told(row)


async def _handing(row: Dict[str, Any], gate, stopped: asyncio.Event, user_id: str) -> Dict[str, Any]:
    """A page handed to him: open, the gate still on it, until he is done with it (his stop),
    the gate stops it, or `HANDED_S` is up. Once he takes it over (`his`), what he sends to the
    site goes; nothing of his ever goes to another."""
    from app.features import stop_all
    stopped.clear()
    deadline = time.monotonic() + max(0.0, min(float(HANDED_S), _session_left(row)))
    while time.monotonic() < deadline and not stopped.is_set():
        now = _state(row["_id"])
        if now.get("status") in (RUNNING, HELD, APPROVED) and not now.get("closed_at") and not stop_all.stopped(user_id):
            gate.his = False                  # given back: hers again, under the gate as before
            return {"status": now["status"]}
        if now.get("status") != HANDED or now.get("closed_at") or stop_all.stopped(user_id):
            return {"status": STOPPED if now.get("status") in (HANDED, STOPPED) else now.get("status") or STOPPED}
        gate.his = bool(now.get("his"))
        await asyncio.sleep(0.5)
    if gate.breach is not None:
        _note("browser_gate_stop", {"site": row["site"], "why": gate.breach}, ok=False)
        return _breach(gate)
    return {"status": HANDED}


# The fill itself, a seam the tests replace.
AGENT = _agent
FAST = _fast


