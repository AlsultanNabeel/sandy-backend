"""The album past its first few hundred photos: every photo reachable in pages, a search
over all of them (it looked at the newest 500), and every album named."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import mongomock
import pytest
from bson import ObjectId


@pytest.fixture()
def album(monkeypatch):
    from app.api.server import create_app
    from app.api.auth_handlers import make_token

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    db = mongomock.MongoClient().db
    c = create_app(mongo_db=db).test_client()
    from app.features import photo_album
    # The bytes store (GridFS) has no in-memory stand-in; listing never touches it.
    monkeypatch.setattr(photo_album, "_gridfs", object())
    h = {"Authorization": f"Bearer {make_token('user', user_id='u1')}"}
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def add(n, *, tags=(), caption=""):
        base = db["sandy_photos"].count_documents({})
        db["sandy_photos"].insert_many([
            # As `save_photo` keeps a photo: an ObjectId, and the time as ISO text in UTC.
            {"_id": ObjectId(), "chat_id": "u1", "name": f"صورة {base + i}",
             "ai_caption": caption, "tags": list(tags),
             "created_at": (start + timedelta(minutes=base + i)).isoformat()}
            for i in range(n)])
    add.db = db
    return c, h, add


def test_every_photo_comes_in_pages(album):
    c, h, add = album
    add(250)
    seen, cursor = [], None
    for _ in range(5):
        q = {"before": cursor} if cursor else {}
        body = c.get("/api/photos", query_string=q, headers=h).get_json()
        seen += [p["id"] for p in body["items"]]
        cursor = body.get("next")
        if not cursor:
            break
    assert len(seen) == 250 and len(set(seen)) == 250


def test_a_search_reaches_the_oldest_photo(album):
    c, h, add = album
    add(1, caption="البحر الميت مع العيلة")
    add(600)
    body = c.get("/api/photos", query_string={"q": "البحر"}, headers=h).get_json()
    assert [p["caption"] for p in body["items"]] == ["البحر الميت مع العيلة"]


def test_an_album_only_old_photos_have_is_still_listed(album):
    c, h, add = album
    add(1, tags=["عرس"])
    add(600)
    names = [a["name"] for a in c.get("/api/photos/albums", headers=h).get_json()["items"]]
    assert "عرس" in names


def test_photos_kept_with_a_datetime_still_come_in_pages(album):
    """A photo whose time was kept as a datetime (not as `save_photo`'s ISO text) still pages:
    the cursor's time is tried as text and as a datetime. Two share a time; the id parts them."""
    c, h, add = album
    add(250)
    coll = add.db["sandy_photos"]
    for row in list(coll.find({}, {"created_at": 1}).limit(1000)):
        coll.update_one({"_id": row["_id"]},
                        {"$set": {"created_at": datetime.fromisoformat(row["created_at"])}})
    first = coll.find_one({"name": "صورة 10"})
    coll.update_one({"name": "صورة 11"}, {"$set": {"created_at": first["created_at"]}})
    seen, cursor = [], None
    for _ in range(5):
        q = {"before": cursor} if cursor else {}
        r = c.get("/api/photos", query_string=q, headers=h)
        assert r.status_code == 200, r.get_json()
        seen += [p["id"] for p in r.get_json()["items"]]
        cursor = r.get_json().get("next")
        if not cursor:
            break
    assert len(seen) == 250 and len(set(seen)) == 250
