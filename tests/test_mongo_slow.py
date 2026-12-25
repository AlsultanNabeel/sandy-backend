"""A database that answers slowly holds a request for one bounded time (B6-14): a small server that
says hello as MongoDB does, then never answers a command."""
from __future__ import annotations

import socket
import struct
import threading
import time

import pymongo
import pytest
from bson import decode, encode
from pymongo.errors import PyMongoError

from app.blocks import _base
from app.integrations import mongodb_store


@pytest.fixture
def silent():
    """Its port."""
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    hello = {"ok": 1.0, "isWritablePrimary": True, "helloOk": True, "maxWireVersion": 21, "minWireVersion": 0,
             "setName": "rs", "hosts": [f"127.0.0.1:{port}"], "me": f"127.0.0.1:{port}", "setVersion": 1,
             "maxBsonObjectSize": 16777216, "maxMessageSizeBytes": 48000000, "maxWriteBatchSize": 100000,
             "logicalSessionTimeoutMinutes": 30}
    open_now = []

    def talk(conn):
        try:
            while head := conn.recv(16, socket.MSG_WAITALL):
                size, asked, _to, op = struct.unpack("<iiii", head)
                body = conn.recv(size - 16, socket.MSG_WAITALL)
                command = decode(body[5:]) if op == 2013 else {"hello": 1}
                # `endSessions` is the client's goodbye, sent with no time limit: unanswered, `close()`
                # waited for ever whenever a session had been given back.
                if not {"hello", "ismaster", "isMaster", "endSessions"} & set(command):
                    continue                                # asked, and never answered
                doc = encode(hello)
                if op == 2013:
                    out = struct.pack("<iB", 0, 0) + doc
                    conn.sendall(struct.pack("<iiii", 16 + len(out), 1, asked, 2013) + out)
                else:
                    out = struct.pack("<iqii", 8, 0, 0, 1) + doc
                    conn.sendall(struct.pack("<iiii", 16 + len(out), 1, asked, 1) + out)
        except OSError:
            pass

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            open_now.append(conn)
            threading.Thread(target=talk, args=(conn,), daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    yield port
    server.close()
    for conn in open_now:
        conn.close()


def _client(monkeypatch, port, **extra):
    """The app's own client, on the silent server and without its boot ping or TLS."""
    kept = {}
    monkeypatch.setattr(mongodb_store, "MongoClient", lambda uri, **kw: kept.update(kw) or pytest.fail("made"))
    with pytest.raises(pytest.fail.Exception):
        mongodb_store._connect_mongo("mongodb://x")
    options = {k: v for k, v in kept.items() if k not in ("tls", "tlsCAFile")}
    return pymongo.MongoClient(f"mongodb://127.0.0.1:{port}/?replicaSet=rs", **{**options, "minPoolSize": 0, **extra})


def test_waiting_for_a_free_connection_ends_too(silent, monkeypatch):
    monkeypatch.setattr(mongodb_store, "CALL_MS", 1000)
    client = _client(monkeypatch, silent, maxPoolSize=1)
    took = []

    def ask():
        t0 = time.monotonic()
        with pytest.raises(PyMongoError):
            client.db.c.find_one({})
        took.append(time.monotonic() - t0)
    asking = [threading.Thread(target=ask) for _ in range(3)]     # one connection for the three
    for t in asking:
        t.start()
    for t in asking:
        t.join(8)
    client.close()
    assert len(took) == 3 and max(took) < 3


def test_a_transaction_ends_in_its_time(silent, monkeypatch):
    monkeypatch.setattr(_base, "TRANSACTION_S", 1)
    client = _client(monkeypatch, silent)
    monkeypatch.setattr(_base, "_client", lambda handle: client)
    t0 = time.monotonic()
    with pytest.raises(PyMongoError):
        _base.together(None, lambda s: client.db.c.insert_one({}, session=s))
    client.close()
    assert time.monotonic() - t0 < 4
