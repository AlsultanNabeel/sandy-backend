"""Move chat lines kept the old way, an array in the conversation's own document, to
`conversation_messages`, one document a line.

Run it after the server that reads `conversation_messages` is deployed. Lines written since
then are there already, numbered from 1, so a thread's old lines take the numbers before them
(-n .. -1) and keep their order. Each thread is written line by line under those numbers, so a
second run rewrites the same rows, and only then is its array taken off: a run that stopped
half way is finished by running it again. Until a thread is moved its old lines do not show
in the app; nothing is lost.

It reads the database from the environment (MONGODB_URI, MONGODB_DB_NAME), so on Heroku it
works on the server's own database:

    heroku run -a sandy-robot python3 scripts/migrate_conversation_lines.py           # dry run
    heroku run -a sandy-robot python3 scripts/migrate_conversation_lines.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cloud"))


def migrate(mongo_db: Any, apply: bool) -> Dict[str, int]:
    """Counts of what was (or, without `apply`, would be) moved. No line of anyone's is read
    out: only numbers leave it."""
    from pymongo.errors import DuplicateKeyError

    from app.api.conversations_api import LINES

    # Each row is written under its own key, so a second run needs no index to stay single.
    # The server's indexes (made with its first line) still keep a line of his sent twice
    # under one id to one row.
    conversations, lines = mongo_db["conversations"], mongo_db[LINES]
    counts = {"threads": 0, "lines": 0, "largest": 0, "duplicates": 0}
    for conv in conversations.find({"messages": {"$exists": True}}, {"user_id": 1, "messages": 1}):
        old = [m for m in conv.get("messages") or [] if isinstance(m, dict)]
        counts["threads"] += 1
        counts["lines"] += len(old)
        counts["largest"] = max(counts["largest"], len(old))
        if not apply:
            continue
        for i, line in enumerate(old):
            key = {"user_id": conv["user_id"], "conversation_id": conv["_id"], "seq": i - len(old)}
            try:
                lines.replace_one(key, {**line, **key}, upsert=True)
            except DuplicateKeyError:
                # The same line of his twice under one id: kept once, as the app keeps it now.
                counts["duplicates"] += 1
        conversations.update_one({"_id": conv["_id"]}, {"$unset": {"messages": ""}})
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write; without it nothing changes")
    apply = parser.parse_args().apply

    from app.config import MONGODB_DB_NAME, MONGODB_URI
    from app.integrations.mongodb_store import init_mongo_connection

    _, mongo_db = init_mongo_connection(MONGODB_URI, MONGODB_DB_NAME)
    if mongo_db is None:
        print("no database (MONGODB_URI is not set)")
        return 1
    counts = migrate(mongo_db, apply)
    done = "moved" if apply else "to move (dry run, nothing written)"
    print(f"{MONGODB_DB_NAME}: {counts['threads']} threads, {counts['lines']} lines {done}; "
          f"largest thread {counts['largest']} lines; repeated lines kept once: {counts['duplicates']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
