"""The speed level's measuring: whether this Mac is free to measure, the numbers, the budgets.

A number is taken only when nothing else builds or tests here (`busy`): a gate, a pytest, an
xcodebuild or an ESP-IDF build in another folder would make it say nothing. The budgets in
`speed.json` come only from such a measurement (`python3 scripts/gate speed --record`), never
from a guess: a budget is what was measured, with `TIME_MARGIN` or `SIZE_MARGIN` on top for the
machine's own noise. With no budget yet, a check says blocked, never passed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import date
from pathlib import Path

SPEED_FILE = Path(__file__).resolve().parent / "speed.json"
TIME_MARGIN = 1.5
SIZE_MARGIN = 1.02
# A time budget is never under this many ms: one measured as 0.0 (a route that asks the database
# nothing) would fail on the 0.1 of the next run's noise.
TIME_FLOOR = 1.0

# What makes a measurement say nothing: another gate, test run or build on this Mac.
_BUSY = re.compile(r"(^|/|\s)(pytest|xcodebuild|idf\.py|ninja|swift-build|swift-test|"
                   r"swift-frontend|xctest|cc1|cc1plus|clang)(\s|$)|scripts/gate|-m pytest")


def busy(own_pid: int | None = None) -> list[str]:
    """What else runs here that would bend a number: each a short line, none when free. This
    process, the ones it started and the ones that started it are not counted."""
    # ww: every command whole. Linux's ps cuts a line at $COLUMNS (80 on CI), which lost
    # «-m pytest» past a long interpreter path.
    out = subprocess.run(["ps", "-Awwo", "pid=,ppid=,command="], capture_output=True, text=True,
                         timeout=30).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]), parts[2]))
    parent = {pid: ppid for pid, ppid, _ in rows}
    me = own_pid or os.getpid()
    mine = {me}
    p = me
    while parent.get(p, 1) > 1:          # what started this one, up to launchd
        p = parent[p]
        mine.add(p)
    started = {me}
    grew = True
    while grew:                          # what this one started, at any depth
        grew = False
        for pid, ppid, _ in rows:
            if ppid in started and pid not in started:
                started.add(pid)
                grew = True
    mine |= started
    return [f"{pid} {cmd[:90]}" for pid, _, cmd in rows if pid not in mine and _BUSY.search(cmd)]


def load() -> dict:
    try:
        return json.loads(SPEED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"measured_on": None, "numbers": {}, "budgets": {}}


def record(section: str, numbers: dict[str, float], *, size: bool = False) -> None:
    """Keeps what was measured now, and the budgets made from it."""
    data = load()
    margin = SIZE_MARGIN if size else TIME_MARGIN
    data["numbers"][section] = numbers
    data["budgets"][section] = {k: round(v * margin, 1) if size else max(TIME_FLOOR, round(v * margin, 1))
                                for k, v in numbers.items()}
    data["measured_on"] = date.today().isoformat()
    SPEED_FILE.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def over(section: str, numbers: dict[str, float], *, size: bool = False) -> list[tuple[str, float, float]] | None:
    """Each number over its budget as (name, measured, budget); None when no budget is set. A time's
    budget kept before `TIME_FLOOR` is read with it too."""
    budgets = load()["budgets"].get(section)
    if not budgets:
        return None
    caps = {k: b if size else max(TIME_FLOOR, b) for k, b in budgets.items()}
    return [(k, v, caps[k]) for k, v in numbers.items() if k in caps and v > caps[k]]


def server_numbers(out: str) -> dict[str, float]:
    """`speed_server.py`'s line as flat numbers: route p95 and its queries' ms."""
    # Its own line, the last one that is JSON: the server's log lines come after it.
    data = json.loads([line for line in out.splitlines() if line.startswith("{")][-1])
    flat = {}
    for route, m in data.items():
        flat[f"{route} p95_ms"] = m["p95_ms"]
        flat[f"{route} queries_ms"] = m["queries_ms"]
    return flat


def launch_numbers(log: str) -> dict[str, float] | None:
    """Xcode's launch metric from the test log: the average start in ms."""
    m = re.search(r"measured \[Duration \(AppLaunch\), s\] average: ([\d.]+)", log)
    return {"start_ms": round(float(m.group(1)) * 1000, 1)} if m else None


def scroll_numbers(log: str) -> dict[str, float] | None:
    """`ScrollSpeed`'s line for each screen: the main thread's ms a frame, on average and at p95."""
    out = {}
    for screen, line in re.findall(r"^SCROLL (\w+) (.*)$", log, re.M):
        took = dict(re.findall(r"(\w+)=([\d.]+)", line))
        for name in ("first_ms", "first_p95_ms"):
            out[f"{screen} {name}"] = float(took[name])
    return out or None


def firmware_numbers(size_json: str) -> dict[str, float]:
    """`idf.py size --format json2`: the image's bytes and each memory region's use as it starts
    (DIRAM, IRAM, flash code and data, RTC)."""
    data = json.loads(size_json)
    out = {"image_bytes": float(data["total_size"])}
    for region in data.get("layout", []):
        name = re.sub(r"\W+", "_", region["name"].strip().lower())
        out[f"{name}_used_bytes"] = float(region["used"])
    return out
