"""The album as he uses it: a photo is in the album he chose from the moment it is saved,
and the background tagging adds to its tags without taking that album away."""
from __future__ import annotations

import base64

import mongomock
import pytest
from pictures import jpeg
from bson import ObjectId


class FakeGridFS:
    """GridFS has no in-memory stand-in: bytes kept in a dict, by an ObjectId like GridFS's."""

    def __init__(self):
        self.files = {}

    def put(self, data, filename=None, metadata=None):
        oid = ObjectId()
        self.files[oid] = bytes(data)
        return oid


@pytest.fixture()
def album(monkeypatch):
    from app.api.server import create_app
    from app.api.auth_handlers import make_token
    from app.features import photo_album
    from app.utils import thread_pool

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    db = mongomock.MongoClient().db
    c = create_app(mongo_db=db).test_client()
    grid = FakeGridFS()
    monkeypatch.setattr(photo_album, "_gridfs", grid)
    # The tagging runs later, by hand: what the album shows before it is the point.
    later = []
    monkeypatch.setattr(thread_pool, "submit_background", lambda fn, **kw: later.append(fn))
    h = {"Authorization": f"Bearer {make_token('user', user_id='u1')}"}
    return c, h, db, later


def _jpeg():
    return base64.b64encode(jpeg()).decode()


def test_a_photo_is_in_its_album_before_it_is_tagged(album):
    c, h, db, later = album
    r = c.post("/api/photos", json={"image": _jpeg(), "name": "المؤتمر", "album": "سفر"}, headers=h)
    assert r.status_code == 200, r.get_json()
    items = c.get("/api/photos", query_string={"album": "سفر"}, headers=h).get_json()["items"]
    assert [p["name"] for p in items] == ["المؤتمر"]
    names = [a["name"] for a in c.get("/api/photos/albums", headers=h).get_json()["items"]]
    assert names == ["سفر"]


def test_tagging_keeps_the_album_he_chose(album, monkeypatch):
    from app.features import photo_album
    c, h, db, later = album
    c.post("/api/photos", json={"image": _jpeg(), "album": "سفر"}, headers=h)
    monkeypatch.setattr(photo_album, "generate_tags", lambda b, u: ("بحر وشمس", ["بحر", "سفر", "شمس"]))
    for job in later:
        job()
    row = db["sandy_photos"].find_one({})
    assert row["tags"] == ["سفر", "بحر", "شمس"]
    assert row["ai_caption"] == "بحر وشمس"


def test_a_failed_tagging_is_tried_again_and_said(album, monkeypatch, caplog):
    from app.features import photo_album
    c, h, db, later = album
    c.post("/api/photos", json={"image": _jpeg()}, headers=h)
    calls = []
    monkeypatch.setattr(photo_album, "generate_tags", lambda b, u: calls.append(1) or ("", []))
    with caplog.at_level("WARNING"):
        for job in later:
            job()
    assert len(calls) == 2
    assert "no caption or tags" in caplog.text


def test_a_photo_is_renamed_and_moved_to_another_album(album, monkeypatch):
    from app.features import photo_album
    from app.api.auth_handlers import make_token
    c, h, db, later = album
    pid = c.post("/api/photos", json={"image": _jpeg(), "name": "صورة", "album": "سفر"},
                 headers=h).get_json()["id"]
    monkeypatch.setattr(photo_album, "generate_tags", lambda b, u: ("بحر", ["بحر"]))
    for job in later:
        job()

    r = c.patch(f"/api/photos/{pid}", json={"name": "العقبة", "album": "عائلة"}, headers=h)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert item["name"] == "العقبة"
    assert item["albums"] == ["عائلة"]
    assert item["tags"] == ["عائلة", "بحر"]
    assert c.get("/api/photos", query_string={"album": "سفر"}, headers=h).get_json()["items"] == []

    # Out of every album, the model's tags stay.
    item = c.patch(f"/api/photos/{pid}", json={"album": ""}, headers=h).get_json()["item"]
    assert item["albums"] == [] and item["tags"] == ["بحر"] and item["name"] == "العقبة"

    other = {"Authorization": f"Bearer {make_token('user', user_id='u2')}"}
    assert c.patch(f"/api/photos/{pid}", json={"name": "x"}, headers=other).status_code == 404
    assert c.patch("/api/photos/not-an-id", json={"name": "x"}, headers=h).status_code == 404


def test_a_new_photo_comes_back_as_the_album_lists_it(album):
    c, h, db, later = album
    body = c.post("/api/photos", json={"image": _jpeg(), "name": "المؤتمر", "album": "شغل"},
                  headers=h).get_json()
    assert body["item"]["id"] == body["id"]
    assert body["item"]["name"] == "المؤتمر"
    assert body["item"]["albums"] == ["شغل"]
    assert body["item"]["created_at"]


def test_a_photo_sent_again_under_its_id_is_saved_once(album):
    c, h, db, later = album
    body = {"image": _jpeg(), "id": "a" * 32}
    first, again = (c.post("/api/photos", json=body, headers=h).get_json() for _ in range(2))
    assert first["id"] == again["id"] and db["sandy_photos"].count_documents({}) == 1 and len(later) == 1
    c.post("/api/photos", json={"image": _jpeg()}, headers=h)
    assert db["sandy_photos"].count_documents({}) == 2


def test_an_album_past_one_page_reads_its_next_page(album, monkeypatch):
    """Past 200 photos the second page was a 400: the cursor was built for a date, but the
    date is kept as text, so `next` came out as "|<id>"."""
    from app.api import photos_api
    c, h, db, later = album
    monkeypatch.setattr(photos_api, "_PAGE", 3)
    for i in range(7):
        c.post("/api/photos", json={"image": _jpeg(), "name": f"p{i}"}, headers=h)
    # Two photos in the same instant: the id keeps them apart.
    same = db["sandy_photos"].find_one({"name": "p3"})["created_at"]
    db["sandy_photos"].update_one({"name": "p2"}, {"$set": {"created_at": same}})

    seen, cursor, pages = [], None, 0
    while True:
        r = c.get("/api/photos", query_string={"before": cursor} if cursor else {}, headers=h)
        assert r.status_code == 200, r.get_json()
        body = r.get_json()
        seen += [p["name"] for p in body["items"]]
        pages += 1
        cursor = body.get("next")
        if not cursor:
            break
        assert not cursor.startswith("|")
    assert pages == 3
    assert sorted(seen) == [f"p{i}" for i in range(7)]
    assert len(seen) == len(set(seen))


def _picture(width, height):
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (width, height), (200, 60, 20)).save(out, "JPEG")
    return out.getvalue()


def test_the_grid_gets_a_small_copy_and_the_viewer_the_whole_photo(album, monkeypatch):
    import io

    from PIL import Image

    from app.features import photo_album
    c, h, _db, _later = album
    monkeypatch.setattr(photo_album, "photo_bytes", lambda doc: photo_album._gridfs.files[doc["grid_id"]])
    whole = _picture(1600, 1200)
    sent = {"image": base64.b64encode(whole).decode()}
    photo = c.post("/api/photos", json=sent, headers=h).get_json()["id"]
    small = c.get(f"/api/photos/{photo}/file?size=320", headers=h)
    assert small.status_code == 200 and small.mimetype == "image/jpeg"
    assert Image.open(io.BytesIO(small.data)).size == (427, 320)
    assert len(small.data) < len(whole)
    assert c.get(f"/api/photos/{photo}/file", headers=h).data == whole
    # A size that is no number, or one past the photo's own, is the photo as it is.
    assert c.get(f"/api/photos/{photo}/file?size=x", headers=h).data == whole


def test_a_photo_that_cannot_be_read_is_sent_as_it_is():
    from app.features import photo_album
    assert photo_album.smaller(b"not a photo", 320) == b"not a photo"
    tiny = _picture(100, 100)
    assert photo_album.smaller(tiny, 320) == tiny


def test_a_photo_with_no_name_is_named_by_his_clock(monkeypatch):
    """Its title is shown to him: it said the hour of London."""
    from datetime import datetime, timezone

    from app.features import photo_album
    from app.utils.time import USER_TZ

    class Night(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 24, 23, 30, tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(photo_album, "datetime", Night)
    his = Night.now(USER_TZ).strftime("%Y-%m-%d %H:%M")
    assert his.startswith("2026-12-25") and his in photo_album._default_name("")


def test_a_file_that_is_no_picture_is_refused(album):
    c, h, db, _later = album
    r = c.post("/api/photos", json={"image": base64.b64encode(b"just words").decode()}, headers=h)
    assert r.status_code == 400 and r.get_json()["message"] and db["sandy_photos"].count_documents({}) == 0


def test_a_photo_waits_to_be_named_as_a_small_copy(album, monkeypatch):
    import io

    from PIL import Image

    from app.features import photo_album
    c, h, _db, later = album
    big = io.BytesIO()
    Image.effect_noise((2048, 1536), 60).convert("RGB").save(big, "JPEG", quality=90)
    c.post("/api/photos", json={"image": base64.b64encode(big.getvalue()).decode()}, headers=h)
    seen = []
    monkeypatch.setattr(photo_album, "generate_tags", lambda b, u: seen.append(b) or ("بحر", ["بحر"]))
    for job in later:
        job()
    assert min(Image.open(io.BytesIO(seen[0])).size) == photo_album.TAG_SIDE
    assert len(seen[0]) * 3 < len(big.getvalue())
