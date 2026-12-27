"""Pages on the call: the five `board_*` tools in the call's declarations with both switches on,
the pages' rule in the call's per-session context only then, a page made, changed or put back at
once and said with undo offered (no question), the phone told so the app opens it after the call,
and on the robot a page's delete or step back waits for the owner's voice. In both languages."""
from __future__ import annotations

import pytest
from board_fixtures import FLAGS, load, set_up
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import boards
from app.brain import lang, voice
from app.brain.prompt_rules import BOARDS_RULE, TABLES_RULE
from app.features import push_tokens_store
from app.services import apns, schedule_sync
from app.utils.user_profiles import active_user_profile_context

BOARD_TOOLS = {"board_create", "board_list", "board_change", "board_restore", "board_delete"}
PIECES = [{"type": "table", "title": "الأصناف", "table": "المخزون", "columns": ["الكمية"]},
          {"type": "list", "title": "قرب يخلص", "tone": "warning", "table": "المخزون",
           "where": [{"field": "الكمية", "op": "lte", "than_field": "الحد الأدنى"}]}]


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    with active_user_profile_context(A):
        set_up(load("01_stock"))
    return brain_db


def _names(decls):
    return {d["name"] for d in decls}


def _call(name, language="ar", **args):
    with active_user_profile_context(A), lang.using(language):
        return voice.dispatch(name, args, "userA", turn=f"t-{name}")


def test_the_calls_declarations_carry_the_board_tools_only_with_both_switches(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    assert BOARD_TOOLS <= _names(voice.declarations(user_id="userA"))
    assert not BOARD_TOOLS & _names(voice.declarations(user_id="userC"))
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA"]}')
    assert not BOARD_TOOLS & _names(voice.declarations(user_id="userA"))
    monkeypatch.setenv("SANDY_FLAGS", '{"boards": ["userA"]}')
    assert not BOARD_TOOLS & _names(voice.declarations(user_id="userA"))


def test_the_calls_context_carries_the_pages_rule_only_with_the_switch(on, monkeypatch):
    from app.api.voice_ws.memory import session_context_for
    mine = session_context_for("userA", "التطبيق", "", history=[])
    assert BOARDS_RULE.strip() in mine and TABLES_RULE.strip() in mine
    assert BOARDS_RULE.strip() not in session_context_for("userC", "التطبيق", "", history=[])
    monkeypatch.setenv("SANDY_FLAGS", '{"tables": ["userA"]}')
    tables_only = session_context_for("userA", "التطبيق", "", history=[])
    assert BOARDS_RULE.strip() not in tables_only and TABLES_RULE.strip() in tables_only


@pytest.mark.parametrize("language, said", [("ar", "عملت صفحة «المخزون»"), ("en", "I made the «المخزون» page")])
def test_a_page_is_made_on_the_call_at_once_with_undo_offered(on, language, said):
    out = _call("board_create", language, title="المخزون", pieces=PIECES)
    assert out["ok"] and out["reply"].startswith(said)
    assert out["reply"].endswith(lang.PHRASES["undo_hint"][language])
    with active_user_profile_context(A):
        assert [b["title"] for b in boards.all_boards()] == ["المخزون"]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_change_a_step_back_and_a_delete_on_the_call_ask_nothing(on, language):
    _call("board_create", language, title="المخزون", pieces=PIECES)
    for name, args in (("board_change", {"board": "المخزون", "drop": ["p2"]}),
                       ("board_restore", {"board": "المخزون"}),
                       ("board_delete", {"board": "المخزون"})):
        out = _call(name, language, **args)
        assert out["ok"] and out["reply"].endswith(lang.PHRASES["undo_hint"][language]), name
    with active_user_profile_context(A):
        assert boards.all_boards() == []
    back = _call("board_restore", language, board="المخزون")
    assert back["ok"]
    with active_user_profile_context(A):
        assert [b["title"] for b in boards.all_boards()] == ["المخزون"]


def test_undo_on_the_call_takes_the_page_back(on):
    _call("board_create", title="المخزون", pieces=PIECES)
    with active_user_profile_context(A):
        undone = voice.dispatch("undo", {}, "userA", turn="t-undo")
        assert undone["ok"] and boards.all_boards() == []


def test_a_page_made_on_the_call_tells_the_phone(on, monkeypatch):
    sent = []
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [f"tok-{uid}"])
    monkeypatch.setattr(apns, "send_background", lambda token, data: sent.append((token, data)) or (True, "ok"))
    monkeypatch.setattr(schedule_sync, "DEBOUNCE_S", 0)
    monkeypatch.setattr(schedule_sync, "submit_later", lambda delay, fn, *a, **k: fn(*a))
    monkeypatch.setattr(schedule_sync, "_waiting", set())
    assert _call("board_create", title="المخزون", pieces=PIECES)["ok"]
    assert ("tok-userA", {"sync": "boards"}) in sent


def test_on_the_robot_a_pages_delete_and_step_back_wait_for_his_voice():
    from app.api.voice_ws.speaker import _is_sensitive_call
    assert _is_sensitive_call("board_delete") and _is_sensitive_call("board_restore")
    assert not any(_is_sensitive_call(n) for n in ("board_create", "board_list", "board_change"))
