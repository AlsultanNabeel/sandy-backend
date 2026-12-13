"""Pieces the app shows under a chat reply (`parts` on the stream's last event and on
/api/agent), behind the `chat_parts` switch.

Design note (13 Dec 2026). The reply stays Markdown the model wrote; the parts are what the
code already holds after the turn, so nothing in them is the model's guess and none costs a
model call or a fetch:

- chart: the spending a `recall` or `summarize` worked out (`spending.by_category`, the
  server's sums over every expense of the range) and a `table_query` that grouped its rows
  (`groups`, the table code's numbers). Two points at least, `MAX_POINTS` at most, or none.
- callout: this month's spending past 80% of his limit, from the numbers `remember` read for
  its own note (`ctx.artifacts["budget"]`). Said by the code, in the turn's language.
- link: every https link in the final reply, its title only when the reply's own Markdown
  gave one, its site its host. No page is fetched.
- action: only what the app can already do. «تراجع» mirrors `undo` (`POST /api/undo`), and a
  held yes/no question gets two buttons that send «اه» / «لا» as his message, read by the
  same `confirm.read` as typed words. A pick of rows gets none: the question lists them.

Every part goes through `clean` last: a strict shape per type, unknown keys dropped, every
string and count capped, a bad part dropped whole. With the switch off or no part, the key
is absent and the app is as before. The voice path never builds them.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

from app.brain import confirm, lang
from app.brain.ctx import TurnCtx
from app.utils import flags

SWITCH = "chat_parts"

MAX_PARTS = 8
MAX_OF = {"callout": 2, "chart": 2, "link": 3, "action": 3}
MAX_POINTS = 12
MIN_POINTS = 2
TEXT_MAX = 280
TITLE_MAX = 80
LABEL_MAX = 40
UNIT_MAX = 12
URL_MAX = 2048
LINK_TITLE_MAX = 120
SITE_MAX = 80
SEND_MAX = 20

TONES = ("info", "warn", "done")
CHART_KINDS = ("bar", "line")
DOS = ("undo", "send")
_TURN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
# A Markdown link first, so its words are its title; then a bare https link.
_MD_LINK = re.compile(r"\[([^\]\n]{1,200})\]\((https://[^\s)]+)\)")
_BARE = re.compile(r"https://[^\s<>()\[\]«»\"']+")
_TRAILING = ".,،؛;:!?؟'\""
# What a `table_query` grouped with, whose numbers mean something on a chart.
_CHART_OPS = ("sum", "count", "avg", "min", "max")


def on(user_id: str) -> bool:
    return flags.on(SWITCH, user_id)


def build(ctx: TurnCtx, text: str, *, pending: Optional[Dict[str, Any]] = None,
          undo: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """The turn's parts, cleaned, from what its tools handed back. Never raises past a bad
    result: one that cannot be read gives no part."""
    raw: List[Dict[str, Any]] = []
    raw += _callouts(ctx)
    raw += _charts(ctx.results)
    raw += _links(text)
    raw += _actions(pending, undo)
    return clean(raw)


# ── what the tools handed back ───────────────────────────────────────────────

def _callouts(ctx: TurnCtx) -> List[Dict[str, Any]]:
    budget = ctx.artifacts.get("budget")
    if not isinstance(budget, dict):
        return []
    spent, limit = _num(budget.get("spent")), _num(budget.get("limit"))
    if spent is None or not limit or spent < limit * 0.8:
        return []
    key = "part_budget_over" if spent >= limit else "part_budget_near"
    return [{"type": "callout", "tone": "warn",
             "text": lang.say(key, spent=lang.number(_round(spent)), limit=lang.number(_round(limit)))}]


def _charts(results: Iterable[Tuple[str, Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """The last spending read and the last grouped table query of the turn, each its own chart."""
    spending = grouped = None
    for name, result in results:
        if not isinstance(result, dict) or not result.get("ok"):
            continue
        if name in ("recall", "summarize") and isinstance(result.get("spending"), dict):
            spending = result["spending"]
        elif name == "table_query" and isinstance(result.get("groups"), list):
            grouped = result
    out = []
    if spending is not None:
        chart = _spending_chart(spending)
        if chart:
            out.append(chart)
    if grouped is not None:
        chart = _table_chart(grouped)
        if chart:
            out.append(chart)
    return out


def _spending_chart(spending: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    by = spending.get("by_category")
    if not isinstance(by, dict):
        return None
    points = [{"label": _category(k), "value": v} for k, v in by.items() if _num(v) is not None]
    if not MIN_POINTS <= len(points) <= MAX_POINTS:
        return None
    points.sort(key=lambda p: -p["value"])
    return {"type": "chart", "kind": "bar", "title": lang.say("part_spending_title"), "points": points}


def _table_chart(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if result.get("op") not in _CHART_OPS:
        return None
    points = []
    for g in result["groups"]:
        if not isinstance(g, dict):
            return None
        key, value = g.get("key"), _num(g.get("value"))
        if value is None or isinstance(key, bool) or not isinstance(key, (str, int, float)):
            # A group with no key or no number would be a bar made up: no chart at all.
            return None
        points.append({"label": str(key), "value": value})
    if not MIN_POINTS <= len(points) <= MAX_POINTS:
        return None
    name, by = str(result.get("name") or ""), str(result.get("by") or "")
    title = lang.say("part_table_title", table=name, by=by) if by else name
    return {"type": "chart", "kind": "bar", "title": title, "points": points}


def _links(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for m in _MD_LINK.finditer(text or ""):
        url = m.group(2).rstrip(_TRAILING)
        if url not in seen:
            seen.add(url)
            out.append({"type": "link", "url": url, "title": m.group(1).strip()})
    for m in _BARE.finditer(_MD_LINK.sub(" ", text or "")):
        url = m.group(0).rstrip(_TRAILING)
        if url not in seen:
            seen.add(url)
            out.append({"type": "link", "url": url})
    for part in out:
        host = urlsplit(part["url"]).hostname or ""
        if host:
            part["site"] = host[4:] if host.startswith("www.") else host
    return out


def _actions(pending: Optional[Dict[str, Any]], undo: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(pending, dict) and pending.get("action") != confirm.CHOOSE:
        for key in ("part_yes", "part_no"):
            said = lang.say(key)
            out.append({"type": "action", "do": "send", "label": said, "text": said})
    if isinstance(undo, dict) and undo.get("turn"):
        out.append({"type": "action", "do": "undo", "label": lang.say("part_undo"), "turn": undo["turn"]})
    return out


# ── the strict shape ─────────────────────────────────────────────────────────

def clean(parts: Any) -> List[Dict[str, Any]]:
    """Only well-formed parts, each with only its own keys, capped per type and in all."""
    if not isinstance(parts, list):
        return []
    out: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for p in parts:
        if not isinstance(p, dict):
            continue
        kind = p.get("type")
        checker = _CHECKS.get(kind) if isinstance(kind, str) else None
        good = checker(p) if checker else None
        if good is None or counts.get(kind, 0) >= MAX_OF[kind]:
            continue
        counts[kind] = counts.get(kind, 0) + 1
        out.append(good)
        if len(out) >= MAX_PARTS:
            break
    return out


def _text(value: Any, cap: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:cap] if value else None


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _round(value: float) -> Any:
    value = round(value, 2)
    return int(value) if value == int(value) else value


def _callout(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    text = _text(p.get("text"), TEXT_MAX)
    if p.get("tone") not in TONES or not text:
        return None
    return {"type": "callout", "tone": p["tone"], "text": text}


def _chart(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = _text(p.get("title"), TITLE_MAX)
    points = p.get("points")
    if p.get("kind") not in CHART_KINDS or not title or not isinstance(points, list):
        return None
    if not MIN_POINTS <= len(points) <= MAX_POINTS:
        return None
    kept = []
    for pt in points:
        label = _text(pt.get("label"), LABEL_MAX) if isinstance(pt, dict) else None
        value = _num(pt.get("value")) if isinstance(pt, dict) else None
        if label is None or value is None:
            return None
        kept.append({"label": label, "value": _round(value)})
    out = {"type": "chart", "kind": p["kind"], "title": title, "points": kept}
    unit = _text(p.get("unit"), UNIT_MAX)
    if unit:
        out["unit"] = unit
    return out


def _safe_url(url: Any) -> Optional[str]:
    if not isinstance(url, str) or len(url) > URL_MAX or any(c.isspace() for c in url):
        return None
    try:
        split = urlsplit(url)
        host = split.hostname
    except ValueError:
        return None
    # https only, a real host, no login in it («https://bank.com@evil.io» reads as bank.com).
    if split.scheme != "https" or not host or "." not in host or "@" in split.netloc:
        return None
    return url


def _link(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    url = _safe_url(p.get("url"))
    if not url:
        return None
    out: Dict[str, Any] = {"type": "link", "url": url}
    title = _text(p.get("title"), LINK_TITLE_MAX)
    site = _text(p.get("site"), SITE_MAX)
    if title:
        out["title"] = title
    if site:
        out["site"] = site
    return out


def _action(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    label = _text(p.get("label"), LABEL_MAX)
    if not label or p.get("do") not in DOS:
        return None
    if p["do"] == "undo":
        turn = p.get("turn")
        if not isinstance(turn, str) or not _TURN.match(turn):
            return None
        return {"type": "action", "do": "undo", "label": label, "turn": turn}
    # A send is his yes or no and nothing else: the words the confirm reader takes as one.
    said = _text(p.get("text"), SEND_MAX)
    if not said or confirm.answer(said) not in ("yes", "no"):
        return None
    return {"type": "action", "do": "send", "label": label, "text": said}


_CHECKS = {"callout": _callout, "chart": _chart, "link": _link, "action": _action}


def _category(key: str) -> str:
    """An expense category in his language, as his pages name it; one of his own as it is."""
    phrase = f"board_category_{key}"
    return lang.say(phrase) if phrase in lang.PHRASES else str(key)
