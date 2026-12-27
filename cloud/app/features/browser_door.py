"""Whether a site opened at all for her browser (`browser_job._drive`).

A site that refuses automated browsers answers with a refusal, a check that the visitor is no
robot, or an empty page, and the agent then wandered on a blank screen and told him it was blank
(27 Dec 2026: mostaql.com answered 403, amazon.eg a robot check, both the same with and without
our gate). It is said plainly and nothing is tried to get around it: no other browser name, no
second way in. A page still being drawn is waited for; the trace keeps what the site answered and
which hosts our own gate blocked, so a blank of ours is told from a refusal of theirs."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

from app.features.browser_store import FAILED
from app.features.browser_view import _note

REFUSED, ROBOT, BLANK = "door_refused", "door_robot", "door_blank"
WHY = (REFUSED, ROBOT, BLANK)
# How long a page with nothing on it is given to draw itself.
DRAW_S = 10
# A refusal's page is a few words; a longer one is a page, whatever its status.
THIN = 600
_REFUSALS = (401, 403, 406, 429, 451, 503)
# What the page shows: the status its site answered, its words, what else is drawn on it, and
# whether it carries a known robot check's marks.
LOOK_JS = """(() => {
  const nav = performance.getEntriesByType("navigation")[0] || {};
  const seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  const body = document.body;
  return {status: nav.responseStatus || 0, words: body ? body.innerText.trim().length : 0,
    drawn: [...document.querySelectorAll("a[href], input, select, textarea, button, img, canvas, video, iframe, svg")].filter(seen).length,
    robot: /awswaf|aws-waf|bm-verify|_cf_chl|cf-challenge|px-captcha|captcha-delivery|datadome/i.test(document.documentElement.outerHTML)};
})()"""


def shut(look: Any) -> Optional[str]:
    """Why a page is no page to read (`WHY`), by what it shows; None when it is one."""
    if not isinstance(look, dict) or "words" not in look:
        return None
    words, status = int(look["words"] or 0), int(look.get("status") or 0)
    blank = not words and not look.get("drawn")
    if look.get("robot") and (blank or (words < THIN and status in (202, *_REFUSALS))):
        return ROBOT
    if status in _REFUSALS and words < THIN:
        return REFUSED
    return BLANK if blank else None


async def closed(row: Dict[str, Any], gate, client, tab: str, wait_s: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """How the job ends when the site did not open for her; None when its page is there to read."""
    from app.brain import browser_gate_urls
    from app.integrations import browser_cdp
    deadline = time.monotonic() + (DRAW_S if wait_s is None else wait_s)
    while True:
        look = await browser_cdp.evaluate(client, tab, LOOK_JS)
        why = shut(look)
        if why is None:
            return None
        if time.monotonic() >= deadline:
            break
        await asyncio.sleep(0.5)
    _note("browser_door", {"site": row["site"], "why": why, "status": look.get("status"),
                           "blocked": sorted({browser_gate_urls.root_of(url) for _, url in gate.blocked})[:10]}, ok=False)
    return {"status": FAILED, "reason": why}
