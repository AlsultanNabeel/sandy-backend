"""The «المصادر» a reply lists are pages she read: one no tool of the turn gave, that is not in what
was said before either, is taken out, and its heading with the last of them."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Tuple
from urllib.parse import urlsplit

_HEAD = re.compile(r"^[\s#*_>\-•]*(?:📌|🔗|📚)?\s*[*_]*(?:ال)?(?:مصادر|مصدر|sources?|references)[*_]*\s*(?:[:：][*_]*|$)(.*)$", re.I)
_ITEM = re.compile(r"^\s*(?:[-*•–]|\d+[.)])\s+|https?://|\]\(")
_URL = re.compile(r"https?://[^\s)\]>»،]+")
_MARKS = re.compile(r"[\[\]()*_`«»\"]|https?://\S+")


def _read(entry: str, seen: str) -> bool:
    hosts = [(urlsplit(u).hostname or "").removeprefix("www.") for u in _URL.findall(entry)]
    if hosts:
        return any(h and h in seen for h in hosts)
    name = " ".join(_MARKS.sub(" ", entry).split()).strip(" -•–.،,").lower()
    return bool(name) and name in seen


def only_read(text: str, results: Iterable[Tuple[str, Dict[str, Any]]], before: Iterable[str]) -> str:
    """``text`` with only the sources that are in what the turn's tools gave or was said ``before``."""
    lines = str(text or "").split("\n")
    if not any(_HEAD.match(line) for line in lines):
        return text
    seen = " ".join([json.dumps([r for _, r in results], ensure_ascii=False, default=str), *map(str, before)]).lower()
    out: List[str] = []
    at = 0
    while at < len(lines):
        head = _HEAD.match(lines[at])
        if not head:
            out.append(lines[at])
            at += 1
            continue
        beside, block, at = head.group(1).strip(), [], at + 1
        while at < len(lines) and (_ITEM.search(lines[at]) or (
                not lines[at].strip() and at + 1 < len(lines) and _ITEM.search(lines[at + 1]))):
            block.append(lines[at])
            at += 1
        if not beside and not block:
            out.append(lines[at - 1])       # a heading of something else, a word on its own
            continue
        named = [n.strip() for n in re.split(r"[،,;]|\s[-–|]\s", beside) if n.strip()]
        kept, listed = [n for n in named if _read(n, seen)], [ln for ln in block if ln.strip() and _read(ln, seen)]
        if len(kept) == len(named) and len(listed) == len([ln for ln in block if ln.strip()]):
            out += [lines[at - len(block) - 1], *block]
        elif kept or listed:
            title = lines[at - len(block) - 1]
            out.append((title[:head.start(1)].rstrip() + " " + "، ".join(kept)).rstrip())
            out += listed
    return "\n".join(out).strip()
