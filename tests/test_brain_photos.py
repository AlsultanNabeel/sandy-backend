"""Sandy reads his album: a photo he added in the app is found by her, by its words or its
album, and she can look at it. Before 15 Dec 2026 the album was the app's alone and «شو في
بسجل الصور» read a log kind nothing wrote, so she said there was nothing."""
from __future__ import annotations

import mongomock
import pytest
from bson import ObjectId

from app.brain import tools
from app.brain.ctx import TurnCtx


class FakeFile:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data


class FakeGridFS:
    def __init__(self):
        self.files = {}

    def put(self, data, filename=None, metadata=None):
        oid = ObjectId()
        self.files[oid] = bytes(data)
        return oid

    def get(self, oid):
        return FakeFile(self.files[oid])


@pytest.fixture()
def album(monkeypatch):
    from app.db import configure
    from app.features import photo_album
    db = mongomock.MongoClient().db
    configure(db)
    grid = FakeGridFS()
    monkeypatch.setattr(photo_album, "_gridfs", grid)
    yield photo_album
    configure(None)


def _run(name, user="u1", **args):
    return tools.execute(name, args, TurnCtx(user_id=user, message="x"))


def test_the_album_tools_are_offered_with_the_album(album):
    names = {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert {"photos_find", "photo_look"} <= names


def test_a_photo_added_in_the_app_is_found_by_her(album):
    saved = album.save_photo("u1", b"jpeg", name="مع سامي", albums=["المؤتمر"])
    album.set_ai_metadata(saved["_id"], "شابين بقاعة مؤتمرات", ["مؤتمر", "قاعة"])
    out = _run("photos_find", query="قاعة")
    assert out["ok"] and [p["name"] for p in out["photos"]] == ["مع سامي"]
    by_album = _run("photos_find", album="المؤتمر")
    assert [p["id"] for p in by_album["photos"]] == [str(saved["_id"])]
    # An album's name said as words finds it too.
    assert _run("photos_find", query="المؤتمر")["count"] == 1
    # With nothing asked: his newest photos.
    assert _run("photos_find")["count"] == 1


def test_another_users_photo_is_neither_found_nor_looked_at(album, monkeypatch):
    saved = album.save_photo("u2", b"jpeg", name="سرّي")
    monkeypatch.setattr(album, "look", lambda *a: "seen")
    assert _run("photos_find")["count"] == 0
    out = _run("photo_look", id=str(saved["_id"]))
    assert not out["ok"]


def test_she_looks_at_the_photo_itself(album, monkeypatch):
    saved = album.save_photo("u1", b"the bytes", name="اللوحة")
    seen = []
    monkeypatch.setattr(album, "look", lambda data, q, uid: seen.append((data, q, uid)) or "لوحة مكتوب عليها أهلا")
    out = _run("photo_look", id=str(saved["_id"]), question="شو مكتوب؟")
    assert out["ok"] and out["seen"] == "لوحة مكتوب عليها أهلا" and out["name"] == "اللوحة"
    assert seen == [(b"the bytes", "شو مكتوب؟", "u1")]


def test_a_look_that_fails_is_a_refusal_not_an_answer(album, monkeypatch):
    saved = album.save_photo("u1", b"x")
    monkeypatch.setattr(album, "look", lambda *a: None)
    out = _run("photo_look", id=str(saved["_id"]))
    assert not out["ok"] and "seen" not in out


def test_the_dead_photo_log_kind_is_gone():
    from app.blocks.kinds import LOG, get_kind
    assert get_kind(LOG, "photo") is None
