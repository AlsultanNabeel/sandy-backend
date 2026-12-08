"""Listening sessions (`features/listen_store`): his only, sealed, gone in thirty days or at
once when dropped, and kept by the tick when a call left one open."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.features import listen_store as LS
from app.utils.user_profiles import active_user_profile_context


def _as(profile, fn, *a, **kw):
    with active_user_profile_context(profile):
        return fn(*a, **kw)


def test_one_user_never_sees_anothers_session(brain_db):  # noqa: F811
    sid = _as(A, LS.open_session, "app", "ar")
    _as(A, LS.append, sid, 0, ["كلام خاص"])
    assert _as(B, LS.get, sid) is None
    assert not _as(B, LS.append, sid, 1, ["دخيل"])
    assert not _as(B, LS.discard, sid)
    assert _as(B, LS.latest, (LS.OPEN,)) is None
    assert _as(A, LS.lines, _as(A, LS.get, sid)) == ["كلام خاص"]


def test_the_words_are_sealed_with_a_key(brain_db, monkeypatch):  # noqa: F811
    from cryptography.fernet import Fernet

    from app.utils import ltm_crypto
    monkeypatch.setenv("SANDY_LTM_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(ltm_crypto, "_fernet", None, raising=False)
    monkeypatch.setattr(ltm_crypto, "_init_attempted", False)
    sid = _as(A, LS.open_session, "robot", "ar")
    _as(A, LS.append, sid, 0, ["التسليم الخميس"])
    raw = brain_db[LS.COLLECTION].find_one({"_id": sid})
    assert "التسليم" not in str(raw["segments"])
    assert _as(A, LS.lines, raw) == ["التسليم الخميس"]


def test_batches_keep_their_order_and_one_batch_twice_is_kept_once(brain_db):  # noqa: F811
    sid = _as(A, LS.open_session, "app", "en")
    _as(A, LS.append, sid, 1, ["second", ""])
    _as(A, LS.append, sid, 0, ["first"])
    _as(A, LS.append, sid, 1, ["second again"])
    assert _as(A, LS.lines, _as(A, LS.get, sid)) == ["first", "second"]


def test_an_ended_session_goes_in_thirty_days_a_dropped_one_at_once(brain_db):  # noqa: F811
    sid = _as(A, LS.open_session, "app", "ar")
    _as(A, LS.append, sid, 0, ["كلام"])
    assert _as(A, LS.end, sid, 125.0)
    row = brain_db[LS.COLLECTION].find_one({"_id": sid})
    assert row["status"] == LS.ENDED and row["listened_s"] == 125.0
    assert row["expire_at"] - row["ended_at"] == timedelta(days=LS.KEPT_DAYS)
    assert _as(A, LS.discard, sid)
    row = brain_db[LS.COLLECTION].find_one({"_id": sid})
    assert row["status"] == LS.DISCARDED and row["segments"] == []
    assert row["expire_at"] == row["updated_at"]
    LS.init_listen_store(brain_db)
    ttl = [i for i in brain_db[LS.COLLECTION].index_information().values()
           if i.get("expireAfterSeconds") == 0]
    assert ttl and ttl[0]["key"] == [("expire_at", 1)]


def test_a_session_a_call_left_open_is_kept_by_the_tick(brain_db, monkeypatch):  # noqa: F811
    from app.brain import tools_listen
    monkeypatch.setattr(tools_listen, "_summarised", lambda said, uid: {
        "title": "t", "summary": "s", "points": [], "tasks": []})
    sid = _as(A, LS.open_session, "robot", "ar")
    _as(A, LS.append, sid, 0, ["كلام"])
    fresh = _as(A, LS.open_session, "robot", "ar")
    old = datetime.now(timezone.utc) - timedelta(minutes=LS.STALE_MIN + 1)
    brain_db[LS.COLLECTION].update_one({"_id": sid}, {"$set": {"updated_at": old}})
    assert LS.finish_stale(brain_db) == 1
    assert brain_db[LS.COLLECTION].find_one({"_id": sid})["status"] == LS.SAVED
    assert brain_db[LS.COLLECTION].find_one({"_id": fresh})["status"] == LS.OPEN


@pytest.mark.parametrize("reset", [False, True])
def test_account_deletion_and_reset_take_the_sessions(brain_db, reset):  # noqa: F811
    from app.features import account_delete
    _as(A, LS.open_session, "app", "ar")
    if reset:
        account_delete.wipe_account_data("userA")
    else:
        account_delete.delete_account("userA")
    assert brain_db[LS.COLLECTION].count_documents({"user_id": "userA"}) == 0
