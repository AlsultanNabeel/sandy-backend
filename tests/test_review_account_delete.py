"""A partial erase is reported as partial and keeps the account row; the chat
threads are erased with everything else."""
from datetime import datetime, timezone

import mongomock
import pytest
from collections_in_code import opened
from cryptography.fernet import Fernet
from pymongo.errors import PyMongoError

from app import db as appdb
from app.api.voice_ws import inbox
from app.api.voice_ws import tools as voice_tools
from app.brain import stm, stops
from app.features import (
    account_delete, allowance, monitor, push_tokens_store, speaker_id, usage_store,
)
from app.services import nudge_scheduler


def _db():
    d = mongomock.MongoClient().db
    d.sandy_users.insert_one({"_id": "u1"})
    d.sandy_items.insert_one({"user_id": "u1"})
    d.conversations.insert_one({"_id": "c1", "user_id": "u1", "messages": []})
    d.conversations.insert_one({"_id": "c2", "user_id": "u2", "messages": ["keep"]})
    appdb.configure(d)
    return d


def test_chat_threads_are_erased():
    d = _db()
    r = account_delete.delete_account("u1")
    assert r["ok"]
    assert d.conversations.find_one({"_id": "c1"}) is None
    assert d.conversations.find_one({"_id": "c2"}) is not None
    appdb.reset()


def test_partial_erase_keeps_the_account(monkeypatch):
    d = _db()
    real = d.__getitem__

    class _Broken:
        def delete_many(self, *_a, **_k):
            raise PyMongoError("down")

    monkeypatch.setattr(type(d), "__getitem__",
                        lambda self, n: _Broken() if n == "sandy_items" else real(n))
    r = account_delete.delete_account("u1")
    assert not r["ok"] and r["error"] == "partial"
    assert d.sandy_users.find_one({"_id": "u1"}) is not None
    appdb.reset()


def test_photo_bytes_in_gridfs_are_erased():
    """Photo bytes live in GridFS (`sandy_photo_files.files/.chunks`), which has
    no user field; only the metadata rows used to be deleted."""
    d = _db()
    for gid, owner in (("g-mine", "u1"), ("g-theirs", "u2")):
        d["sandy_photo_files.files"].insert_one({"_id": gid})
        d["sandy_photo_files.chunks"].insert_one({"files_id": gid, "n": 0, "data": b"x"})
        d.sandy_photos.insert_one({"chat_id": owner, "grid_id": gid})

    assert account_delete.delete_account("u1")["ok"]
    assert d["sandy_photo_files.files"].find_one({"_id": "g-mine"}) is None
    assert d["sandy_photo_files.chunks"].find_one({"files_id": "g-mine"}) is None
    assert d["sandy_photo_files.files"].find_one({"_id": "g-theirs"}) is not None
    assert d.sandy_photos.count_documents({"chat_id": "u1"}) == 0
    appdb.reset()


def _enrolling(d, monkeypatch):
    from app.features import speaker_id
    monkeypatch.setattr(speaker_id, "can_save", lambda: True)

    assert speaker_id.start_enrollment("u1")
    assert speaker_id.start_enrollment("u2")
    d.sandy_voice_enroll.update_one({"_id": "u1"}, {"$push": {"clips": b"\x01" * 64}})


def test_voice_learning_clips_go_with_the_account(monkeypatch):
    """Raw recordings of the owner's voice, kept while «صوتي» learns, are the most
    personal thing on the server; a deleted account takes them too."""
    d = _db()
    _enrolling(d, monkeypatch)
    assert account_delete.delete_account("u1")["ok"]
    assert d.sandy_voice_enroll.find_one({"_id": "u1"}) is None
    assert d.sandy_voice_enroll.find_one({"_id": "u2"}) is not None
    appdb.reset()


def test_voice_learning_clips_go_with_a_reset(monkeypatch):
    d = _db()
    _enrolling(d, monkeypatch)
    assert account_delete.wipe_account_data("u1")["ok"]
    assert d.sandy_voice_enroll.find_one({"_id": "u1"}) is None
    appdb.reset()


def test_an_abandoned_voice_learning_expires_on_its_own():
    """Learning that never finished (the robot never spoke again) is cleared by the
    database when its window ends, not only when someone next asks about it."""
    from app import bootstrap

    d = _db()
    bootstrap.ensure_indexes()
    ttl = [ix for ix in d.sandy_voice_enroll.index_information().values()
           if ix.get("key") == [("until", 1)]]
    assert ttl and ttl[0].get("expireAfterSeconds") == 0
    appdb.reset()


def _stopped(d):
    from app.brain import stops

    stops.request("u1", "c1", "نص رد ما خلص")
    stops.request("u1", "c2", "رد تاني")
    stops.request("u12", "c1", "حساب تاني بيبلّش بنفس الحروف")


def test_stopped_replies_go_with_the_account():
    """A stop that came after its turn ended is never taken, and it holds reply text."""
    d = _db()
    _stopped(d)
    assert account_delete.delete_account("u1")["ok"]
    assert d.turn_stops.count_documents({"_id": {"$regex": "^u1:"}}) == 0
    assert d.turn_stops.find_one({"_id": "u12:c1"}) is not None
    appdb.reset()


def test_stopped_replies_go_with_a_reset():
    d = _db()
    _stopped(d)
    assert account_delete.wipe_account_data("u1")["ok"]
    assert d.turn_stops.count_documents({"_id": {"$regex": "^u1:"}}) == 0
    appdb.reset()


def test_a_stop_nobody_took_expires():
    from app import bootstrap

    d = _db()
    bootstrap.ensure_indexes()
    ttl = [ix for ix in d.turn_stops.index_information().values()
           if ix.get("key") == [("at", 1)]]
    assert ttl and ttl[0].get("expireAfterSeconds")
    appdb.reset()


def test_a_reset_rebuilds_the_voice_instruction(monkeypatch):
    """The voice instruction is cached per tenant version, on every worker. A reset
    that erases the facts without moving the version kept serving the old ones."""
    from app.api.voice_ws import tools
    from app.utils import prompt_prewarm, thread_pool

    _db()
    tools.clear_instruction_cache()
    built = iter(["حقائق قديمة", "من أول وجديد"])
    monkeypatch.setattr(tools, "_system_instruction_body", lambda *_a: next(built))
    monkeypatch.setattr(thread_pool, "submit_background", lambda fn, *a, **_k: fn(*a))
    monkeypatch.setattr(prompt_prewarm, "schedule", lambda *_a: None)

    assert tools._cached_system_instruction("u1", False) == "حقائق قديمة"
    assert account_delete.wipe_account_data("u1")["ok"]
    assert tools._cached_system_instruction("u1", False) == "من أول وجديد"
    tools.clear_instruction_cache()
    appdb.reset()


def _photo(d):
    d["sandy_photo_files.files"].insert_one({"_id": "g1"})
    d["sandy_photo_files.chunks"].insert_one({"files_id": "g1", "n": 0, "data": b"x"})
    d.sandy_photos.insert_one({"user_id": "u1", "grid_id": "g1"})


def test_photo_rows_stay_when_their_files_could_not_go(monkeypatch):
    """The rows are the only way to find a photo's bytes. Erased after the bytes
    failed, the bytes stayed for ever; kept, the next try finishes the job."""
    d = _db()
    _photo(d)
    real = account_delete._erase_photo_blobs

    def down(*_a):
        raise PyMongoError("down")

    monkeypatch.setattr(account_delete, "_erase_photo_blobs", down)
    r = account_delete.delete_account("u1")
    assert not r["ok"] and r["error"] == "partial"
    assert d.sandy_photos.find_one({"grid_id": "g1"}) is not None
    assert d.sandy_items.count_documents({}) == 0   # the rest went

    monkeypatch.setattr(account_delete, "_erase_photo_blobs", real)
    assert account_delete.delete_account("u1")["ok"]
    assert d["sandy_photo_files.files"].find_one({"_id": "g1"}) is None
    assert d.sandy_photos.find_one({"grid_id": "g1"}) is None
    assert d.sandy_users.find_one({"_id": "u1"}) is None
    appdb.reset()


def test_a_partial_reset_or_delete_tells_the_user(monkeypatch):
    """A half-done erase answers in words the app shows: what happened and that
    asking again carries on from where it stopped."""
    from app.api.auth_handlers import make_token
    from app.api.server import create_app

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    d = _db()
    c = create_app(mongo_db=d).test_client()
    appdb.configure(d)
    monkeypatch.setattr(account_delete, "_erase_photo_blobs",
                        lambda *_a: (_ for _ in ()).throw(PyMongoError("down")))
    _photo(d)
    auth = {"Authorization": f"Bearer {make_token('user', user_id='u1')}"}

    r = c.post("/api/account/reset", json={"confirm": "RESET"}, headers=auth)
    body = r.get_json()
    assert r.status_code == 500 and body["error"] == "partial" and body["message"]
    r = c.delete("/api/account", json={"confirm": "DELETE"}, headers=auth)
    body = r.get_json()
    assert r.status_code == 500 and body["error"] == "partial" and body["message"]
    appdb.reset()


def test_deleting_revokes_every_token_before_anything_is_erased(monkeypatch):
    """The first thing a delete does is move the account's generation and drop the
    kept answer, so every token of the account dies at once — before the robots are
    released or a row goes, and even when the erase stops halfway."""
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.features import node_store

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    d = _db()
    c = create_app(mongo_db=d).test_client()
    appdb.configure(d)
    auth = {"Authorization": f"Bearer {make_token('user', user_id='u1')}"}
    assert c.get("/api/account", headers=auth).status_code == 200   # the answer is kept

    seen = {}
    monkeypatch.setattr(node_store, "list_nodes", lambda: [{"node_id": "n1"}])
    monkeypatch.setattr(node_store, "unpair_node", lambda _n: seen.update(
        gen_at_unpair=d.sandy_users.find_one({"_id": "u1"}).get("token_gen")) or {"ok": True})
    monkeypatch.setattr(account_delete, "_erase_photo_blobs",
                        lambda *_a: (_ for _ in ()).throw(PyMongoError("down")))
    _photo(d)

    r = c.delete("/api/account", json={"confirm": "DELETE"}, headers=auth)
    assert r.status_code == 500 and r.get_json()["error"] == "partial"
    assert seen["gen_at_unpair"] == 1
    assert c.get("/api/account", headers=auth).status_code == 401
    appdb.reset()


def test_his_rules_and_suggestions_go_with_the_account_and_with_a_reset():
    """Phase five: his rules and what she offers him (`rules_store`, `suggestions_store`) are
    his; another's stay."""
    for erase in (account_delete.delete_account, account_delete.wipe_account_data):
        d = _db()
        for name in ("sandy_rules", "sandy_suggestions"):
            d[name].insert_many([{"_id": "r1", "user_id": "u1", "text": "بلا إيموجي"},
                                 {"_id": "r2", "user_id": "u2", "text": "no emojis"}])
        assert erase("u1")["ok"]
        for name in ("sandy_rules", "sandy_suggestions"):
            assert d[name].find_one({"_id": "r1"}) is None
            assert d[name].find_one({"_id": "r2"}) is not None
        appdb.reset()


# The collections nothing opens through the account's scope, which would write his id on each row
# by itself: each with a store's own write into it, so the test below sees the row as it is kept.
NOW = datetime.now(timezone.utc)
WRITERS = {
    "sandy_call_inbox": lambda db: inbox.put("u1", "job-1", "خلص"),
    "sandy_monitor": lambda db: monitor._open(db, "robot:gone:8421", "robot", ["u1"], NOW, owner="u1"),
    "sandy_nudge_locks": lambda db: nudge_scheduler._claim_daily_lock(db, "u1", "2026-12-27"),
    "sandy_prompt_cache": lambda db: voice_tools._shared_put("u1", 1, False, "نص"),
    "sandy_push_tokens": lambda db: push_tokens_store.register_token("u1", "tok-1"),
    "sandy_stm": lambda db: stm.save("t1", "u1", "مرحبا", "أهلين"),
    "sandy_usage_daily": lambda db: usage_store.check_and_record("u1", daily_limit=9, per_min_limit=9),
    "sandy_usage_monthly": lambda db: allowance.add("u1", {"chat": 0.01}),
    "sandy_usage_rl": lambda db: usage_store.within_minute_limit("u1", "search", 9),
    "sandy_voice_enroll": lambda db: speaker_id.start_enrollment("u1"),
    "sandy_voiceprints": lambda db: speaker_id._save_profile("u1", b"x" * 8, 3),
    "turn_stops": lambda db: stops.request("u1", "t1", "كان"),
}


def _erased():
    return {*account_delete._BY_USER, *account_delete._BY_ID, *account_delete._BY_ID_PREFIX,
            account_delete._STM}


def test_a_store_outside_the_scope_has_its_write_tried_here():
    by_scope = {o.name for o in opened() if not o.raw}
    assert _erased() - by_scope == set(WRITERS), (
        "an erased collection written outside the account's scope needs its writer in WRITERS")


@pytest.mark.parametrize("name", sorted(WRITERS))
def test_the_erase_finds_what_the_store_wrote(monkeypatch, name):
    """Named for deletion is not enough: the row must carry what the erase looks for."""
    monkeypatch.setattr(speaker_id, "_get_fernet", lambda key=Fernet(Fernet.generate_key()): key)
    d = _db()
    WRITERS[name](d)
    assert d[name].count_documents({}) > 0, "the writer kept nothing"
    assert account_delete.delete_account("u1")["ok"]
    assert list(d[name].find()) == []
    appdb.reset()
