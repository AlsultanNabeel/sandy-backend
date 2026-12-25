"""Count the accounts that share one email address, and what each holds. Reads only.

From before one person had one account (`cloud/app/features/sign_ins.py`): Google, Apple and a
password on the same address each opened its own. A new way in is joined since; accounts that
were already apart stay apart, and this says how many there are and which one holds his things.
An address is printed with most of it hidden, and no word of anyone's is printed.

It reads the database from the environment (MONGODB_URI, MONGODB_DB_NAME):

    heroku run -a sandy-robot python3 scripts/split_accounts.py
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cloud"))


def _hidden(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:2]}***@{domain}"


def shared(db: Any) -> Dict[str, List[Dict[str, Any]]]:
    """{address: its accounts, the one holding most first}, only addresses with more than one."""
    from app.features.account_delete import _BY_USER

    by_address: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    fields = {"email": 1, "provider": 1, "logins": 1, "verified_email": 1, "last_seen_at": 1}
    for user in db["sandy_users"].find({"email": {"$gt": ""}}, fields):
        by_address[str(user["email"]).strip().lower()].append(user)
    out = {}
    for address, users in by_address.items():
        if len(users) < 2:
            continue
        for user in users:
            user["rows"] = sum(db[name].count_documents({"user_id": user["_id"]}) for name in _BY_USER)
            user["robots"] = db["sandy_nodes"].count_documents({"user_id": user["_id"]})
        out[address] = sorted(users, key=lambda u: (u["robots"], u["rows"]), reverse=True)
    return out


def main() -> int:
    from app.config import MONGODB_DB_NAME, MONGODB_URI
    from app.integrations.mongodb_store import init_mongo_connection

    _, mongo_db = init_mongo_connection(MONGODB_URI, MONGODB_DB_NAME)
    if mongo_db is None:
        print("no database (MONGODB_URI is not set)")
        return 1
    found = shared(mongo_db)
    print(f"addresses with more than one account: {len(found)}")
    for address, users in found.items():
        print(_hidden(address))
        for user in users:
            print(f"  {user['_id'][:8]}  {user.get('provider')}  robots {user['robots']}  rows {user['rows']}  "
                  f"last seen {str(user.get('last_seen_at') or '')[:10]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
