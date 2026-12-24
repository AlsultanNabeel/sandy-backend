"""What he sees of a fill or a search, behind «خليني أشوف»: its steps as they are taken and its last
look at the page, both sealed on its row, the job as the app shows it, Steel's live view of its
page, and the page taken over by him or given back."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from pymongo.errors import PyMongoError

from app.features.browser_sessions import STOP_S
from app.features.browser_store import APPROVED, HANDED, HELD, OPEN, RUNNING, _coll, _now, _save, _state, get

logger = logging.getLogger(__name__)

# What he can see of a job after it ends, behind «خليني أشوف» (since 15 Dec 2026, when a fill stopped
# and nothing showed what it had done): its last `LOG_STEPS` steps, each what it did and on which
# page, never a value typed (`_logged`), and its last look at the page as a JPEG (`shot`), never of
# a page with a password or card field, a payment page or a captcha (`_look`). Both go with the row.
LOG_STEPS = 30
SHOT_QUALITY = 50
# A look as a step begins is given this long, so it never eats the step's own time (`STEP_S`).
LOOK_S = 3


def _logged(job_id: str, act: str, what: str = "", page: str = "") -> None:
    """One step of a job, for what he sees of it later: what it did (``act``, a word of the code's,
    and ``what``, the element's or field's own name, never what was typed in it) and on which
    page (host and path, never its query). Sealed, the last `LOG_STEPS` kept."""
    from app.utils.ltm_crypto import encrypt_field
    coll = _coll()
    if coll is None or not job_id:
        return
    entry = {"at": _now().isoformat(), "act": act, "what": str(what or "")[:60], "page": _page_of(page)}
    try:
        coll.update_one({"_id": str(job_id)},
                        {"$push": {"log": {"$each": [encrypt_field(json.dumps(entry))], "$slice": -LOG_STEPS}}})
    except PyMongoError:
        logger.warning("[browser] could not log a step of %s", job_id, exc_info=True)


def _page_of(url: str) -> str:
    """A page as the log names it: its host and path, never its query or fragment."""
    if not url:
        return ""
    where = urlsplit(str(url))
    return f"{where.hostname or ''}{where.path or ''}"[:120]


def _log_of(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A job's steps as `_logged` kept them, oldest first."""
    from app.utils.ltm_crypto import decrypt_field
    out = []
    for sealed in row.get("log") or []:
        try:
            out.append(json.loads(decrypt_field(sealed)))
        except (ValueError, TypeError):
            continue
    return out


async def _look(job_id: str, client, tab: str, checked: bool = False) -> None:
    """The page as it is now, kept on the job as its last look: never a page with a password or
    card field, a payment page or a captcha (``checked`` when `browser_guard.forbidden` was just
    asked of it). A look that fails keeps the one before."""
    from app.brain import browser_guard
    from app.integrations import browser_cdp
    if not checked and browser_guard.forbidden(
            json.loads(await browser_cdp.evaluate(client, tab, browser_guard.SNAPSHOT_JS) or "{}")):
        return
    taken = await browser_cdp.within(client.send.Page.captureScreenshot(
        params={"format": "jpeg", "quality": SHOT_QUALITY}, session_id=tab))
    data = (taken or {}).get("data") if isinstance(taken, dict) else None
    if data:
        _save(job_id, shot=data, shot_at=_now())


# What a look at the page can fail with (a session gone, a call past its time, an odd answer).
_LOOK_FAULTS = (asyncio.TimeoutError, OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError)


async def _last_look(job_id: str, client, tab: Optional[str]) -> None:
    """The page as the job ended, before its session closes; nothing when it cannot be had."""
    if client is None or not tab:
        return
    try:
        await asyncio.wait_for(_look(job_id, client, tab), STOP_S)
    except _LOOK_FAULTS:
        # A last look never stops a job from closing.
        logger.info("[browser] no last look at %s", job_id)


def shot(job_id: str) -> Optional[bytes]:
    """A job's last look at the page as a JPEG; None with none."""
    import base64
    row = get(job_id)
    if not row or not row.get("shot"):
        return None
    try:
        return base64.b64decode(row["shot"])
    except (ValueError, TypeError):
        return None


def _note(name: str, args: Dict[str, Any], ok: bool = True) -> None:
    """One action on the page, on the run's trace."""
    from app.features import trace_store
    trace_store.note_tool(name, args, {"ok": ok})


_TAGS = frozenset({"button", "a", "input", "div", "span", "select", "textarea", "label", "img", "li", "option"})


def view(job_id: str) -> Optional[Dict[str, Any]]:
    """A fill as the live view shows it: whether it is open, the conversation it was asked from,
    and the question it waits on, word for word as the chat asked it (``ask``: its question to
    send, or the fields it needs), in his language; None when it is not his."""
    from app.features import browser_told
    from app.brain import confirm, lang
    row = get(job_id)
    if not row:
        return None
    ask = None
    with lang.using(row.get("lang") or lang.AR):
        if row.get("status") == HELD and not row.get("closed_at"):
            ask = {"kind": "confirm", "text": confirm.question(
                lang.say("fill_summary", site=row.get("site", ""), fields=row.get("summary") or ""))}
        elif row.get("reason") == "needs" and row.get("asked"):
            ask = {"kind": "needs", "text": row["asked"]}
        is_open = row.get("status") in OPEN and not row.get("closed_at")
        # What he sees of it after: why it ended, in its own words, its steps and its last look.
        ended = None if is_open else browser_told.told(row)
        steps = [{"at": s.get("at", ""), "did": _did(s), "page": s.get("page", "")} for s in _log_of(row)]
    return {"id": row["_id"], "site": row.get("site", ""), "status": row.get("status"),
            "open": is_open, "thread": row.get("thread_id") or "", "ask": ask,
            "ended": ended, "steps": steps, "shot": bool(row.get("shot"))}


def _did(step: Dict[str, Any]) -> str:
    """One logged step as he reads it, in his language; one logged with its tag («button») is bare."""
    from app.brain import lang
    act, what = step.get("act") or "", step.get("what") or ""
    what, key = ("" if what.lower() in _TAGS else what), f"log_{act}"
    if key not in lang.PHRASES:
        return lang.say("log_other", act=act, what=what).strip()
    return lang.say(f"{key}_bare") if not what and f"{key}_bare" in lang.PHRASES else lang.say(key, what=what)


def take_over(job_id: str) -> bool:
    """«خليني أكمّل أنا»: the agent stops before its next step and the page is his."""
    for _ in range(3):                        # her question, or its end, may come between the two
        row = _state(job_id)
        if row.get("status") not in OPEN or row.get("closed_at"):
            return False
        # His from now: what he sends to the site goes (`_handing`). Where it was is kept, for
        # `give_back` (a second take-over of a page already his leaves that as it is).
        back = {} if row.get("his") or row.get("status") == APPROVED else {"back_to": row.get("status")}
        if _save(job_id, was=row["status"], status=HANDED, his=True, **back):
            return True
    return False


def give_back(job_id: str) -> bool:
    """«رجّع التحكم لساندي»: a page he took over goes back to where it was: a question waiting
    for his yes still waits, work she was doing goes on from where the page is. Taken in one
    write, once: only a page that is his and still open."""
    coll, row = _coll(), get(job_id)
    if coll is None or not row:
        return False
    try:
        return coll.find_one_and_update(
            {"_id": str(job_id), "status": HANDED, "his": True, "closed_at": None},
            {"$set": {"status": row.get("back_to") or RUNNING, "his": False, "updated_at": _now(),
                      "beat_at": _now()}}) is not None
    except PyMongoError:
        logger.warning("[browser] could not give %s back", job_id, exc_info=True)
        return False


def live_url(job_id: str, control: bool) -> Optional[str]:
    """Steel's view of the session, to watch (or, after `take_over`, to drive)."""
    row = get(job_id)
    if not row or row.get("status") not in OPEN or row.get("closed_at") or not row.get("live"):
        return None
    joiner = "&" if "?" in row["live"] else "?"
    flags = "interactive=true&showControls=true" if control else "interactive=false&showControls=false"
    return f"{row['live']}{joiner}{flags}"
