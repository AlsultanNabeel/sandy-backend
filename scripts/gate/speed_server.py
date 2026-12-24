"""The server's answers, timed on this computer: run by the gate's speed level as a child with
cloud/ on its path, it prints one JSON line.

An account is filled with test data (`ROWS` tasks, notes, reminders and conversations), then each
main route the app reads is asked `TIMES` times through the real app on mongomock, and a chat turn
runs with her model replaced by a fixed answer (no model is called, nothing is paid). For each:
the middle and the slowest but one in twenty of the answers (p50, p95) in ms, and the ms of those
answers spent in database calls (the main queries). Mongomock is not Atlas: the numbers hold the
server's own code to its pace, not the network to the database.
"""

from __future__ import annotations

import functools
import json
import os
import statistics
import time
import uuid
from datetime import datetime, timedelta, timezone

ROWS = 300
TIMES = 40
WARM = 3

ROUTES = ["GET /api/features", "GET /api/kinds", "GET /api/items", "GET /api/entries",
          "GET /api/schedules", "GET /api/conversations", "POST /api/agent"]


def _quiet_env() -> None:
    """No database, no key: whatever is set on this computer is not reached from here."""
    for name in list(os.environ):
        if name.endswith(("_KEY", "_SECRET", "_TOKEN", "_URI", "_URL", "_ENDPOINT", "_AUTH")):
            del os.environ[name]
    os.environ["JWT_SECRET"] = "s" * 32
    os.environ["APP_ENV"] = "test"


def _timed_queries():
    """Each database call's time, the reading of its rows too, added to `spent[0]`; a call made
    inside another (mongomock's find_one calls its find) counts once."""
    import mongomock.collection
    spent = [0.0]
    depth = [0]

    def timing(real):
        def timed(*a, **k):
            if depth[0]:
                return real(*a, **k)
            depth[0] += 1
            began = time.perf_counter()
            try:
                return real(*a, **k)
            finally:
                depth[0] -= 1
                spent[0] += time.perf_counter() - began
        return functools.wraps(real)(timed)

    for name in ("find", "find_one", "find_one_and_update", "update_one", "update_many",
                 "insert_one", "insert_many", "count_documents", "aggregate", "delete_many",
                 "replace_one", "distinct"):
        setattr(mongomock.collection.Collection, name,
                timing(getattr(mongomock.collection.Collection, name)))
    cursor = mongomock.collection.Cursor
    cursor.__next__ = timing(cursor.__next__)
    cursor.next = cursor.__next__
    return spent


def main() -> None:
    _quiet_env()
    import mongomock

    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.blocks import entries, init_blocks
    from app.brain import background, model
    from app.brain.model import Reply

    db = mongomock.MongoClient().db
    init_blocks(db)
    entries.embed_text = lambda text: None
    model.primary = lambda *a, **k: Reply(text="تمام")
    background.call = lambda *a, **k: None
    from app.features import usage_store
    usage_store.check_and_record = lambda *a, **k: None   # the day's limit is not what is timed
    client = create_app(mongo_db=db).test_client()
    db["sandy_users"].insert_one({"_id": "speed"})   # a token is honoured for an account that exists
    head = {"Authorization": f"Bearer {make_token('user', user_id='speed')}", "X-Lang": "ar"}
    soon = datetime.now(timezone.utc) + timedelta(days=1)
    for n in range(ROWS):
        client.post("/api/items", headers=head, json={"list": "tasks", "text": f"مهمة {n}"})
        client.post("/api/entries", headers=head, json={"kind": "note", "text": f"ملاحظة {n}"})
        client.post("/api/schedules", headers=head, json={
            "kind": "reminder", "text": f"تذكير {n}", "fire_at": (soon + timedelta(minutes=n)).isoformat()})
        if n % 3 == 0:
            client.post(f"/api/conversations/{uuid.uuid4().hex}/messages", headers=head,
                        json={"role": "user", "text": f"سؤال {n}", "client_msg_id": uuid.uuid4().hex})

    spent = _timed_queries()
    out = {}
    for route in ROUTES:
        method, path = route.split(" ")
        took, queries, codes = [], [], set()
        for n in range(WARM + TIMES):
            spent[0] = 0.0
            body = {"message": "شو عندي بكرا؟", "client_msg_id": uuid.uuid4().hex} if method == "POST" else None
            began = time.perf_counter()
            resp = client.open(path, method=method, headers=head, json=body)
            ms = (time.perf_counter() - began) * 1000
            codes.add(resp.status_code)
            if n >= WARM:
                took.append(ms)
                queries.append(spent[0] * 1000)
        if codes - {200}:
            raise SystemExit(f"{route} answered {sorted(codes)}: nothing to time")
        took.sort()
        out[route] = {"p50_ms": round(statistics.median(took), 1),
                      "p95_ms": round(took[int(len(took) * 0.95) - 1], 1),
                      "queries_ms": round(statistics.median(queries), 1),
                      "status": sorted(codes)}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
