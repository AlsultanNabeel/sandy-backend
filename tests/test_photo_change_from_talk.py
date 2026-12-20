"""Renaming, moving and deleting one of his photos from the chat and the call (`photo_change`).

Until 20 Dec 2026 only the app's photo viewer renamed a photo, moved it to another album or
deleted it; asked in the chat («سمّي صورة البحر رحلة دهب»), she had no tool. A delete waits for
his yes: a photo deleted does not come back.
"""
from __future__ import annotations

import pytest
from test_brain_photos import FakeGridFS

from app.brain import tools, voice
from app.brain.ctx import TurnCtx


@pytest.fixture()
def album(monkeypatch):
    import mongomock

    from app.db import configure
    from app.features import photo_album
    configure(mongomock.MongoClient().db)
    grid = FakeGridFS()
    grid.delete = lambda oid: grid.files.pop(oid, None)
    monkeypatch.setattr(photo_album, "_gridfs", grid)
    yield photo_album
    configure(None)


def _run(user="u1", confirmed=False, **args):
    ctx = TurnCtx(user_id=user, message="x")
    ctx.confirmed = confirmed
    return tools.execute("photo_change", args, ctx)


def test_offered_in_the_chat_and_on_the_call(album):
    assert "photo_change" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "photo_change" in {d["name"] for d in voice.declarations(True, "u1")}


def test_rename_and_move_like_the_viewer(album):
    p = album.save_photo("u1", b"jpeg", name="IMG_1", albums=["قديم"])
    assert _run(action="rename", id=str(p["_id"]), name="رحلة دهب")["ok"]
    assert _run(action="move", id=str(p["_id"]), album="سفر")["ok"]
    doc = album.get_photo("u1", p["_id"])
    assert doc["name"] == "رحلة دهب" and doc["albums"] == ["سفر"]
    assert _run(action="move", id=str(p["_id"]), album="")["ok"]
    assert album.get_photo("u1", p["_id"])["albums"] == []


def test_delete_waits_for_his_yes_then_the_photo_and_its_file_go(album):
    p = album.save_photo("u1", b"jpeg", name="بحر")
    held = _run(action="delete", id=str(p["_id"]))
    assert held.get("needs_confirmation") and "بحر" in held["summary"]
    assert album.get_photo("u1", p["_id"]) is not None
    assert _run(action="delete", id=str(p["_id"]), confirmed=True)["ok"]
    assert album.get_photo("u1", p["_id"]) is None
    assert p["grid_id"] not in album._gridfs.files


def test_another_users_photo_is_never_changed(album):
    p = album.save_photo("u2", b"jpeg", name="سرّي")
    assert not _run(action="rename", id=str(p["_id"]), name="x")["ok"]
    assert not _run(action="delete", id=str(p["_id"]), confirmed=True)["ok"]
    assert album.get_photo("u2", p["_id"])["name"] == "سرّي"


def test_her_words_about_it_are_backed_by_the_tool():
    """«مسحتها» and «غيّرت اسمها» after the tool ran are kept (`honesty.BACKED_BY`); so is
    «مسحت الزر» after `ir_remote` forgot one."""
    from app.brain import honesty
    assert not honesty.unbacked("مسحت الصورة.", ["photo_change"])
    assert not honesty.unbacked("غيّرت اسم الصورة.", ["photo_change"])
    assert not honesty.unbacked("مسحت الزر.", ["ir_remote"])
