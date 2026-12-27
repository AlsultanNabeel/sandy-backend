"""The app's page for her moves between tasks (`api/idle_api.py`, 16 Dec 2026).

His rule is that every feature is his to control from every place. The page shows and sets what
the chat and the call reach through `idle_moves`, `birthday_set` and `coming_home`: on or off, how
often, quiet for a while, the moves with which are unlocked, a move now, his birthday, and that he
is on his way home. Behind the `idle_life` switch (404 without it, like no such route).
"""
from __future__ import annotations

import pytest
from brain_fakes import brain_db  # noqa: F401 (fixture)
from test_idle_life import beats, sent  # noqa: F401 (fixture)

from app.features import idle_life, idle_moves


@pytest.fixture()
def c(monkeypatch, brain_db, sent):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=brain_db).test_client()


def _h(uid="userA"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_off_is_no_such_page(c, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": []}')   # on by default: off only when set
    assert c.get("/api/idle", headers=_h()).status_code == 404
    assert c.post("/api/idle/play", json={}, headers=_h()).status_code == 404


def test_the_page_shows_where_her_moves_stand(c):
    got = c.get("/api/idle", headers=_h()).get_json()
    assert got["on"] is True and got["pace"] == "always" and got["paces"] == list(idle_life.PACES)
    assert got["robot"] is True and got["muted_until"] is None and got["birthday"] is None
    assert len(got["moves"]) == len(idle_moves.QUIRKS)
    assert got["moves"][0] == {"name": "look_around", "label": "تتطلّع حواليها", "day": 0, "unlocked": True}


def test_he_sets_on_pace_and_quiet_and_the_chat_sees_it(c):
    got = c.patch("/api/idle", json={"on": False, "pace": "lively", "mute_minutes": 30},
                  headers=_h()).get_json()
    assert got["on"] is False and got["pace"] == "lively" and got["muted_until"]
    from app.utils.user_profiles import active_user_profile_context
    from brain_fakes import A
    with active_user_profile_context(A):
        assert idle_life.settings("userA")["pace"] == "lively"
    got = c.patch("/api/idle", json={"on": True, "unmute": True}, headers=_h()).get_json()
    assert got["on"] is True and got["muted_until"] is None
    assert c.patch("/api/idle", json={"pace": "frantic"}, headers=_h()).status_code == 400


def test_a_move_now(c, sent):  # noqa: F811
    got = c.post("/api/idle/play", json={"move": "dance"}, headers=_h())
    assert got.status_code == 200 and got.get_json()["move"] == "dance"
    assert beats(sent)[-1]["move"] == "dance"
    assert c.post("/api/idle/play", json={}, headers=_h()).get_json()["ok"] is True
    bad = c.post("/api/idle/play", json={"move": "backflip"}, headers=_h())
    assert bad.status_code == 400 and bad.get_json()["error"] == "unknown"


def test_his_birthday_and_his_way_home_from_the_page(c):
    assert c.put("/api/idle/birthday", json={"month": 11, "day": 3}, headers=_h()).status_code == 200
    assert c.get("/api/idle", headers=_h()).get_json()["birthday"] == {"month": 11, "day": 3}
    assert c.put("/api/idle/birthday", json={"month": 2, "day": 31}, headers=_h()).status_code == 400
    assert c.delete("/api/idle/birthday", headers=_h()).status_code == 200
    assert c.get("/api/idle", headers=_h()).get_json()["birthday"] is None
    assert c.post("/api/idle/coming", json={"state": "on_way", "minutes": 20}, headers=_h()).status_code == 200
    assert c.get("/api/idle", headers=_h()).get_json()["coming"]["eta"]
    assert c.post("/api/idle/coming", json={"state": "cancel"}, headers=_h()).status_code == 200
    assert c.get("/api/idle", headers=_h()).get_json()["coming"] is None
    assert c.post("/api/idle/coming", json={"state": "fly"}, headers=_h()).status_code == 400


def test_never_another_account_s(c, sent):  # noqa: F811
    c.patch("/api/idle", json={"on": False}, headers=_h("userA"))
    assert c.get("/api/idle", headers=_h("userB")).status_code == 404   # no switch for him


def test_he_tries_a_moment_from_the_page(c, sent):  # noqa: F811
    got = c.post("/api/idle/try", json={"moment": "welcome"}, headers=_h())
    assert got.status_code == 200 and beats(sent)[-1]["move"] == "welcome"
    assert c.post("/api/idle/try", json={"moment": "nope"}, headers=_h()).status_code == 400
    assert c.get("/api/idle", headers=_h()).get_json()["moments"] == list(idle_life.MOMENTS)
