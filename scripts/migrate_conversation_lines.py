"""Move chat lines kept the old way, an array in the conversation's own document, to
`conversation_messages`, one document a line.

Run it after the server that reads `conversation_messages` is deployed. That server reads a
thread that is not moved yet from its array (`cloud/app/features/chat_lines.py`), so nothing
looks lost before the move, and the numbers here are the ones it already shows: a thread's n old
lines take -n .. -1, before what was written since the deploy (1, 2, 3…).

Without --apply it only reads and counts. With it, each thread is written whole, counted, and
only then is its array taken off, and only if nobody changed it meanwhile. A thread already
moved has no array and is not touched, so a second run changes nothing, and a run that stopped
half way is finished by running it again. No line of anyone's is printed, only numbers.

It reads the database from the environment (MONGODB_URI, MONGODB_DB_NAME), so on Heroku it
works on the server's own database:

    heroku run -a sandy-robot python3 scripts/migrate_conversation_lines.py           # only counts
    heroku run -a sandy-robot python3 scripts/migrate_conversation_lines.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cloud"))

# A thread he writes in while it is moved is read again this many times, then left for the next run.
_TRIES = 3


def _insert(lines: Any, row: Dict[str, Any]) -> bool:
    """False when it is a line already kept: the same words under the same id."""
    from pymongo.errors import DuplicateKeyError

    from app.features.chat_lines import NAMES

    try:
        lines.insert_one(dict(row))
        return True
    except DuplicateKeyError:
        where = {"user_id": row["user_id"], "conversation_id": row["conversation_id"]}
        for name in NAMES:
            twin = lines.find_one({**where, name: row[name]}) if name in row else None
            if twin and (twin.get("role"), twin.get("text")) == (row.get("role"), row.get("text")):
                return False
        # Other words under an id already used: the line stays, without the id.
        lines.insert_one({k: v for k, v in row.items() if k not in NAMES})
        return True


def _move(conversations: Any, lines: Any, conv: Dict[str, Any]) -> int:
    """One thread. The number of repeated lines kept once; -1 when its array changed meanwhile."""
    owner = {"user_id": conv["user_id"], "conversation_id": conv["_id"]}
    old, repeated = conv["messages"], 0
    # What a run that stopped half way left: the array is still there, so it is the truth.
    lines.delete_many({**owner, "seq": {"$lt": 0}})
    for i, line in enumerate(old):
        repeated += not _insert(lines, {**line, **owner, "seq": i - len(old)})
    if lines.count_documents({**owner, "seq": {"$lt": 0}}) != len(old) - repeated:
        raise RuntimeError("a thread's lines were not all written; its array stays, nothing is lost")
    # `updated_at` moves with every change to the array (`chat_lines`).
    taken = conversations.update_one(
        {"_id": conv["_id"], "messages": {"$size": len(old)}, "updated_at": conv.get("updated_at")},
        {"$unset": {"messages": "", "full": ""}})
    return repeated if taken.matched_count else -1


def migrate(mongo_db: Any, apply: bool) -> Dict[str, int]:
    """What there was before this run, and with `apply` what it did."""
    from app.features.chat_lines import LINES, make_indexes

    conversations, lines = mongo_db["conversations"], mongo_db[LINES]
    counts = {"total": conversations.count_documents({}), "new_form": 0, "old_form": 0, "old_empty": 0,
              "old_lines": 0, "largest": 0, "unreadable": 0, "moved": 0, "repeated": 0, "busy": 0}
    if apply:
        make_indexes(lines)     # they are what keeps a repeated line to one row; it stops here if refused
    old_form = {"messages": {"$exists": True}}
    ids = [d["_id"] for d in conversations.find(old_form, {"_id": 1})]
    counts["old_form"], counts["new_form"] = len(ids), counts["total"] - len(ids)
    for cid in ids:
        for attempt in range(_TRIES):
            conv = conversations.find_one({"_id": cid, **old_form})
            if conv is None:            # deleted since
                break
            old = conv["messages"]
            readable = conv.get("user_id") and isinstance(old, list) and all(isinstance(m, dict) for m in old)
            if attempt == 0:
                counts["unreadable"] += not readable
                if readable:
                    counts["old_empty"] += not old
                    counts["old_lines"] += len(old)
                    counts["largest"] = max(counts["largest"], len(old))
            if not readable or not apply:
                break
            repeated = _move(conversations, lines, conv)
            if repeated >= 0:
                counts["moved"] += 1
                counts["repeated"] += repeated
                break
        else:
            counts["busy"] += 1
    return counts


def report(counts: Dict[str, int], apply: bool) -> str:
    out = [f"conversations: {counts['total']}",
           f"  already in the new form: {counts['new_form']}",
           f"  in the old form: {counts['old_form']} ({counts['old_empty']} of them empty), "
           f"{counts['old_lines']} lines, the longest {counts['largest']}"]
    if counts["unreadable"]:
        out.append(f"  not understood, left as they are: {counts['unreadable']}")
    if not apply:
        out.append("NOTHING WAS WRITTEN. Everything is moved already." if not counts["old_form"]
                   else "NOTHING WAS WRITTEN. Run it with --apply to move the old ones.")
        return "\n".join(out)
    out.append(f"MOVED: {counts['moved']} (lines sent twice and kept once: {counts['repeated']})")
    left = counts["old_form"] - counts["moved"]
    out.append("Nothing is left in the old form." if not left else f"LEFT in the old form: {left} "
               f"({counts['busy']} changed while they were moved). Nothing is lost; run it again.")
    return "\n".join(out)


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
    print(report(migrate(mongo_db, apply), apply))
    return 0


if __name__ == "__main__":
    sys.exit(main())
