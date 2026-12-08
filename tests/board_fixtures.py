"""The ten pages of phase four (`tests/fixtures/boards/*.json`), shared with the app's tests: each
file's `setup` (his tables and rows, a task and its results, his spending) and its `spec`, the
page as Sandy describes it. `tests/fixtures/boards/app/<name>.json` is the page as the server
gives it to the app (`boards_api.shown`), written by `test_the_ten_boards_are_valid_and_resolve`
when `SANDY_WRITE_BOARD_FIXTURES=1`, and decoded and drawn by `SandyAppTests/BoardsTests.swift`."""
from __future__ import annotations

import copy
import json
import pathlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

HERE = pathlib.Path(__file__).parent / "fixtures" / "boards"
NAMES = sorted(p.stem for p in HERE.glob("*.json"))
FLAGS = '{"tables": ["userA", "userB"], "boards": ["userA", "userB"], "tasks": ["userA", "userB"]}'


def load(name: str) -> Dict[str, Any]:
    return json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))


def specs() -> List[Dict[str, Any]]:
    return [load(n)["spec"] for n in NAMES]


def set_up(fixture: Dict[str, Any]) -> None:
    """His data the page reads, made in the active tenant."""
    from app import notify
    from app.blocks import _base, entries, tables, tasks
    setup = fixture.get("setup") or {}
    for t in setup.get("tables") or []:
        made = tables.create(t["name"], t["fields"])
        if t.get("rows"):
            tables.add_rows(made, [[{"field": f["name"], "value": v} for f, v in zip(t["fields"], row)]
                                   for row in t["rows"]])
    task = setup.get("task")
    if task:
        tid = tasks.add(task["title"], {"instructions": task["title"], "notify_when": "new", "lang": "ar",
                                        "urgent": False, "probe": {"tool": "web_search", "args": {"query": "x"}},
                                        "tools": ["web_search"]},
                        every_minutes=60, first_at=datetime.now(timezone.utc) + timedelta(hours=1))
        results = _base.coll(notify.RESULTS)
        now = datetime.now(timezone.utc)
        # Newest first in the file: a minute apart, so their order is never a tie.
        for n, r in enumerate(task["results"]):
            rid = notify.deliver(tid, r["title"], r["body"], "ar", items=r.get("items"))
            results.update_one({"_id": rid}, {"$set": {"at": now - timedelta(minutes=n)}})
    for text, amount, category in setup.get("expenses") or []:
        entries.add("expense", text, {"amount": amount, "category": category})


def build(name: str) -> Dict[str, Any]:
    """The fixture's data and its page, in the active tenant; a field it names dropped after."""
    from app.blocks import boards, tables
    fixture = load(name)
    set_up(fixture)
    board = boards.create(copy.deepcopy(fixture["spec"]))
    gone = (fixture.get("setup") or {}).get("drop_field")
    if gone:
        tables.change(tables.find(gone["table"])["id"], drop_fields=[gone["field"]])
    return boards.get(board["id"]) or board
