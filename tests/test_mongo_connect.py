"""The Mongo client a request uses gives up on an unreachable cluster in seconds, not twenty:
a request holding its thread that long is past Heroku's 30 s with nothing said. The boot's
first ping is tried again instead, as a cold cluster can be slow to answer once."""
import pytest
from pymongo.errors import ServerSelectionTimeoutError

from app.integrations import mongodb_store


class _Client:
    def __init__(self, fails, **kw):
        self.kw, self.pings = kw, []
        outer = self

        class _Admin:
            def command(self, name):
                outer.pings.append(name)
                if len(outer.pings) <= fails:
                    raise ServerSelectionTimeoutError("no server")
        self.admin = _Admin()


def _connect(monkeypatch, fails):
    made = []
    monkeypatch.setattr(mongodb_store, "MongoClient",
                        lambda uri, **kw: made.append(_Client(fails, **kw)) or made[-1])
    return made


def test_a_request_waits_at_most_five_seconds_for_a_server(monkeypatch):
    made = _connect(monkeypatch, 0)
    mongodb_store._connect_mongo("mongodb://x")
    assert made[0].kw["serverSelectionTimeoutMS"] <= 5000


def test_the_boot_ping_is_tried_again_before_it_gives_up(monkeypatch):
    made = _connect(monkeypatch, mongodb_store._BOOT_PINGS - 1)
    assert mongodb_store._connect_mongo("mongodb://x") is made[0]
    assert len(made[0].pings) == mongodb_store._BOOT_PINGS
    _connect(monkeypatch, mongodb_store._BOOT_PINGS)
    with pytest.raises(ServerSelectionTimeoutError):
        mongodb_store._connect_mongo("mongodb://x")


def test_a_few_connections_are_kept_open(monkeypatch):
    """A call's first read used to open a new TLS connection (1.6 s) with only one kept warm."""
    made = _connect(monkeypatch, 0)
    mongodb_store._connect_mongo("mongodb://x")
    assert made[0].kw["minPoolSize"] == 4
