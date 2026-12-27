"""Photos that belong together: a trip, a place, an event, a person, a day, anything he names,
kept as one group with what he told about them. Made from the chat (photos he sends there
included) or from the album, found later by any of it, and one photo may be in several."""
from __future__ import annotations

import base64

import mongomock
import pytest
from pictures import jpeg
from bson import ObjectId

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context, build_user_profile


class FakeGridFS:
    def __init__(self):
        self.files = {}

    def put(self, data, filename=None, metadata=None):
        oid = ObjectId()
        self.files[oid] = bytes(data)
        return oid


@pytest.fixture()
def db(monkeypatch):
    from app.db import configure
    from app.features import photo_album
    from app.utils import thread_pool
    mdb = mongomock.MongoClient().db
    configure(mdb)
    monkeypatch.setattr(photo_album, "_gridfs", FakeGridFS())
    monkeypatch.setattr(thread_pool, "submit_background", lambda fn, **kw: None)
    yield mdb
    configure(None)


def _as(user):
    return active_user_profile_context(build_user_profile({"role": "user", "user_id": user, "sub": user}))


def _run(name, user="u1", confirmed=False, **args):
    with _as(user):
        return tools.execute(name, args, TurnCtx(user_id=user, message="x", confirmed=confirmed))


def _chat_photo(user, name):
    from app.features import attachments
    with _as(user):
        return attachments.save(b"\xff\xd8 " + name.encode(), name, "image/jpeg")["id"]


def test_chat_photos_become_one_group_with_his_story(db):
    sent = [_chat_photo("u1", n) for n in ("sami.jpg", "lina.jpg", "omar.jpg")]
    out = _run("photo_group_save", title="مؤتمر عمّان", kind="مناسبة",
               story="رحت عالمؤتمر وتصورت مع سامي ولينا وعمر", people=["سامي", "لينا", "عمر"],
               date="2026-12-10", attachment_ids=sent)
    assert out["ok"] and len(out["kept"]) == 3 and out["group"]["photos"] == 3
    # Found later by any of it: a person, a word of the story, the kind.
    for words in ("لينا", "تصورت", "مناسبة"):
        found = _run("photos_find", query=words)
        assert [g["title"] for g in found["groups"]] == ["مؤتمر عمّان"], words
        assert len(found["photos"]) == 3
        assert all(p["groups"] == ["مؤتمر عمّان"] for p in found["photos"])


def test_a_chat_photo_kept_twice_is_one_photo(db):
    sent = _chat_photo("u1", "a.jpg")
    first = _run("photo_keep", attachment_ids=[sent])
    again = _run("photo_keep", attachment_ids=[sent], album="سفر")
    assert first["kept"] == again["kept"]
    assert db["sandy_photos"].count_documents({}) == 1


def test_one_photo_in_two_groups_and_a_group_changed_later(db):
    sent = _chat_photo("u1", "x.jpg")
    trip = _run("photo_group_save", title="رحلة العقبة", attachment_ids=[sent])["group"]
    pid = _run("photos_find")["photos"][0]["id"]
    sami = _run("photo_group_save", title="سامي", kind="شخص", photo_ids=[pid])["group"]
    assert _run("photos_find", group=trip["id"])["count"] == 1
    assert _run("photos_find", group=sami["id"])["count"] == 1
    _run("photo_group_save", id=trip["id"], story="غطسنا وشفنا سمك", remove_photo_ids=[pid])
    assert _run("photos_find", group=trip["id"])["count"] == 0
    assert _run("photos_find", query="غطسنا")["groups"][0]["story"] == "غطسنا وشفنا سمك"
    # The group goes; the photo stays in the album.
    asked = _run("photo_group_delete", id=sami["id"])
    assert asked["needs_confirmation"] and "سامي" in asked["summary"]
    assert _run("photo_group_delete", confirmed=True, id=sami["id"])["ok"]
    assert _run("photos_find")["count"] == 1


def test_another_users_chat_photo_or_group_is_out_of_reach(db):
    theirs = _chat_photo("u2", "secret.jpg")
    assert not _run("photo_keep", attachment_ids=[theirs])["ok"]
    group = _run("photo_group_save", user="u2", title="خاص")["group"]
    assert not _run("photo_group_save", id=group["id"], story="x")["ok"]
    assert not _run("photo_group_delete", id=group["id"])["ok"]
    assert _run("photos_find", query="خاص")["groups"] == []


def test_a_photo_sent_in_the_chat_carries_its_id_to_the_model_and_to_memory():
    from app.brain import said_with
    shot = {"_id": "abc123", "kind": "image", "name": "sami.jpg", "data": b"x", "mime": "image/jpeg"}
    parts = said_with.user_content("خلّيها بالألبوم", [shot])
    assert "id=abc123" in parts[0]["text"]
    assert "id=abc123" in said_with.remembered_line("خلّيها بالألبوم", [shot])


# ── from the album ────────────────────────────────────────────────────────────

@pytest.fixture()
def app_client(monkeypatch):
    from app.api.server import create_app
    from app.api.auth_handlers import make_token
    from app.features import photo_album
    from app.utils import thread_pool
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    mdb = mongomock.MongoClient().db
    c = create_app(mongo_db=mdb).test_client()
    monkeypatch.setattr(photo_album, "_gridfs", FakeGridFS())
    monkeypatch.setattr(thread_pool, "submit_background", lambda fn, **kw: None)
    h = lambda u: {"Authorization": f"Bearer {make_token('user', user_id=u)}"}  # noqa: E731
    return c, h


def _upload(c, h, **extra):
    body = {"image": base64.b64encode(jpeg()).decode(), **extra}
    return c.post("/api/photos", json=body, headers=h).get_json()["id"]


def test_groups_from_the_album(app_client):
    c, h = app_client
    one, two = _upload(c, h("u1")), _upload(c, h("u1"))
    made = c.post("/api/photos/groups", headers=h("u1"), json={
        "title": "عرس أحمد", "kind": "مناسبة", "people": ["أحمد"], "photo_ids": [one]}).get_json()["item"]
    assert made["count"] == 1 and made["cover"] == one
    third = _upload(c, h("u1"), group=made["id"])
    c.patch(f"/api/photos/groups/{made['id']}", headers=h("u1"),
            json={"story": "سهرة حلوة", "add": [two], "remove": [one]})
    ids = [p["id"] for p in c.get("/api/photos", query_string={"group": made["id"]},
                                  headers=h("u1")).get_json()["items"]]
    assert sorted(ids) == sorted([two, third])
    listed = c.get("/api/photos/groups", headers=h("u1")).get_json()["items"]
    assert [(g["title"], g["story"], g["count"]) for g in listed] == [("عرس أحمد", "سهرة حلوة", 2)]
    photo = next(p for p in c.get("/api/photos", headers=h("u1")).get_json()["items"] if p["id"] == two)
    assert photo["groups"] == [made["id"]]
    # Someone else can neither see, change nor delete it.
    assert c.get("/api/photos/groups", headers=h("u2")).get_json()["items"] == []
    assert c.patch(f"/api/photos/groups/{made['id']}", headers=h("u2"), json={"title": "x"}).status_code == 404
    assert c.delete(f"/api/photos/groups/{made['id']}", headers=h("u2")).status_code == 404
    assert c.delete(f"/api/photos/groups/{made['id']}", headers=h("u1")).get_json()["ok"]
    assert len(c.get("/api/photos", headers=h("u1")).get_json()["items"]) == 3


def test_a_group_needs_a_title(app_client):
    c, h = app_client
    assert c.post("/api/photos/groups", headers=h("u1"), json={"story": "x"}).status_code == 400
