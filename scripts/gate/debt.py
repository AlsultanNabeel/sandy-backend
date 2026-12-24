"""Measures the debt the gate refuses to let grow: big files, repeated code, unused code.

What exists today is written in baseline.json. A check fails when a number goes above it or a
name not in it appears; the file itself may only shrink (checks.baseline_only_shrinks).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

BASELINE = Path(__file__).with_name("baseline.json")
SECTIONS = ("size", "duplicates", "unused", "swiftlint", "queries")
# The sections that are lists of names, not counts by file: unused names, and the queries no
# index serves (`queries.py`, the speed level).
LISTS = ("unused", "queries")

# Over this many lines a file is too big. Swift has its own limit in .swiftlint.yml (file_length),
# counted with SwiftLint's other warnings, so it is not measured twice here.
SIZE_LIMITS = {".py": 800, ".c": 1000, ".h": 1000}

# Code that is generated or not ours is never measured.
_NOT_OURS = ("/managed_components/", "/fonts/", "/.build/", "/build/", "/build-")

_TOKEN = re.compile(r"[A-Za-z_]\w*")


def _ours(path: str) -> bool:
    return not any(part in f"/{path}" for part in _NOT_OURS)


def _read(root: Path, path: str) -> str:
    try:
        return (root / path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


# ── Size ─────────────────────────────────────────────────────────────────────

def sizes(root: Path, files: list[str]) -> dict[str, int]:
    out = {}
    for path in files:
        limit = SIZE_LIMITS.get(Path(path).suffix)
        if limit and _ours(path):
            n = _read(root, path).count("\n")
            if n > limit:
                out[path] = n
    return out


# ── Repeated code ────────────────────────────────────────────────────────────

WINDOW = 8          # this many meaningful lines in a row, the same somewhere else, is a copy
MIN_CHARS = 200     # and together they say something: eight closing braces are not a copy

_DUP_SCOPE = {
    ".py": ("cloud/", "scripts/"),
    ".swift": ("ios/SandyApp/",),
    ".c": ("firmware/brain-core/main/",),
    ".h": ("firmware/brain-core/main/",),
}
_COMMENT = {".py": "#", ".swift": "//", ".c": "//", ".h": "//"}
_IMPORT = re.compile(r"^(import |from \S+ import |#include |@testable import )")
_PUNCT = re.compile(r"[\W_]*")


def _meaningful(text: str, suffix: str) -> list[tuple[int, str]]:
    out = []
    for number, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        if not s or s.startswith(_COMMENT[suffix]) or s.startswith(("*", "/*", '"""')):
            continue
        if _PUNCT.fullmatch(s) or _IMPORT.match(s):
            continue
        out.append((number, " ".join(s.split())))
    return out


def _windows(root: Path, files: list[str]) -> dict[str, list[tuple[str, int, int]]]:
    """Each window of WINDOW meaningful lines, by its hash: where it is (file, index, line)."""
    seen: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    for path in files:
        suffix = Path(path).suffix
        if not path.startswith(_DUP_SCOPE.get(suffix, ("\0",))) or not _ours(path):
            continue
        lines = _meaningful(_read(root, path), suffix)
        for i in range(len(lines) - WINDOW + 1):
            chunk = [s for _, s in lines[i:i + WINDOW]]
            if sum(map(len, chunk)) < MIN_CHARS:
                continue
            key = hashlib.blake2b("\n".join(chunk).encode(), digest_size=12).hexdigest()
            seen[key].append((path, i, lines[i][0]))
    return seen


def duplicate_regions(root: Path, files: list[str]) -> dict[str, list[tuple[int, str, int]]]:
    """For each file, the windows it shares: (its line, the other file, the other's line), the
    first window of each run of overlapping ones only, so one copy is one entry."""
    hits: dict[str, list[tuple[int, int, str, int]]] = defaultdict(list)
    for spots in _windows(root, files).values():
        if len(spots) < 2:
            continue
        for path, index, line in spots:
            other = next(((p, ln) for p, ix, ln in spots
                          if p != path or abs(ix - index) >= WINDOW), None)
            if other:
                hits[path].append((index, line, other[0], other[1]))
    regions: dict[str, list[tuple[int, str, int]]] = {}
    for path, found in hits.items():
        found.sort()
        runs, last = [], None
        for index, line, other, other_line in found:
            if last is None or index - last >= WINDOW:
                runs.append((line, other, other_line))
            last = index
        regions[path] = runs
    return regions


def duplicates(root: Path, files: list[str]) -> dict[str, int]:
    """How many meaningful lines of each file sit inside a copy."""
    covered: dict[str, set[int]] = defaultdict(set)
    for spots in _windows(root, files).values():
        if len(spots) < 2:
            continue
        for path, index, _ in spots:
            if any(p != path or abs(ix - index) >= WINDOW for p, ix, _ in spots):
                covered[path].update(range(index, index + WINDOW))
    return {path: len(lines) for path, lines in sorted(covered.items())}


# ── Unused code ──────────────────────────────────────────────────────────────

def _tokens(texts: list[str]) -> Counter:
    counts: Counter = Counter()
    for text in texts:
        counts.update(_TOKEN.findall(text))
    return counts


def _python_unused(root: Path, files: list[str]) -> list[str]:
    corpus = [p for p in files if p.endswith(".py") or p in ("Procfile", "gunicorn.conf.py")]
    counts = _tokens([_read(root, p) for p in corpus])
    defined: list[tuple[str, str]] = []
    for path in files:
        if not (path.endswith(".py") and path.startswith(("cloud/", "scripts/"))):
            continue
        try:
            tree = ast.parse(_read(root, path))
        except SyntaxError:
            continue
        for node in tree.body:
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and not node.decorator_list and not node.name.startswith("__")):
                defined.append((path, node.name))
    times = Counter(name for _, name in defined)
    return [f"{path}::{name}" for path, name in defined if counts[name] <= times[name]]


_SWIFT_TYPE = re.compile(
    r"^\s*(?:(?:public|internal|private|fileprivate|final|indirect|nonisolated)\s+)*"
    r"(?:struct|class|enum|protocol|actor|typealias)\s+([A-Z]\w*)")
_SWIFT_PRIVATE = re.compile(
    r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:private|fileprivate)(?:\(set\))?\s+"
    r"(?:(?:static|lazy|weak|final|nonisolated|mutating)\s+)*(?:func|var|let)\s+(\w+)")


# What iOS, Xcode or XCTest finds by itself, never by a name in our code.
_SWIFT_FOUND_BY_THE_SYSTEM = ("@main", "@objc", "XCTestCase", "AppIntent", "PreviewProvider",
                              "ApplicationDelegateAdaptor")


def _swift_unused(root: Path, files: list[str]) -> list[str]:
    ios = [p for p in files if p.startswith("ios/") and _ours(p)]
    sources = [p for p in ios if p.endswith(".swift")]
    texts = {p: _read(root, p) for p in sources}
    others = [_read(root, p) for p in ios if p.endswith((".plist", ".pbxproj", ".entitlements"))]
    counts = _tokens(list(texts.values()) + others)
    out = []
    for path, text in texts.items():
        lines = text.split("\n")
        here = Counter(_TOKEN.findall(text))
        for k, line in enumerate(lines):
            before = lines[k - 1] if k else ""
            if any(mark in line or mark in before for mark in _SWIFT_FOUND_BY_THE_SYSTEM):
                continue
            m = _SWIFT_TYPE.match(line)
            if m and counts[m.group(1)] == 1:
                out.append(f"{path}::{m.group(1)}")
                continue
            m = _SWIFT_PRIVATE.match(line)
            if m and here[m.group(1)] == 1:
                out.append(f"{path}::{m.group(1)}")
    return out


_C_FUNC = re.compile(r"^(static\s+)?(?!typedef|return|else|if|for|while|switch|do\b|#)"
                     r"[A-Za-z_][\w\s\*]*?\b([A-Za-z_]\w*)\s*\(")
# Called by ESP-IDF itself: the entry point, and the watchdog's weak hook this firmware overrides.
_C_ALWAYS_USED = {"app_main", "esp_task_wdt_isr_user_handler"}


def _c_unused(root: Path, files: list[str]) -> list[str]:
    tree = [p for p in files if p.startswith("firmware/brain-core/main/")
            and p.endswith((".c", ".h", "CMakeLists.txt"))]
    texts = {p: _read(root, p) for p in tree}
    counts = _tokens(list(texts.values()))
    prototypes: Counter = Counter()
    for text in texts.values():
        for line in text.split("\n"):
            m = _C_FUNC.match(line)
            if m and line.rstrip().endswith(";") and "=" not in line:
                prototypes[m.group(2)] += 1
    out = []
    for path, text in texts.items():
        if not path.endswith(".c") or not _ours(path):
            continue
        here = Counter(_TOKEN.findall(text))
        for line in text.split("\n"):
            m = _C_FUNC.match(line)
            if not m or line.rstrip().endswith(";") or "=" in line:
                continue
            name = m.group(2)
            if name in _C_ALWAYS_USED:
                continue
            if m.group(1) and here[name] == 1:
                out.append(f"{path}::{name}")
            elif not m.group(1) and counts[name] <= 1 + prototypes[name]:
                out.append(f"{path}::{name}")
    return out


def unused(root: Path, files: list[str]) -> list[str]:
    return sorted(set(_python_unused(root, files) + _swift_unused(root, files)
                      + _c_unused(root, files)))


# ── The baseline ─────────────────────────────────────────────────────────────

def load(path: Path = BASELINE) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {s: data.get(s, [] if s in LISTS else {}) for s in SECTIONS}


def dump(data: dict) -> str:
    return json.dumps({s: data[s] for s in SECTIONS if s in data}, indent=1, sort_keys=True,
                      ensure_ascii=False) + "\n"


def grown(old: dict, new: dict) -> list[str]:
    """What new holds that old did not allow: a name added, a number raised."""
    out = []
    for section in SECTIONS:
        a, b = old.get(section), new.get(section)
        if section in LISTS:
            out += [f"{section}: {name}" for name in sorted(set(b or []) - set(a or []))]
            continue
        for key, value in (b or {}).items():
            before = (a or {}).get(key, 0)
            if section == "swiftlint":
                for rule, n in value.items():
                    if n > (before or {}).get(rule, 0):
                        out.append(f"swiftlint: {key} {rule} {(before or {}).get(rule, 0)} -> {n}")
            elif value > before:
                out.append(f"{section}: {key} {before} -> {value}")
    return out


def tightened(old: dict, now: dict) -> dict:
    """The baseline lowered to what is measured now, never raised."""
    out = {}
    for section in SECTIONS:
        if section not in old:
            continue
        a, b = old[section], now.get(section)
        if b is None:
            out[section] = a
        elif section in LISTS:
            out[section] = sorted(set(a) & set(b))
        elif section == "swiftlint":
            out[section] = {}
            for path, rules in a.items():
                kept = {r: min(n, b.get(path, {}).get(r, 0)) for r, n in rules.items()}
                kept = {r: n for r, n in kept.items() if n}
                if kept:
                    out[section][path] = kept
        else:
            out[section] = {k: min(v, b.get(k, 0)) for k, v in a.items() if b.get(k, 0)}
    return out
