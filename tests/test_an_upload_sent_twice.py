"""The same upload sent twice, one after the other or at once, is kept once (B7b-12); two picks
of the same picture are two."""
from __future__ import annotations

import base64
import threading

import pytest
from brain_fakes import brain_db  # noqa: F401
from test_attachments import _h, c  # noqa: F401

from app.features import photo_album

TEXT = base64.b64encode(b"the same words").decode()


def _send(c, uid="userA", **extra):  # noqa: F811
    r = c.post("/api/attachments", headers=_h(uid),
               json={"data": TEXT, "name": "a.txt", "mime": "text/plain", **extra})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["item"]["id"]


def test_one_pick_is_one_file_and_one_unit_of_the_day(c, brain_db, monkeypatch):  # noqa: F811
    from app.api import attachments_api
    metered = []
    monkeypatch.setattr(attachments_api, "meter_claims", lambda claims: metered.append(1))
    first = _send(c, id="pick-0001")
    assert _send(c, id="pick-0001") == first and len(metered) == 1
    assert _send(c, id="pick-0002") != first
    assert _send(c) != _send(c)                               # an app that sends no id
    other = _send(c, uid="userB", id="pick-0001")             # another account's own
    assert other != first
    assert brain_db.sandy_attachments.count_documents({"user_id": "userA"}) == 4


@pytest.fixture
def album(brain_db, monkeypatch):  # noqa: F811
    files = []

    class Files:
        def put(self, data, **kw):
            files.append(len(files))
            return files[-1]

        def delete(self, grid_id):
            files.remove(grid_id)
    monkeypatch.setattr(photo_album, "_gridfs", Files())
    return files


def test_a_photo_sent_twice_at_once_is_one_row_and_one_file(album, brain_db, monkeypatch):  # noqa: F811
    both = threading.Barrier(2)
    asked = threading.local()
    real = photo_album.by_file_id

    def together(*a):
        found = real(*a)
        if not getattr(asked, "once", False):
            asked.once = True
            both.wait(3)          # neither sees the other's row
        return found
    monkeypatch.setattr(photo_album, "by_file_id", together)
    saved = []
    threads = [threading.Thread(target=lambda: saved.append(
        photo_album.save_photo("userA", b"jpeg", file_unique_id="pick-0001"))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(saved) == 2 and saved[0]["_id"] == saved[1]["_id"]
    assert brain_db.sandy_photos.count_documents({}) == 1 and len(album) == 1
