"""What a page hides from the eye (`web_page`): its own style rules read enough to drop the words a
person would not see."""

from __future__ import annotations

import logging
import re
import soupsieve
from soupsieve import SelectorSyntaxError
from typing import Any, Dict, Iterator, List, Optional, Tuple


logger = logging.getLogger(__name__)

_HIDDEN_CLASSES = {"hidden", "sr-only", "visually-hidden", "d-none", "screen-reader-text"}
# Marked by the live browser from how the page is drawn (`MARK_HIDDEN_JS`).
RENDERED_HIDDEN = "data-sandy-hidden"
# A rule inside another, and what a selector says in brackets.
_NESTED = re.compile(r"[^;{}]*\{[^{}]*\}")
_BRACKETED = re.compile(r"\[[^\]]*\]|\([^()]*\)")
# The declarations that can hide (`_hides`, `mark_styled`): a rule with none of them is not tried.
_HIDING = {"display", "visibility", "opacity", "font-size", "transform", "clip-path", "clip", "width",
           "height", "overflow", "position", "left", "top", "right", "text-indent", "background",
           "background-color", "color"}
MAX_MATCHES = 150_000
# The width of the screen a page's styles are read for.
SCREEN_PX = 1280
_COLORS = {"white": (255, 255, 255), "black": (0, 0, 0), "transparent": None}

# Run in the live browser: every element whose own words are not drawn where an eye can see them
# (not rendered, transparent, of no size, off the page, or the colour of what is behind them) is
# marked, and the page is given back marked.
MARK_HIDDEN_JS = """(() => {
  for (const el of document.querySelectorAll("[%(mark)s]")) el.removeAttribute("%(mark)s");
  const W = document.documentElement.scrollWidth, H = document.documentElement.scrollHeight;
  const rgb = (c) => { const m = String(c || "").match(/[\\d.]+/g); return m ? m.map(Number) : null; };
  const behind = (el) => { for (let e = el; e; e = e.parentElement) { const v = rgb(getComputedStyle(e).backgroundColor);
      if (v && (v.length < 4 || v[3] > 0)) return v; } return [255, 255, 255]; };
  const near = (a, b) => !!a && !!b && Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2]) < 30;
  for (const el of document.body ? document.body.querySelectorAll("*") : []) {
    if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
    const s = getComputedStyle(el), r = el.getBoundingClientRect(), c = rgb(s.color);
    const shown = el.checkVisibility ? el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})
      : s.display !== "none" && s.visibility === "visible" && Number(s.opacity) > 0;
    if (!shown || parseFloat(s.fontSize) < 1 || r.width < 1 || r.height < 1 || r.right <= 0 || r.bottom <= 0
        || r.left >= W || r.top >= H || (c && c.length > 3 && c[3] === 0) || near(c, behind(el)))
      el.setAttribute("%(mark)s", "1");
  }
  return document.documentElement.outerHTML;
})()""" % {"mark": RENDERED_HIDDEN}


def _declarations(style: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in str(style or "").split(";"):
        name, _, value = part.partition(":")
        if value.strip():
            out[name.strip().lower()] = value.strip().lower().replace("!important", "").strip()
    return out


def _color(value: str) -> Optional[Tuple[int, int, int]]:
    value = str(value or "").strip().lower()
    if value in _COLORS:
        return _COLORS[value]
    if value.startswith("#") and len(value) in (4, 7):
        digits = value[1:] if len(value) == 7 else "".join(ch * 2 for ch in value[1:])
        try:
            return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)
        except ValueError:
            return None
    found = re.match(r"rgba?\(\s*(\d+)\D+(\d+)\D+(\d+)(?:\D+([\d.]+))?", value)
    if found:
        if found.group(4) is not None and float(found.group(4)) == 0:
            return None
        return int(found.group(1)), int(found.group(2)), int(found.group(3))
    return None


def _near(a, b) -> bool:
    return a is not None and b is not None and sum(abs(x - y) for x, y in zip(a, b)) < 30


def _px(value: str) -> Optional[float]:
    found = re.match(r"(-?[\d.]+)(px|em|rem|%|pt)?$", str(value or "").strip())
    return float(found.group(1)) if found else None


def _hides(d: Dict[str, str]) -> bool:
    """Whether these declarations keep what they style from the eye."""
    if d.get("display") == "none" or d.get("visibility") in ("hidden", "collapse"):
        return True
    if _px(d.get("opacity", "")) == 0 or _px(d.get("font-size", "")) == 0:
        return True
    if "scale(0" in d.get("transform", "") or "inset(50%" in d.get("clip-path", "") \
            or re.search(r"rect\(\s*0(px)?[\s,]+0", d.get("clip", "")):
        return True
    if (_px(d.get("width", "")) == 0 or _px(d.get("height", "")) == 0) and d.get("overflow") == "hidden":
        return True
    # Off the page: placed far out, or its words pushed out of their box.
    if d.get("position") in ("absolute", "fixed") and any(
            (_px(d.get(side, "")) or 0) <= -500 for side in ("left", "top", "right")):
        return True
    if (_px(d.get("text-indent", "")) or 0) <= -500:
        return True
    background = d.get("background-color") or d.get("background", "").split(" ")[0]
    return bool(background) and _near(_color(d.get("color", "")), _color(background))


def _top_blocks(css: str) -> Iterator[Tuple[str, str]]:
    """Each outermost ``prelude { body }`` of a style sheet, read once from end to end."""
    depth, start, opened = 0, 0, 0
    for brace in re.finditer(r"[{}]", css):
        at = brace.start()
        if brace.group() == "{":
            depth += 1
            if depth == 1:
                opened = at
        elif depth:
            depth -= 1
            if not depth:
                yield css[start:opened].rsplit(";", 1)[-1].strip(), css[opened + 1:at]
                start = at + 1
        else:
            start = at + 1


def _applies(condition: str) -> bool:
    """Whether an `@media` condition holds on the screen a page is read for (a desktop's): what
    is hidden only when printed, or on a phone, is not hidden."""
    for query in condition.lower().split(","):
        holds = not re.search(r"\b(not|print|speech)\b", query)
        for name, value in re.findall(r"\(\s*([\w-]+)\s*(?::\s*([^)]*))?\)", query):
            size = _px(value.strip())
            if size is not None and value.strip().endswith("em"):
                size *= 16
            if name == "min-width" and size is not None:
                holds = holds and size <= SCREEN_PX
            elif name == "max-width" and size is not None:
                holds = holds and size >= SCREEN_PX
            else:
                holds = False   # dark colours, a touch screen, a turned phone: not known, not applied
        if holds:
            return True
    return False


def _rules(css: str, depth: int = 0) -> Iterator[Tuple[str, Dict[str, str]]]:
    for prelude, body in _top_blocks(css):
        if prelude.startswith("@"):
            name, _, condition = prelude[1:].partition(" ")
            if depth < 4 and (name in ("layer", "supports") or name == "media" and _applies(condition)):
                yield from _rules(body, depth + 1)
            continue
        decls = {k: v for k, v in _declarations(_NESTED.sub("", body)).items() if k in _HIDING}
        if decls:
            for selector in prelude.split(","):
                if selector.strip():
                    yield selector.strip(), decls


def _key(selector: str) -> Tuple[str, str]:
    """What an element must have to be the one a selector names: («#», its id), («.», one class),
    («», its tag), or ("*", "") when the selector does not say."""
    last = re.split(r"[\s>+~]+", _BRACKETED.sub("", _BRACKETED.sub("", selector)).strip())[-1].split(":")[0]
    for mark in "#.":
        found = re.search(rf"\{mark}([\w-]+)", last)
        if found:
            return mark, found.group(1)
    return ("", last.lower()) if re.fullmatch(r"[\w-]+", last) else ("*", "")


def mark_styled(soup: Any) -> None:
    """Everything the page's own styles hide (its rules, its inline styles, its colours on its
    backgrounds), marked as the live browser would mark it. Each rule is tried on the elements
    that carry its id, class or tag alone, `MAX_MATCHES` tries in all: on every element, a page of
    two thousand rules took half a minute of the only worker."""
    elements = soup.find_all(True)
    by: Dict[Tuple[str, str], List[Any]] = {("*", ""): elements}
    for el in elements:
        keys = {("", el.name.lower()), *((".", str(c)) for c in el.get("class") or [])}
        if el.get("id"):
            keys.add(("#", str(el["id"])))
        for key in keys:
            by.setdefault(key, []).append(el)
    styles: Dict[int, Dict[str, str]] = {}
    left = MAX_MATCHES
    for style in soup.find_all("style"):
        css = re.sub(r"/\*.*?\*/", "", style.get_text(" "), flags=re.S)
        for selector, decls in _rules(css):
            near = by.get(_key(selector))
            if not near:
                continue
            left -= len(near)
            if left < 0:
                logger.info("[browser] a page's styles were read in part")
                break
            try:
                rule = soupsieve.compile(selector)
                found = [el for el in near if rule.match(el)]
            except (SelectorSyntaxError, NotImplementedError, ValueError):  # one it cannot read hides nothing
                continue
            for el in found:
                styles.setdefault(id(el), {}).update(decls)
    # Top down: an element's own background, or its parent's (the page's white at the root).
    behind: Dict[int, Tuple[int, int, int]] = {}
    for el in elements:
        d = {**styles.get(id(el), {}), **_declarations(el.get("style", ""))}
        back = _color(d.get("background-color") or d.get("background", "").split(" ")[0])
        behind[id(el)] = back or behind.get(id(el.parent), (255, 255, 255))
        if _hides(d) or _near(_color(d.get("color", "")), behind[id(el)]):
            el[RENDERED_HIDDEN] = "1"


def is_hidden(tag: Any) -> bool:
    attrs = getattr(tag, "attrs", None) or {}
    if "hidden" in attrs or str(attrs.get("aria-hidden", "")).lower() == "true" or RENDERED_HIDDEN in attrs:
        return True
    if str(attrs.get("type", "")).lower() == "hidden":
        return True
    classes = attrs.get("class") or []
    return bool(_HIDDEN_CLASSES & {str(c).lower() for c in classes})
