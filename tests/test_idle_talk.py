"""Her moves go with what is said, in the chat and on the call (16 Dec 2026).

His words: «لما تحكي بالليل لما تقلي تصبح ع خير ليش ما تتثاوب؟ لما تحكي نكتة ... ليش ما تضحك؟ وهيك لكل
الحركات». The brain has `face_move`, called on its own as she talks: the move plays on his robot
with `talk`, so it shows over a call. He turns them off on their own, from the chat, the call and
the app (`talk`), like every other setting of hers.
"""
from __future__ import annotations

from brain_fakes import A, brain_db  # noqa: F401 (fixture)
from test_idle_api import _h, c  # noqa: F401 (fixture)
from test_idle_life import MINE, beat, beats, sent  # noqa: F401 (fixture)

from app.features import idle_life
from app.utils.user_profiles import active_user_profile_context


def call(name, **args):
    from app.brain import tools
    from app.brain.ctx import TurnCtx
    with active_user_profile_context(A):
        return tools.execute(name, args, TurnCtx(user_id="userA"))


def test_a_move_goes_with_what_is_said_and_says_nothing(sent, brain_db):  # noqa: F811
    beat(MINE, ("idle_life", "idle_scenes"))
    out = call("face_move", move="yawn")
    assert out["ok"] and out["move"] == "yawn" and out["reply"] == ""
    assert beats(sent)[-1] == {"move": "yawn", "line": "", "ms": idle_life.TALK_MS, "talk": True}


def test_good_night_cold_and_a_joke_are_moves_she_can_make():
    for move in ("yawn", "sleep", "giggle", "blanket", "shiver", "party", "welcome", "bounce"):
        assert move in idle_life.TALK_MOVES


def test_an_unknown_move_or_no_robot_is_refused_quietly(sent, brain_db):  # noqa: F811
    assert call("face_move", move="backflip")["ok"] is False
    brain_db["sandy_nodes"].delete_many({"user_id": "userA"})
    out = call("face_move", move="giggle")
    assert out["ok"] is False and out["reply"] == ""


def test_he_turns_them_off_and_on_from_the_chat_and_the_call(sent, brain_db):  # noqa: F811
    assert call("idle_moves", action="talk_off")["talk"] is False
    assert call("face_move", move="nod")["ok"] is False and beats(sent) == []
    assert call("idle_moves", action="status")["talk"] is False
    assert call("idle_moves", action="talk_on")["talk"] is True
    assert call("face_move", move="nod")["ok"]


def test_her_own_moves_off_still_leaves_moves_with_talk(sent, brain_db):  # noqa: F811
    call("idle_moves", action="off")
    assert call("face_move", move="giggle")["ok"]


def test_the_tool_is_in_the_chat_and_the_call_behind_the_switch(sent, brain_db, monkeypatch):  # noqa: F811
    from app.brain import tools, voice
    assert "face_move" in {t["function"]["name"] for t in tools.openai_tools("userA")}
    for end_call in (False, True):
        assert "face_move" in {d["name"] for d in voice.declarations(end_call, "userA")}
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": []}')   # on by default: off only when set
    assert "face_move" not in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert call("face_move", move="nod")["ok"] is False


def test_the_app_sets_them_too(c):  # noqa: F811
    assert c.get("/api/idle", headers=_h()).get_json()["talk"] is True
    assert c.patch("/api/idle", json={"talk": False}, headers=_h()).get_json()["talk"] is False
    with active_user_profile_context(A):
        assert idle_life.settings("userA")["talk"] is False
