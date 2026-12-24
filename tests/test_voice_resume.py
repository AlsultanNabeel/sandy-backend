"""A dropped call's Gemini handle (`voice_ws/resume`) lives in the database both workers share, so a
board back within its grace resumes its session whichever worker takes the reconnect. Kept per
account and device, a minute at most, taken once, the handle and nothing else, and never allowed
to hold a call up (`session._kept_handle`)."""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone

import mongomock
import pytest
from pymongo.errors import PyMongoError

from app import db as appdb
from app.api.voice_ws import resume


@pytest.fixture
def db():
    d = mongomock.MongoClient().db
    appdb.configure(d)
    resume._index_on = None
    yield d
    appdb.reset()


def test_a_handle_kept_by_one_worker_is_taken_by_the_other(db):
    assert resume.keep("u1", "8421", "h9", "m-live")
    # The other worker: nothing of the first one's memory, only the shared database.
    resume._index_on = None
    assert resume.take("u1", "8421") == ("h9", "m-live")
    assert resume.take("u1", "8421") is None, "one handle resumed two calls"


def test_another_account_never_takes_it(db):
    resume.keep("u1", "8421", "h9", "m-live")
    assert resume.take("u2", "8421") is None
    db[resume._COLL].insert_one({"_id": "u2:7777", "account": "u1", "device": "7777", "handle": "x", "model": "m",
                                 "until": datetime.now(timezone.utc) + timedelta(minutes=1)})
    assert resume.take("u2", "7777") is None
    assert resume.take("u1", "8421") == ("h9", "m-live")


def test_it_lapses_and_the_database_drops_it(db):
    resume.keep("u1", "8421", "h9", "m-live")
    index = [i for i in db[resume._COLL].index_information().values() if i["key"] == [("until", 1)]]
    assert index and index[0]["expireAfterSeconds"] == 0
    db[resume._COLL].update_one({"_id": "u1:8421"},
                                {"$set": {"until": datetime.now(timezone.utc) - timedelta(seconds=1)}})
    assert resume.take("u1", "8421") is None


def test_only_the_handle_is_kept_and_a_huge_one_is_not(db):
    resume.keep("u1", "8421", "h9", "m-live")
    row = db[resume._COLL].find_one({"_id": "u1:8421"})
    assert sorted(row) == ["_id", "account", "device", "handle", "model", "until"]
    assert row["until"] <= datetime.now() + timedelta(seconds=resume.KEPT_S + 1)
    assert not resume.keep("u1", "8421", "x" * (resume.MAX_HANDLE + 1), "m-live")
    assert not resume.keep("", "8421", "h", "m") and not resume.keep("u1", "", "h", "m")
    assert not resume.keep("u1", "8421", "h", ""), "a handle kept without the model it opens on"


def test_a_failing_database_is_a_fresh_session_not_an_error(db, monkeypatch):
    class _Broken:
        def __getattr__(self, name):
            def fail(*a, **k):
                raise PyMongoError("down")
            return fail
    monkeypatch.setattr(resume, "_coll", lambda: _Broken())
    assert resume.keep("u1", "8421", "h9", "m-live") is False
    assert resume.take("u1", "8421") is None


def test_a_slow_database_never_holds_the_call(monkeypatch):
    from app.api.voice_ws import session as sess
    monkeypatch.setattr(sess, "_RESUME_STORE_S", 0.05)

    release, answered = threading.Event(), threading.Event()

    def slow(*a):
        release.wait(5)            # a database that answers only once the test lets it
        answered.set()
        return "late"

    async def main():
        got = await sess._kept_handle(slow, "u1", "8421")
        # Seen before the read is let go: the loop's end waits for the read's thread.
        still_reading = not answered.is_set()
        release.set()
        return got, still_reading
    got, still_reading = asyncio.run(main())
    assert got is None and still_reading, "the call waited for the database"


def test_a_row_with_no_model_is_not_resumed(db):
    """A handle opens only on the model that made it; one kept before the model was kept beside
    it is a fresh session."""
    db[resume._COLL].insert_one({"_id": "u1:8421", "account": "u1", "device": "8421", "handle": "h9",
                                 "until": datetime.now(timezone.utc) + timedelta(minutes=1)})
    assert resume.take("u1", "8421") is None
