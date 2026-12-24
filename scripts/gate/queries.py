"""Which of the server's queries no index serves: the gate's speed level.

The tests run with `tests/query_recorder.py`, which writes down every query the server's code
makes on the test data (its collection, the fields it filters on, the line that asked). The
indexes are the ones the server makes as it boots (`BOOT`, run on an empty test database) and
any the code makes itself on first use, anywhere in the tests (a `create_index` record). A query is served when it names `_id` or the first
field of one of its collection's indexes; else Mongo reads the whole collection for it, which is
fine on test data and slow on a real account's.
"""

from __future__ import annotations

import json

# Run in a child process with cloud/ on the path: the server's own boot, on mongomock, and every
# collection's indexes as lists of fields.
BOOT = r"""
import json, gridfs, mongomock
from app import bootstrap, blocks
gridfs.GridFS = lambda db, collection="fs": None   # takes only a real Mongo; the album's indexes do not
from app.integrations import mongodb_store
from app.utils import env_guard
db = mongomock.MongoClient().db
mongodb_store.init_mongo_connection = lambda uri, name: (None, db)
bootstrap.init_mongo_connection = mongodb_store.init_mongo_connection
env_guard.check_settings = lambda: None
env_guard.check = lambda db: None
bootstrap._initialized = False
bootstrap.init_runtime()
bootstrap.ensure_indexes()
blocks.init_blocks(db)
out = {}
for name in db.list_collection_names():
    out[name] = [[k for k, _ in spec["key"]] for spec in db[name].index_information().values()]
print(json.dumps(out))
"""


def served(record: dict, boot: dict[str, list[list[str]]]) -> bool:
    fields = {f.split(":", 1)[-1] for f in record["filter"]}
    if fields & {"_id", "$vectorSearch"}:
        return True
    indexes = record["indexes"] + boot.get(record["collection"], [])
    firsts = {keys[0] for keys in indexes if keys and keys != ["_id"]}
    if fields & firsts:
        return True
    # No filter, only an order: an index on that order serves it.
    return not fields and bool(record["sort"]) and record["sort"][0] in firsts


def shape(record: dict) -> str:
    """One finding's name in the baseline: where, which collection, which fields."""
    return (f"{record['where'].rsplit(':', 1)[0]} {record['collection']}."
            f"{record['method']}({','.join(record['filter']) or '-'})")


def made(records: list[dict], boot: dict) -> dict[str, list[list[str]]]:
    """The boot's indexes and the ones the code made on first use, by collection."""
    out = {name: list(keys) for name, keys in boot.items()}
    for record in records:
        if record["method"] == "create_index":
            out.setdefault(record["collection"], []).append(record["filter"])
    return out


def unserved(records: list[dict], boot: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    indexes = made(records, boot)
    for record in records:
        if record["method"] != "create_index" and not served(record, indexes):
            out.setdefault(shape(record), record)
    return out


def load(text: str) -> list[dict]:
    return json.loads(text)
