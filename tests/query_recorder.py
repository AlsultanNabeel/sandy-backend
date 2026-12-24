"""A pytest plugin that writes down every database query the tests make, for the gate's speed
level (`scripts/gate/queries.py`): which collection, which fields it filters and sorts on, the
indexes the collection had at that moment, and the line of ours that asked.

    SANDY_QUERY_LOG=/tmp/q.json pytest -p query_recorder tests/test_x.py

Nothing is written without SANDY_QUERY_LOG; the tests run as ever.
"""

from __future__ import annotations

import functools
import json
import os
import sys
import threading
from pathlib import Path

import mongomock.collection

# Our code, however the path to it is spelled (the tests reach it as tests/../cloud/app).
_OURS = "/cloud/app/"
_FILTERED = ("find", "find_one", "find_one_and_update", "find_one_and_delete",
             "find_one_and_replace", "update_one", "update_many", "delete_one", "delete_many",
             "count_documents", "replace_one", "distinct")
_seen: dict[tuple, dict] = {}
# Inside a call already written down: mongomock's find_one and aggregate call its own find.
_inside = threading.local()


def _keys(filter_) -> list[str]:
    """The fields a filter names at its top, and inside an $and or $or."""
    out: set[str] = set()
    if isinstance(filter_, dict):
        for key, value in filter_.items():
            if key in ("$and", "$or") and isinstance(value, list):
                for part in value:
                    out |= {f"{key}:{k}" if key == "$or" else k for k in _keys(part)}
            elif not key.startswith("$") or key == "$vectorSearch":
                out.add(key)
    return sorted(out)


def _caller() -> str:
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_filename
        at = name.rfind(_OURS)
        if at >= 0:
            return f"cloud/app/{name[at + len(_OURS):]}:{frame.f_lineno}"
        frame = frame.f_back
    return ""


def _note(coll, method: str, filter_, sort=None) -> None:
    where = _caller()
    if not where:
        return        # a test reading the database itself, not the server
    sorted_on = [k for k, _ in sort] if isinstance(sort, list) else []
    shape = (coll.name, method, tuple(_keys(filter_)), tuple(sorted_on), where)
    if shape in _seen:
        return
    try:
        indexes = [[k for k, _ in spec["key"]] for spec in coll.index_information().values()]
    except Exception:  # noqa: BLE001  a collection not made yet has none
        indexes = []
    _seen[shape] = {"collection": coll.name, "method": method, "filter": list(shape[2]),
                    "sort": sorted_on, "where": where, "indexes": indexes}


def _outermost(note, call):
    if getattr(_inside, "on", False):
        return call()
    note()
    _inside.on = True
    try:
        return call()
    finally:
        _inside.on = False


def _wrap(method: str):
    real = getattr(mongomock.collection.Collection, method)

    @functools.wraps(real)
    def recorded(self, *args, **kwargs):
        filter_ = args[0] if args else kwargs.get("filter", {})
        sort = kwargs.get("sort")
        if method == "distinct":
            filter_ = args[1] if len(args) > 1 else kwargs.get("filter", {})
            # Every value of one field: an index on that field serves it, as it does an order.
            sort = [(args[0] if args else kwargs.get("key"), 1)]
        return _outermost(lambda: _note(self, method, filter_ or {}, sort),
                          lambda: real(self, *args, **kwargs))
    return recorded


def _wrap_create_index():
    """An index our code makes as it goes (a store that makes its own on first use), kept as a
    record of method create_index whose filter is the index's fields."""
    real = mongomock.collection.Collection.create_index

    @functools.wraps(real)
    def recorded(self, keys, *args, **kwargs):
        where = _caller()
        if where:
            fields = [keys] if isinstance(keys, str) else [k for k, _ in keys]
            shape = (self.name, "create_index", tuple(fields), (), where)
            _seen.setdefault(shape, {"collection": self.name, "method": "create_index",
                                     "filter": fields, "sort": [], "where": where,
                                     "indexes": []})
        return real(self, keys, *args, **kwargs)
    return recorded


def _wrap_aggregate():
    real = mongomock.collection.Collection.aggregate

    @functools.wraps(real)
    def recorded(self, pipeline, *args, **kwargs):
        first = pipeline[0] if pipeline else {}
        match = first.get("$match", {}) if isinstance(first, dict) else {}
        if isinstance(first, dict) and "$vectorSearch" in first:
            match = {"$vectorSearch": 1}    # its own Atlas index, outside Mongo's (vector_index.py)
        return _outermost(lambda: _note(self, "aggregate", match),
                          lambda: real(self, pipeline, *args, **kwargs))
    return recorded


def pytest_configure(config):
    if not os.environ.get("SANDY_QUERY_LOG"):
        return
    for method in _FILTERED:
        setattr(mongomock.collection.Collection, method, _wrap(method))
    mongomock.collection.Collection.aggregate = _wrap_aggregate()
    mongomock.collection.Collection.create_index = _wrap_create_index()


def pytest_unconfigure(config):
    path = os.environ.get("SANDY_QUERY_LOG")
    if path:
        Path(path).write_text(json.dumps(list(_seen.values()), indent=1), encoding="utf-8")
