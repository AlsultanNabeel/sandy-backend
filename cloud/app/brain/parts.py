"""Pieces the app shows under a chat reply (`parts` on the stream's last event and on
/api/agent), behind the `chat_parts` switch.

Design note (13 Dec 2026). The reply stays Markdown the model wrote; the parts are what the
code already holds after the turn, so nothing in them is the model's guess and none costs a
model call or a fetch:

- chart: the spending a `recall` or `summarize` worked out (`spending.by_category`, the
  server's sums over every expense of the range), only when his message asks about spending or
  the reply says one of those sums, its title naming the time and its unit the currency; and a
  `table_query` that grouped its rows (`groups`, the table code's numbers). Two points at least, `MAX_POINTS` at most, or none.
- callout: this month's spending past 80% of his limit, from the numbers `remember` read for
  its own note (`ctx.artifacts["budget"]`). Said by the code, in the turn's language.
- link: every https link in the final reply, its title only when the reply's own Markdown
  gave one, its site its host. No page is fetched.
- compare: a Markdown table in the final reply (or a background job's result) when he asked to
  compare («قارن»، «الفرق»، «compare», «vs»): its header the items, its first column the rows'
  labels, its cells as written (a lone bold cell in a row is that row's `best`), the prose's
  first sentence the summary, the reply's https links the sources. Read, never made up: a table
  that does not fit the shape gives no compare part. Its sources are not links again.
- action: only what the app can already do. «تراجع» mirrors `undo` (`POST /api/undo`), and a
  held yes/no question gets two buttons that send «اه» / «لا» as his message, read by the
  same `confirm.read` as typed words. A pick of rows gets none: the question lists them. A
  service she offered (`tools_connections._card`) gets one that connects it, by its own sign-in, and
  sends his line to go on after.

Every part goes through `clean` last: a strict shape per type, unknown keys dropped, every
string and count capped, a bad part dropped whole. With the switch off or no part, the key
is absent and the app is as before. The voice path never builds them.
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

from app.brain import confirm, lang
from app.brain.ctx import TurnCtx
from app.brain.matching import match_key
from app.utils import flags
from app.utils.nlp_normalizer import LATIN_DIGITS

SWITCH = "chat_parts"

MAX_PARTS = 8
MAX_OF = {"callout": 2, "chart": 2, "link": 3, "action": 3, "compare": 1}
MAX_POINTS = 12
MIN_POINTS = 2
TEXT_MAX = 280
TITLE_MAX = 80
LABEL_MAX = 40
UNIT_MAX = 20
URL_MAX = 2048
LINK_TITLE_MAX = 120
SITE_MAX = 80
SEND_MAX = 20
SUMMARY_MAX = 280
CELL_MAX = 120
MIN_ITEMS, MAX_ITEMS = 2, 4
MAX_ROWS = 10
MAX_SOURCES = 6

TONES = ("info", "warn", "done")
CHART_KINDS = ("bar", "line")
DOS = ("undo", "send", "connect")
_TURN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_SERVICE = re.compile(r"^[a-z0-9_]{2,40}$")
# A Markdown link first, so its words are its title; then a bare https link.
_MD_LINK = re.compile(r"\[([^\]\n]{1,200})\]\((https://[^\s)]+)\)")
_BARE = re.compile(r"https://[^\s<>()\[\]«»\"']+")
_TRAILING = ".,،؛;:!?؟'\""
# He asked to compare (or to add a criterion to one): only then is a table read as a comparison.
_COMPARE_ASKED = re.compile(r"قارن|الفرق|فرق بين|معيار|معايير|مقابل|\bvs\b|\bversus\b|\bcompar|"
                            r"\bdifference|\bcriteri", re.IGNORECASE)
_TABLE_SEP = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")
_BOLD = re.compile(r"^(\*\*|__)(.+)\1$")
_SENTENCE_END = re.compile(r"(?<=[.!?؟])\s")
# What a table cell is written in that is not its words: links (their words kept), marks.
_MD_MARKS = re.compile(r"\*\*|__|`|<br\s*/?>", re.IGNORECASE)
# What a `table_query` grouped with, whose numbers mean something on a chart.
_CHART_OPS = ("sum", "count", "avg", "min", "max")
# Words about spending, over `match_key`, whole and with what is written onto their start:
# «قديش صرفت», «ومصاريفي»; never «تصرف» or «المصرف».
_SPENDING = re.compile(r"\b[وفبل]*(?:ال)?(?:[ابني]?صرف(?:ت|نا|ي|و|وا|ته|تهم|يات)?|مصا?ر(?:يف|وف)\w*|"
                       r"مصاري\w*|ميزاني\w*|انفق\w*|نفقات\w*|spen[dt]\w*|expens\w*|budget\w*)\b")
# «ارسميلي ياهم»: a drawing of what she read.
_DRAW = re.compile(r"\bو?ا?رسم\w*|\bcharts?\b|\bgraphs?\b|\bplot\b")
_AMOUNT = re.compile(r"\d[\d,٬]*(?:[.٫]\d+)?")


def on(user_id: str) -> bool:
    return flags.on(SWITCH, user_id)


def build(ctx: TurnCtx, text: str, *, pending: Optional[Dict[str, Any]] = None,
          undo: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """The turn's parts, cleaned, from what its tools handed back. Never raises past a bad
    result: one that cannot be read gives no part."""
    from app.brain import tools_connections
    tools_connections.mentioned(text, ctx)
    raw: List[Dict[str, Any]] = []
    raw += _callouts(ctx)
    raw += _charts(ctx.results, ctx.message, text)
    pick = ctx.artifacts.get("pick")
    raw += [{"type": "link", "site": "github.com", **pick}] if isinstance(pick, dict) else []
    raw += _with_compare(text, ctx.message)
    raw += _connect(ctx) if not pending else []
    raw += _actions(pending, undo)
    return clean(raw)


def from_text(text: str, asked: str) -> List[Dict[str, Any]]:
    """The parts of words written away from a turn (a background job's result, ``asked`` its
    request): its comparison and its links, cleaned."""
    return clean(_with_compare(text, asked))


def _with_compare(text: str, asked: str) -> List[Dict[str, Any]]:
    """The reply's comparison when it has one, then its links, those the comparison names as
    its sources left out."""
    links = _links(text)
    compare = _compare_from(text, asked)
    if compare is None:
        return links
    named = {s["url"] for s in compare.get("sources", [])}
    return [compare] + [p for p in links if p["url"] not in named]


# ── what the tools handed back ───────────────────────────────────────────────

def _callouts(ctx: TurnCtx) -> List[Dict[str, Any]]:
    budget = ctx.artifacts.get("budget")
    if not isinstance(budget, dict):
        return []
    spent, limit = _num(budget.get("spent")), _num(budget.get("limit"))
    if spent is None or not limit or spent < limit * 0.8:
        return []
    key = "part_budget_over" if spent >= limit else "part_budget_near"
    from app.brain import currency
    from app.features import users_store
    mine = users_store.get_currency(ctx.user_id) or ""
    return [{"type": "callout", "tone": "warn",
             "text": lang.say(key, spent=currency.said(_round(spent), mine), limit=currency.said(_round(limit), mine))}]


def _charts(results: Iterable[Tuple[str, Dict[str, Any]]], asked: str, reply: str) -> List[Dict[str, Any]]:
    """The last spending read and the last grouped table query of the turn, each its own chart."""
    spending = grouped = None
    for name, result in results:
        if not isinstance(result, dict) or not result.get("ok"):
            continue
        if name in ("recall", "summarize") and isinstance(result.get("spending"), dict):
            spending = {**result["spending"], "alone": all(
                isinstance(r, dict) and r.get("kind") == "expense" for r in result.get("rows") or [None])}
        elif name == "table_query" and isinstance(result.get("groups"), list):
            grouped = result
    out = []
    if spending is not None and _answers(spending, asked, reply):
        chart = _spending_chart(spending)
        if chart:
            out.append(chart)
    if grouped is not None:
        chart = _table_chart(grouped)
        if chart:
            out.append(chart)
    return out


def _answers(spending: Dict[str, Any], asked: str, reply: str) -> bool:
    """Whether his spending is part of this answer. A read of everything he has («شو عندي
    هالأسبوع؟») brings his expenses with it, unasked: what counts is that he asked about them, or
    that the reply says one of their sums, in words of spending or from a read of expenses alone."""
    asks = match_key(asked)
    if _SPENDING.search(asks) or (spending["alone"] and _DRAW.search(asks)):
        return True
    if not spending["alone"] and not _SPENDING.search(match_key(reply)):
        return False
    by = spending.get("by_category")
    sums = [_num(v) for v in (spending.get("total"), *(by.values() if isinstance(by, dict) else ()))]
    said = {float(n.replace(",", "").replace("٬", "").replace("٫", "."))
            for n in _AMOUNT.findall((reply or "").translate(LATIN_DIGITS))}
    return any(v is not None and (v in said or round(v) in said) for v in sums)


def _day(value: Any) -> str:
    try:
        at = date.fromisoformat(value)
    except (TypeError, ValueError):
        return ""
    return f"{lang.number(at.day)} {lang.MONTHS[lang.current()][at.month - 1]}"


def _time_of(spending: Dict[str, Any]) -> str:
    """The time a spending read is of, as he says it: «هالأسبوع», «من ٣ آذار لحد ٩ آذار»."""
    named = f"spending_{spending.get('period')}"
    if named in lang.PHRASES:
        return lang.say(named)
    first, last = _day(spending.get("from")), _day(spending.get("to"))
    if first and last:
        return first if first == last else lang.say("spending_between", first=first, last=last)
    return (lang.say("spending_since", first=first) if first else lang.say("spending_until", last=last) if last
            else lang.say("spending_all"))


def _spending_chart(spending: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    by = spending.get("by_category")
    if not isinstance(by, dict):
        return None
    points = [{"label": _category(k), "value": v} for k, v in by.items() if _num(v) is not None]
    if not MIN_POINTS <= len(points) <= MAX_POINTS:
        return None
    points.sort(key=lambda p: -p["value"])
    from app.brain import currency
    code = str(spending.get("currency") or "")
    return {"type": "chart", "kind": "bar", "points": points,
            "title": lang.say("part_spending_of", title=lang.say("part_spending_title"), period=_time_of(spending)),
            **({"unit": currency.name(code)} if code else {})}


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


def _cells(line: str) -> List[str]:
    row = line.strip().replace("\\|", "\x00")
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [c.replace("\x00", "|").strip() for c in row.split("|")]


def _plain(cell: str) -> str:
    """A cell's words: a link's words without its address, no bold or code marks."""
    cell = _MD_LINK.sub(lambda m: m.group(1), cell)
    return " ".join(_MD_MARKS.sub(" ", cell).split())


def _table(lines: List[str]) -> Optional[Tuple[int, int]]:
    """The first Markdown table's lines, [start, end), or None."""
    for i in range(len(lines) - 1):
        if "|" in lines[i] and _TABLE_SEP.match(lines[i + 1].strip()) \
                and len(_cells(lines[i + 1])) == len(_cells(lines[i])):
            end = i + 2
            while end < len(lines) and "|" in lines[end] and lines[end].strip():
                end += 1
            return i, end
    return None


def _first_sentence(lines: List[str]) -> str:
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "|" in line:
            continue
        line = _plain(line.lstrip("-*• ").strip())
        if line:
            return _SENTENCE_END.split(line, maxsplit=1)[0].strip()
    return ""


def _compare_from(text: str, asked: str) -> Optional[Dict[str, Any]]:
    """His comparison as the reply's own table wrote it, or None (`clean` checks the shape)."""
    if not text or not _COMPARE_ASKED.search(asked or ""):
        return None
    lines = text.split("\n")
    found = _table(lines)
    if found is None:
        return None
    start, end = found
    header = [_plain(c) for c in _cells(lines[start])]
    items = header[1:]
    rows = []
    for line in lines[start + 2:end]:
        cells = _cells(line)
        if len(cells) != len(header):
            # A row with a cell missing or one too many: a guess either way, so no comparison.
            return None
        row: Dict[str, Any] = {"label": _plain(cells[0]), "values": [_plain(c) for c in cells[1:]]}
        bold = [i for i, c in enumerate(cells[1:]) if _BOLD.match(c.strip())]
        if len(bold) == 1:
            row["best"] = bold[0]
        rows.append(row)
    above = [ln.strip() for ln in lines[:start] if ln.strip()]
    headings = [ln for ln in above if ln.startswith("#")]
    title = _plain(headings[-1].lstrip("#").strip()) if headings else ""
    out: Dict[str, Any] = {"type": "compare", "title": title or " · ".join(items),
                           "items": items, "rows": rows[:MAX_ROWS]}
    summary = _first_sentence(lines[:start]) or _first_sentence(lines[end:])
    if summary:
        out["summary"] = summary
    sources = [{"url": p["url"], **({"site": p["site"]} if p.get("site") else {})}
               for p in _links(text)][:MAX_SOURCES]
    if sources:
        out["sources"] = sources
    return out


def _connect(ctx: TurnCtx) -> List[Dict[str, Any]]:
    """The button of the service this turn offered, and his no."""
    offered = ctx.artifacts.get("connect")
    if not isinstance(offered, dict):
        return []
    said = lang.say("connect_button_no")
    return [{"type": "action", "do": "connect", "label": lang.say("connect_button", service=offered["name"]),
             "service": offered["key"], "text": lang.say("connect_go_on", service=offered["name"])},
            {"type": "action", "do": "send", "label": said, "text": said}]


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
    if p["do"] == "connect":
        service, said = p.get("service"), _text(p.get("text"), LABEL_MAX * 2)
        if not isinstance(service, str) or not _SERVICE.match(service) or not said:
            return None
        return {"type": "action", "do": "connect", "label": label, "service": service, "text": said}
    # A send is his yes or no and nothing else: the words the confirm reader takes as one.
    said = _text(p.get("text"), SEND_MAX)
    if not said or confirm.answer(said) not in ("yes", "no"):
        return None
    return {"type": "action", "do": "send", "label": label, "text": said}


def _compare(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = _text(p.get("title"), TITLE_MAX)
    items, rows = p.get("items"), p.get("rows")
    if not title or not isinstance(items, list) or not isinstance(rows, list):
        return None
    if not MIN_ITEMS <= len(items) <= MAX_ITEMS or not 1 <= len(rows) <= MAX_ROWS:
        return None
    names = [_text(i, LABEL_MAX) for i in items]
    if not all(names):
        return None
    kept_rows = []
    for r in rows:
        label = _text(r.get("label"), LABEL_MAX) if isinstance(r, dict) else None
        values = r.get("values") if isinstance(r, dict) else None
        if not label or not isinstance(values, list) or len(values) != len(names) \
                or not all(isinstance(v, str) for v in values):
            return None
        row: Dict[str, Any] = {"label": label, "values": [v.strip()[:CELL_MAX] for v in values]}
        best = r.get("best")
        if isinstance(best, int) and not isinstance(best, bool) and 0 <= best < len(names):
            row["best"] = best
        kept_rows.append(row)
    out: Dict[str, Any] = {"type": "compare", "title": title, "items": names, "rows": kept_rows}
    summary = _text(p.get("summary"), SUMMARY_MAX)
    if summary:
        out["summary"] = summary
    sources = []
    given = p.get("sources")
    for src in given if isinstance(given, list) else []:
        url = _safe_url(src.get("url")) if isinstance(src, dict) else None
        if url:
            site = _text(src.get("site"), SITE_MAX)
            sources.append({"url": url, **({"site": site} if site else {})})
    if sources:
        out["sources"] = sources[:MAX_SOURCES]
    return out


_CHECKS = {"callout": _callout, "chart": _chart, "link": _link, "action": _action,
           "compare": _compare}


def _category(key: str) -> str:
    """An expense category in his language, as his pages name it; one of his own as it is."""
    phrase = f"board_category_{key}"
    return lang.say(phrase) if phrase in lang.PHRASES else str(key)
