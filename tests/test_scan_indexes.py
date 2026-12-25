"""The reads that go across accounts, or over a whole account's rows, each have an index made at
boot: without one Mongo reads the whole collection, some of them every minute."""
import mongomock
import pytest

WANTED = {
    "sandy_attachments": [("user_id", 1)],
    "sandy_call_inbox": [("status", 1), ("at", 1)],
    "sandy_focus": [("state", 1), ("phase_ends_at", 1)],
    "sandy_browser_jobs": [("steel_id", 1)],
    "sandy_users": [("notify_email.token", 1)],
    "sandy_nodes": [("online", 1)],
    "sandy_radio": [("now.state", 1)],
    "sandy_traces": [("source", 1), ("at", -1)],
}


@pytest.fixture
def booted(monkeypatch):
    from app import bootstrap
    from app import db as appdb
    from app.api.voice_ws.inbox import init_inbox
    from app.features.node_store import init_node_store
    from app.features.radio_store import init_radio_store
    from app.features.trace_store import init_trace_store
    from app.features.users_store import init_users_store

    db = mongomock.MongoClient().db
    monkeypatch.setattr(appdb, "_mongo_db", db)
    for init in (init_inbox, init_node_store, init_radio_store, init_trace_store, init_users_store):
        init(db)
    bootstrap.ensure_indexes()
    return db


@pytest.mark.parametrize("name", sorted(WANTED))
def test_the_read_has_its_index(booted, name):
    keys = [spec["key"] for spec in booted[name].index_information().values()]
    assert WANTED[name] in keys


@pytest.mark.parametrize("field", ["logins.google", "logins.apple", "logins.email", "verified_email"])
def test_one_account_a_way_in_and_one_a_confirmed_address(booted, field):
    spec = next(s for s in booted["sandy_users"].index_information().values() if s["key"] == [(field, 1)])
    assert spec.get("unique") is True and spec.get("sparse") is True


def test_accounts_without_a_link_stay_out_of_the_link_index(booted):
    spec = next(s for s in booted["sandy_users"].index_information().values()
                if s["key"] == WANTED["sandy_users"])
    assert spec.get("sparse") is True
