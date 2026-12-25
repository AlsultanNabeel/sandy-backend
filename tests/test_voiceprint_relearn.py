"""A voiceprint on record that can no longer be read (`SANDY_BIO_KEY` missing or changed since
it was made) is said, in the app and on the call, to need learning again.

Until 20 Dec 2026 such a print made every robot turn «a stranger» and the app still showed
«she knows your voice», so nothing said why she never knew him.
"""
from __future__ import annotations

from brain_fakes import brain_db  # noqa: F401 (fixture)

import app.features.speaker_id as sid


def test_an_unreadable_voiceprint_is_not_reported_to_the_app_as_known(monkeypatch, brain_db):  # noqa: F811
    """Before 20 Dec 2026 a voiceprint whose key had changed read as «she knows your voice» in
    the app while every check on the robot failed, and nothing said why. The app now hears that
    it needs learning again (and offers «علّميها صوتي»)."""
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app

    c = create_app(mongo_db=brain_db).test_client()
    h = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    for state, enrolled, relearn in (("unreadable", False, True), ("ok", True, False),
                                     ("none", False, False), ("error", True, False)):
        monkeypatch.setattr(sid, "profile_state", lambda _uid, s=state: s)
        got = c.get("/api/voice/enroll", headers=h).get_json()
        assert (got["enrolled"], got["needs_relearn"]) == (enrolled, relearn), state


def test_a_sensitive_call_with_an_unreadable_voiceprint_says_to_teach_it_again():
    """The call's gate answers «teach me your voice again», not «not ready, try shortly»: an
    unreadable print never comes back by itself."""
    import inspect
    from app.api.voice_ws import tool_rounds
    from app.brain import lang

    src = inspect.getsource(tool_rounds)
    assert '"voice_gate_relearn" if relearn else "voice_gate_not_ready"' in src
    assert "_print_unreadable, get_voice_identity()" in src
    for code in ("ar", "en"):
        with lang.using(code):
            assert lang.say("voice_gate_relearn")


def test_with_a_broken_key_she_neither_starts_learning_nor_asks_for_it(monkeypatch, brain_db):  # noqa: F811
    """25 Dec 2026: the server's key was not a valid one, so his sealed print did not read, she
    asked him to teach her again, took five clips and only then failed to keep them."""
    from cryptography.fernet import Fernet

    from app.api.voice_ws import speaker

    def key(value):
        monkeypatch.setenv("SANDY_BIO_KEY", value)
        monkeypatch.setattr(sid, "_fernet", None)
        monkeypatch.setattr(sid, "_fernet_init", False)
    brain_db[sid._COLLECTION].insert_one({"_id": "u1", "profile": "enc:sealed-by-another-key"})
    sid._prints.clear()

    key("not a key")
    assert sid.profile_state("u1") == "unreadable" and sid.has_profile("u1")   # the gate stays on
    assert not sid.start_enrollment("u1")
    assert brain_db[sid._ENROLL_COLL].count_documents({}) == 0
    assert not speaker._print_unreadable("u1")

    key(Fernet.generate_key().decode())   # a good one: teaching her again mends it
    assert speaker._print_unreadable("u1") and sid.start_enrollment("u1")
