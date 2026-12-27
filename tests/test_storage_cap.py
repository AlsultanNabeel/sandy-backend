"""The database does not fill up (B6-05, B7b-02, B7b-05, B7a-17): an account has a share of it,
a habit's tick keeps no vector, a photo's bytes never outlive its row, and his layout's undo
copies are not read with the account."""
from __future__ import annotations

import base64

import mongomock
import pytest
from bson import ObjectId
from pymongo.errors import OperationFailure

from accounts import agreed
from app.api.auth_handlers import make_token
from app.brain import lang
from app.features import photo_album, screen_layout, storage_cap, users_store
from app.utils.user_profiles import active_user_profile_context
from brain_fakes import A, brain_db  # noqa: F401


class Grid:
    """GridFS over the test database: the files' rows as GridFS writes them."""

    def __init__(self, db):
        self.files, self.broken = db["sandy_photo_files.files"], False

    def put(self, data, filename=None, metadata=None):
        return self.files.insert_one({"_id": ObjectId(), "length": len(data), "filename": filename,
                                      "metadata": metadata}).inserted_id

    def delete(self, grid_id):
        if self.broken:
            raise OperationFailure("down")
        self.files.delete_one({"_id": grid_id})


@pytest.fixture()
def app(monkeypatch):
    from app import config
    from app.api.server import create_app
    from app.features import usage_store
    from app.utils import thread_pool
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setattr(config, "JWT_SECRET", "x" * 32)
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    monkeypatch.setattr(thread_pool, "submit_background", lambda fn, **kw: None)
    db = mongomock.MongoClient().db
    db["sandy_users"].insert_many([agreed(_id="u1"), agreed(_id="u2")])
    client = create_app(mongo_db=db).test_client()
    monkeypatch.setattr(photo_album, "_gridfs", Grid(db))
    return client, db


def _h(uid):
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _photo(size=100):
    return {"image": base64.b64encode(b"P6 1 1 255\n".ljust(size, b"p")).decode()}


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_photo_past_his_share_is_refused_in_plain_words_and_only_his(app, monkeypatch, language):
    client, db = app
    db["sandy_users"].update_one({"_id": "u1"}, {"$set": {"language": language}})
    monkeypatch.setattr(storage_cap, "MAX_BYTES", 250)
    assert client.post("/api/photos", json=_photo(), headers=_h("u1")).status_code == 200
    up = client.post("/api/attachments", headers=_h("u1"),
                     json={"data": _photo()["image"], "name": "a.jpg", "mime": "image/jpeg"})
    assert up.status_code == 200, up.get_json()
    r = client.post("/api/photos", json=_photo(), headers=_h("u1"))
    assert r.status_code == 413 and r.get_json()["error"] == "storage_full"
    assert r.get_json()["message"] == lang.PHRASES["storage_full"][language]
    up = client.post("/api/attachments", headers=_h("u1"),
                     json={"data": _photo()["image"], "name": "a.jpg", "mime": "image/jpeg"})
    assert up.status_code == 413 and up.get_json()["error"] == "storage_full"
    assert client.post("/api/photos", json=_photo(), headers=_h("u2")).status_code == 200
    # Room again once he deletes one.
    mine = client.get("/api/photos", headers=_h("u1")).get_json()["items"][0]["id"]
    assert client.delete(f"/api/photos/{mine}", headers=_h("u1")).status_code == 200
    assert client.post("/api/photos", json=_photo(), headers=_h("u1")).status_code == 200


def test_a_photo_whose_bytes_stay_keeps_its_row_until_they_go(app):
    client, db = app
    pid = client.post("/api/photos", json=_photo(), headers=_h("u1")).get_json()["id"]
    photo_album._gridfs.broken = True
    assert client.delete(f"/api/photos/{pid}", headers=_h("u1")).status_code == 503
    assert db["sandy_photos"].count_documents({}) == 1
    photo_album._gridfs.broken = False
    assert client.delete(f"/api/photos/{pid}", headers=_h("u1")).get_json() == {"ok": True}
    assert db["sandy_photos"].count_documents({}) == db["sandy_photo_files.files"].count_documents({}) == 0


def test_a_photo_whose_row_failed_leaves_no_bytes(app, monkeypatch):
    _client, db = app

    def down(*_a, **_k):
        raise OperationFailure("down")
    monkeypatch.setattr(mongomock.collection.Collection, "insert_one", lambda self, doc, *a, _r=mongomock.
                        collection.Collection.insert_one, **k: down() if self.name == "sandy_photos"
                        else _r(self, doc, *a, **k))
    with pytest.raises(OperationFailure):
        photo_album.save_photo("u1", b"photo")
    assert db["sandy_photo_files.files"].count_documents({}) == 0


def test_erasing_the_account_finds_a_file_whose_row_was_lost(app):
    from app.features import account_delete
    client, db = app
    for uid in ("u1", "u2"):
        client.post("/api/photos", json=_photo(), headers=_h(uid))
    db["sandy_photos"].delete_many({})
    assert account_delete._erase_photo_blobs(db, ["u1"]) == 1
    assert [f["metadata"]["user_id"] for f in db["sandy_photo_files.files"].find()] == ["u2"]


def test_a_habit_tick_asks_for_no_vector(brain_db, monkeypatch):  # noqa: F811
    from app.blocks import entries
    asked = []
    monkeypatch.setattr(entries, "embed_text", lambda text: asked.append(text) or [0.1])
    with active_user_profile_context(A):
        entries.add("habit", "walk", {"habit_item_id": "h1", "date": "2026-12-23"})
        assert asked == []
        entries.add("note", "the sea was calm")
    assert asked == ["the sea was calm"]


def test_the_account_is_read_without_his_layouts_undo_copies(brain_db):  # noqa: F811
    brain_db["sandy_users"].insert_one({"_id": "userA", "name": "Sam"})
    with active_user_profile_context(A):
        doc = screen_layout.get("userA")
        for rev in range(3):
            doc = screen_layout.save("userA", doc, rev)
        row = users_store.get_user("userA")
        assert row["name"] == "Sam" and "ui_layout" in row and "ui_layout_history" not in row
        assert screen_layout.get("userA")["can_undo"]
        assert screen_layout.step("userA", "back")["rev"] == 4


def test_two_first_saves_at_once_are_not_both_kept(brain_db, monkeypatch):  # noqa: F811
    brain_db["sandy_users"].insert_one({"_id": "userA"})
    with active_user_profile_context(A):
        doc = screen_layout.get("userA")
        before = screen_layout._row("userA")
        screen_layout.save("userA", doc, 0)
        rows = iter([before])
        real = screen_layout._row
        monkeypatch.setattr(screen_layout, "_row", lambda uid: next(rows, None) or real(uid))
        with pytest.raises(screen_layout.Stale):
            screen_layout.save("userA", doc, 0)
