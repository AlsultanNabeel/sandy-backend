"""His listening sessions read from the chat and the call (`listen_sessions`).

Until 20 Dec 2026 only the app's page listed his ended sessions and opened one; she could keep,
drop or add a session's tasks but not say which sessions there were or what one said: «شو
كانت آخر جلسة؟» got nothing. She reads the titles and the kept summary, never the words heard
(data, and long).
"""
from __future__ import annotations

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)
from test_listen_api import DIGEST, _session

from app.brain import tools, voice
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture()
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"listen": ["userA", "userB"]}')
    return brain_db


def run(user=A, **args):
    with active_user_profile_context(user):
        return tools.execute("listen_sessions", args, TurnCtx(user_id=user["chat_id"], message="x"))


def test_offered_with_listening_in_the_chat_and_on_the_call(on):
    assert "listen_sessions" in {s["function"]["name"] for s in tools.openai_tools("userA")}
    assert "listen_sessions" in {d["name"] for d in voice.declarations(True, "userA", True)}


def test_the_list_and_one_session_like_the_page(on):
    sid = _session()
    r = run()
    assert r["ok"] and [s["id"] for s in r["sessions"]] == [sid]
    assert r["sessions"][0]["title"] == DIGEST["title"]
    one = run(listen_id=sid)
    assert one["ok"] and one["session"]["summary"] == DIGEST["summary"]
    assert one["session"]["tasks"][0]["text"] == "سلّم المشروع"
    assert "lines" not in one["session"]


def test_an_open_or_unknown_or_anothers_session_is_not_read(on):
    open_one = _session(ended=False)
    theirs = _session(B)
    for sid in (open_one, theirs, "nope"):
        assert not run(listen_id=sid)["ok"]
