"""The account's row is read once a request (`utils/request_cache`), and a write in the
request is seen by every read after it."""

from __future__ import annotations

import mongomock
import pytest
from mongomock.collection import Collection

from app.utils import request_cache

UID = "u" * 32


@pytest.fixture
def db():
    from app.features import users_store
    database = mongomock.MongoClient().db
    users_store.init_users_store(database)
    database["sandy_users"].insert_one({"_id": UID, "language": "ar", "budget": 50,
                                        "persona": {"dialect": "egyptian"}})
    return database


@pytest.fixture
def reads(monkeypatch):
    seen = []
    real = Collection.find_one

    def counted(self, *a, **k):
        if self.name == "sandy_users":
            seen.append(a[0] if a else k.get("filter"))
        return real(self, *a, **k)
    monkeypatch.setattr(Collection, "find_one", counted)
    return seen


def test_one_read_serves_the_whole_request(db, reads):
    from app.brain import lang
    from app.features import notify_prefs, users_store
    with request_cache.scope():
        lang.note(UID, "ar")
        assert lang.for_user(UID) == "ar"
        assert users_store.get_persona(UID)["dialect"] == "egyptian"
        assert users_store.get_budget(UID) == 50
        assert notify_prefs.get(UID)["proactive"] is True
    assert len(reads) == 1


def test_a_copy_each_time(db):
    from app.features import users_store
    with request_cache.scope():
        users_store.get_user(UID)["language"] = "en"
        assert users_store.get_user(UID)["language"] == "ar"


def test_a_write_is_seen_by_the_next_read(db, reads):
    from app.features import notify_prefs, stop_all, users_store
    with request_cache.scope():
        assert users_store.get_user(UID)["language"] == "ar"
        users_store.set_language(UID, "en")
        assert users_store.get_user(UID)["language"] == "en"
        notify_prefs.save(UID, {"proactive": False})
        assert notify_prefs.get(UID)["proactive"] is False
        stop_all.stop(UID)
        assert users_store.get_user(UID).get(stop_all.FIELD)


def test_outside_a_request_every_read_goes_to_the_database(db, reads):
    from app.features import users_store
    users_store.get_user(UID)
    users_store.get_user(UID)
    assert len(reads) == 2


def test_background_work_reads_afresh(db):
    from app.features import users_store
    from app.utils.thread_pool import submit_background
    with request_cache.scope():
        users_store.get_user(UID)
        db["sandy_users"].update_one({"_id": UID}, {"$set": {"language": "en"}})  # another worker
        assert users_store.get_user(UID)["language"] == "ar"
        assert submit_background(lambda: users_store.get_user(UID)["language"]).result() == "en"
