"""What a fill tells him: its question or its end, in the chat he asked from and on his phone
(`_tell`), and the words for each way a fill or a search can end (`told`). Split from
`browser_job`, which runs the fill."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional

from pymongo.errors import PyMongoError

from app import config
from app.db import get_db
from app.features import browser_door
from app.features.browser_agent import MAX_STEPS, NUDGES, STEP_S
from app.features.browser_ask import HOLD_S
from app.features.browser_job import (
    AGENT_RUN_S, MORE_PAGES, RUN_S, TRUST, TRUST_ID, UNTRUSTED, trust_question,
)
from app.features.browser_store import BROWSE, DONE, HANDED, HELD, STOPPED, _coll, get

logger = logging.getLogger(__name__)


def _in_words(error: str) -> str:
    """A fault as he can read it: a page that never answered, a browser that did not start or that
    dropped; any other as it was kept (`browser_job._fault`)."""
    from app.brain import lang
    kind = str(error).split(":")[0]
    if kind.endswith("TimeoutError"):
        return lang.say("fault_timeout")
    if kind != "DriverError":
        return error
    return lang.say("fault_browser" if any(w in error for w in ("went away", "machine failed", "too much")) else "fault_no_browser")


def _forget_question(row: Optional[Dict[str, Any]]) -> None:
    """A fill that ended takes its question with it: an old yes answers nothing, and the
    question is not asked again of a fill that is gone."""
    from app.brain import confirm, pending
    thread, uid = str((row or {}).get("thread_id") or ""), str((row or {}).get("user_id") or "")
    if not row or not thread or not uid:
        return
    held = pending.load(thread, uid, get_db())
    if held and any(str(row["_id"]) in (s.get("ids") or []) for s in held.get("steps") or []):
        pending.save(thread, uid, get_db(), confirm.following(held), held)


def _tell_as(user_id: str, job_id: str) -> None:
    """A fill that ended away from his request (a restart, a holder gone) told in his chat, as
    he is: from a thread or a signal handler that has no tenant of its own."""
    from app.utils.user_profiles import active_user_profile_context, as_user
    if not user_id:
        return
    with active_user_profile_context(as_user(user_id)):
        row = get(job_id)
        if row and row.get("thread_id"):
            try:
                _tell(row)
            except (PyMongoError, RuntimeError, OSError):
                logger.warning("[browser] a fill's end was not told", exc_info=True)


def asked(row: Dict[str, Any]) -> str:
    """A held fill's question as his chat and the live view both say it: what she did, then what
    will be sent and whether to send it."""
    from app.brain import confirm, lang
    did = [lang.say("fill_held", site=row.get("site", ""))] if row.get("summary") else []
    return "\n".join([*did, confirm.question(question(row))])


def _tell(row: Dict[str, Any]) -> None:
    """A detached fill tells him what came of it in the chat he asked from (its question there,
    which his next message answers, or its result), in what she remembers of that chat, and on
    his phone; never as a task's result."""
    from app.api.conversations_api import drop_progress, say_in
    from app.brain import confirm, lang, pending, stm
    uid, thread = str(row.get("user_id") or ""), str(row.get("thread_id") or "")
    coll = _coll()
    try:
        # Each state is told once, whoever gets there first (the caller giving up, the fill itself).
        claimed = coll is not None and coll.find_one_and_update(
            {"_id": str(row.get("_id") or row.get("id")), "told": {"$ne": row.get("status")}},
            {"$set": {"told": row.get("status")}}) is not None
    except PyMongoError:
        logger.warning("[browser] could not mark a fill told", exc_info=True)
        claimed = False
    if not claimed:
        return
    with lang.using(row.get("lang") or lang.AR):
        if row["status"] == HELD:
            summary = question(row)
            held = confirm.with_step(None, "page_fill", row.get("args") or {}, summary, ids=[row["id"]])
            pending.save(thread, uid, get_db(), held, None)
            body = asked(row)
        elif row.get("reason") == TRUST and row.get("hosts"):
            held = confirm.with_step(None, "page_fill", row.get("args") or {}, trust_question(row),
                                     ids=[TRUST_ID + str(row["id"])], destructive=False)
            pending.save(thread, uid, get_db(), held, None)
            body = confirm.ask(held)
        else:
            body = told(row)
        if thread:
            # A page still open is his to watch: the app's button under her message.
            job = str(row.get("_id") or row.get("id"))
            # An ended one too: «خليني أشوف» shows why it ended, its steps and its last look.
            watch = {"job": job}
            say_in(get_db(), uid, thread, body, live=watch)
            # Its progress line has said all it could: what came of it stands in its place.
            drop_progress(get_db(), uid, thread, job)
            # And in what she remembers of that chat (`stm`), so his next message there reads it:
            # on 16 Dec 2026 a search's hotels were only on his screen, and «شو صار معك» ran the
            # whole search again.
            stm.save(thread, uid, "", body, via="background")
        _push(uid, body)


def _push(uid: str, body: str) -> None:
    from app.features import jobs
    jobs.push(uid, body, "browser")


# Why a fill stopped, by the gate or at his yes, as told to him.
_TOLD = {"moved": "fill_moved", "unsent": "fill_unsent", "orders": "fill_orders", "cost": "fill_cost",
         "steps": "fill_steps", "loop": "fill_loop", "more": "fill_more", "no_answer": "fill_no_answer"}


# Why the gate stopped a job (`browser_gate`): each told as itself, with the host it was about.
_GATE_STOPS = ("leak", "socket", "uncovered")


# Why a search ended short of an answer, as told to him.
_SEARCH_SHORT = ("cost", "steps", "slow", "step_slow", "loop", "more")


def _told_search(row: Dict[str, Any]) -> str:
    """What came of a search on a site: what it read there, or why there is nothing."""
    from app.brain import browser_guard, lang
    status, site, reason = row.get("status"), row.get("site", ""), row.get("reason") or ""
    if status == DONE and row.get("result"):
        return lang.say("browse_done", site=site, body=answer(row))
    if status == STOPPED:
        return lang.say("browse_stopped", site=site)
    if status == HANDED:
        return lang.say("fill_handed", site=site)
    if reason in (browser_guard.PASSWORD, browser_guard.CARD, browser_guard.CAPTCHA, browser_guard.PAYMENT):
        return browser_guard.told(reason, site)
    if reason in browser_door.WHY:
        return lang.say(reason, site=site)
    if reason == "not_found":
        why = answer({"result": row.get("why")})
        # «ما لقيت» alone is no reason: it is what the sentence already says.
        return lang.say("browse_not_found", site=site, why=why) if len(why.split()) > 3 else lang.say("browse_none", site=site)
    if reason in _GATE_STOPS:
        return lang.say(f"browse_{reason}", site=site, host=row.get("host") or lang.say("another_site"))
    if reason == "orders":
        return lang.say("browse_orders", site=site)
    if reason in _SEARCH_SHORT:
        return lang.say("browse_short", site=site, why=_limit(row))
    if reason == "unfinished":
        return lang.say("browse_none", site=site)
    if reason in ("restart", "lost"):
        return lang.say(f"fill_{reason}", site=site)
    if row.get("error"):
        return lang.say("browse_broke", site=site, error=_in_words(row["error"]))
    return lang.say("browse_failed", site=site, reason=reason or status or "?")


# Marks a model writes for bold or italics: a screen that shows plain text shows them raw.
_MARKS = re.compile(r"\*\*|__|(?<!\w)\*(?=\S)|(?<=\S)\*(?!\w)")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
# «above 8» in his words: an item at exactly 8 is not past it.
_ABOVE = re.compile(r"(?:above|over|more than|greater than|higher than|أكثر من|اكثر من|أكتر من|اكتر من|فوق|أعلى من|اعلى من)"
                    r"\s*(\d+(?:[.,]\d+)*)", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# «8,000», «1,299.50»: a comma before three digits parts the thousands, any other is a decimal's.
_THOUSANDS = re.compile(r",(?=\d{3}(?!\d))")
_ITEM_NO = re.compile(r"^\s*\d+[.)]\s+")


def _value(said: str) -> Optional[float]:
    try:
        return float(_THOUSANDS.sub("", said).replace(",", "."))
    except ValueError:            # a date, a version: «12.5.2027»
        return None


def answer(row: Dict[str, Any]) -> str:
    """A search's answer as he reads it: no marks, and a line when an item is exactly at the bound
    he asked to be past («above 8» and an 8.0), so it is never given as if it were past it."""
    from app.brain import lang
    body = _MARKS.sub("", str(row.get("result") or ""))
    bound = _ABOVE.search(str(row.get("goal") or "").translate(_DIGITS))
    if not bound:
        return body
    limit = _value(bound.group(1))
    if limit is None:
        return body
    at = [line for line in body.splitlines()
          if any(_value(n) == limit for n in _NUMBER.findall(_ITEM_NO.sub("", line.translate(_DIGITS))))]
    if not at:
        return body
    return body + "\n" + lang.say("browse_at_bound", n=lang.number(len(at)), bound=lang.number(bound.group(1)))


def _limit(row: Dict[str, Any]) -> str:
    """Which of its limits a job reached, with the limit itself, in his language."""
    from app.brain import lang
    reason = row.get("reason") or ""
    if reason == "cost":
        return lang.say("limit_cost", usd=_usd(config.SANDY_BROWSER_FILL_USD))
    if reason == "steps":
        return lang.say("limit_steps", steps=lang.number(MAX_STEPS))
    if reason == "slow":
        return lang.say("limit_slow", minutes=lang.number(int(row.get("limit_s") or AGENT_RUN_S) // 60))
    if reason == "step_slow":
        return lang.say("limit_step_slow", seconds=lang.number(STEP_S))
    if reason == "loop":
        return lang.say("limit_loop")
    return lang.say("limit_more", pages=lang.number(MORE_PAGES))


def _usd(amount: float) -> str:
    """A cost cap as he reads it: «$0.75»."""
    return f"${amount:.2f}"


def question(row: Dict[str, Any]) -> str:
    """What his yes to a held fill does: the form sent with these details, or, on a page with
    nothing to fill, the button pressed, by its own words."""
    from app.brain import lang
    site, button = row.get("site", ""), str(row.get("action") or "")
    if row.get("summary"):
        return lang.say("fill_summary", site=site, fields=row["summary"])
    if button and not button.startswith(site) and "/" not in button:
        return lang.say("fill_press", site=site, button=button)
    return lang.say("fill_press_plain", site=site)


def told(row: Dict[str, Any]) -> str:
    """What came of a fill, in his language."""
    from app.brain import browser_guard, lang
    status, site = row.get("status"), row.get("site", "")
    if row.get("mode") == BROWSE:
        return _told_search(row)
    if status == DONE:
        return lang.say("fill_done", site=site)
    if status == STOPPED and row.get("his"):
        # The page he took over closed (his stop, the gate's, or its time).
        return lang.say("fill_his_closed", site=site)
    if status == STOPPED and row.get("reason") == "expired":
        # As long as it waited: less than `HOLD_S` when the session was ending (`_hold_s`).
        waited = int(row.get("waited_s") or HOLD_S)
        return lang.say("fill_expired", site=site, minutes=lang.number(max(1, round(waited / 60))))
    if status == STOPPED:
        return lang.say("fill_stopped", site=site)
    if status == HANDED and row.get("reason") == browser_guard.PAYMENT:
        return lang.say("fill_to_pay", site=site)
    if status == HANDED and row.get("summary") and row.get("back_to") != HELD:
        # A fill-only site's page, filled and handed to him.
        return lang.say("fill_only", site=site, fields=row["summary"])
    if status == HANDED:
        return lang.say("fill_handed", site=site)
    reason = row.get("reason") or ""
    if reason == "needs" and row.get("asked"):
        return row["asked"]
    if reason in browser_door.WHY:
        return lang.say(reason, site=site)
    if reason == "site_refused":
        if row.get("why"):
            return lang.say("fill_site_said", site=site, why=row["why"])
        if row.get("http"):
            return lang.say("fill_site_refused", site=site, code=lang.number(row["http"]))
        return lang.say("fill_site_refused_plain", site=site)
    if reason == TRUST:
        return lang.say("fill_trust_why", site=site, hosts=lang.say("sep").join(row.get("hosts") or []))
    if reason == UNTRUSTED:
        from app.brain import tools_browser
        return lang.say("fill_untrusted", site=site, hosts=lang.say("sep").join(row.get("hosts") or []),
                        link=tools_browser.site_link(site))
    if reason in ("restart", "lost") and row.get("his"):
        return lang.say("fill_his_closed", site=site)
    if reason in ("restart", "lost") and row.get("maybe_sent"):
        return lang.say("fill_maybe_sent", site=site)
    if reason in ("restart", "lost"):
        return lang.say(f"fill_{reason}", site=site)
    if reason == "slow":
        # The limit it passed: the fast path's or the agent's.
        return lang.say("fill_slow", site=site, minutes=lang.number(int(row.get("limit_s") or RUN_S) // 60))
    if reason == "step_slow":
        return lang.say("fill_step_slow", site=site, seconds=lang.number(STEP_S))
    if reason == "steps":
        return lang.say("fill_steps", site=site, steps=lang.number(MAX_STEPS))
    if reason == "cost":
        return lang.say("fill_cost", site=site, usd=_usd(config.SANDY_BROWSER_FILL_USD))
    if reason == "unfinished":
        return lang.say("fill_unfinished", site=site, times=lang.number(NUDGES))
    if reason in _GATE_STOPS:
        return lang.say(f"fill_{reason}", site=site, host=row.get("host") or lang.say("another_site"))
    if reason in _TOLD:
        return lang.say(_TOLD[reason], site=site)
    if reason in (browser_guard.PASSWORD, browser_guard.CARD, browser_guard.CAPTCHA, browser_guard.PAYMENT):
        return browser_guard.told(reason, site)
    if row.get("error"):
        # Never only «something went wrong»: the error itself, in its own words (`_fault`).
        return lang.say("fill_broke", site=site, error=_in_words(row["error"]))
    return lang.say("fill_failed", site=site, reason=reason or status or "?")
