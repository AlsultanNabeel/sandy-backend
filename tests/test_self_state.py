"""She knows herself from live state (`features/self_state`, the `self_state` tool): her parts are
what the robot declares and are judged by the faults it reports, her abilities are the tools his
account has, what she did is the trace, and what nobody can know is said so, never «works»."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)
from cryptography.fernet import Fernet
from pymongo.errors import PyMongoError

from app.brain import lang, tool_groups, tools, voice
from app.brain.ctx import TurnCtx
from app.features import allowance, connections_list, monitor, node_store, self_state as S, trace_store
from app.features.node_provision import PART_CATALOGUE
from app.utils import circuit_breaker, ltm_crypto
from app.utils.user_profiles import active_user_profile_context

OUTPUTS = [{"id": i, "kind": k} for i, k in (
    ("servo", "servo"), ("gesture", "servo"), ("led", "pwm"), ("mic_l", "audio"), ("mic_r", "audio"),
    ("mic_l_gain", "audio"), ("volume", "audio"), ("screen", "pwm"), ("mood", "pwm"), ("ir", "ir"))]


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(ltm_crypto, "_fernet", Fernet(Fernet.generate_key()))
    monkeypatch.setattr(ltm_crypto, "_init_attempted", True)
    monkeypatch.setattr(monitor, "_in_row", {})


def robot(db, user="userA", node="8421", seen_ago=0, outputs=None, **telemetry):
    db["sandy_nodes"].insert_one({
        "node_id": node, "user_id": user, "online": True, "firmware_version": "0.13.25",
        "last_seen": datetime.now(timezone.utc) - timedelta(seconds=seen_ago),
        "capabilities": ["servo", "radio"], "outputs": OUTPUTS if outputs is None else outputs,
        "telemetry": {"faults": {}, "volume": 70, **telemetry}})


def ask(about="overview", who=A, source="chat"):
    with active_user_profile_context(who):
        return tools.execute("self_state", {"about": about}, TurnCtx(user_id=who["chat_id"], source=source))


def states(result):
    return {p["part"]: p["state"] for p in result["parts"]}


def did(name, result, who="userA", ago=0, source="chat"):
    trace = trace_store.Trace(who, source)
    trace.at -= timedelta(minutes=ago)
    trace.add_tool(name, {}, result)
    trace.finish()


def test_a_part_works_only_when_the_robot_can_say_so(brain_db):  # noqa: F811
    robot(brain_db, faults={"neck": "neck_off"}, mic_r_muted=True)
    r = ask("parts")
    assert states(r) == {"servo": "fault", "led": "unchecked", "mic_l": "ok", "mic_r": "switched_off",
                         "volume": "ok", "screen": "ok", "ir": "unchecked"}
    assert next(p for p in r["parts"] if p["part"] == "servo")["why"] == "neck_off"
    assert next(p for p in r["parts"] if p["part"] == "volume")["level"] == "70"
    assert r["robot"]["faults"] == {"neck": "neck_off"} and r["robot"]["can"] == ["radio"]


@pytest.mark.parametrize("how, state", [({"seen_ago": 600}, "offline"), ({"safe": True}, "safe_mode")])
def test_no_part_of_a_robot_that_is_not_there_works(brain_db, how, state):  # noqa: F811
    robot(brain_db, **how)
    r = ask()
    assert r["robot"]["state"] == r["channels"]["robot"] == state
    assert set(states(r).values()) == {"unreachable"}


def test_a_firmware_that_reports_no_faults_is_not_called_fine(brain_db):  # noqa: F811
    robot(brain_db)
    brain_db["sandy_nodes"].update_one({}, {"$unset": {"telemetry.faults": ""}})
    r = ask("parts")
    assert states(r)["servo"] == "unknown" and r["robot"]["faults"] == "unknown"


def test_a_new_part_appears_by_itself_with_its_own_fault(brain_db):  # noqa: F811
    new = [{"id": "nose", "kind": "pwm"}]
    robot(brain_db, outputs=new)
    assert states(ask("parts")) == {"nose": "unchecked"}
    brain_db["sandy_nodes"].update_one({}, {"$set": {"telemetry.faults": {"nose": "nose_off"}}})
    assert states(ask("parts")) == {"nose": "fault"}


def test_the_faults_the_parts_watch_are_the_ones_the_robot_names():
    import pathlib
    import re
    table = pathlib.Path("firmware/brain-core/main/sandy_status.c").read_text(encoding="utf-8")
    names = set(re.findall(r'\[SANDY_PART_\w+\]\s*=\s*"(\w+)"', table))
    assert {s["watch"] for s in PART_CATALOGUE.values() if "watch" in s} <= names
    assert {s["part_of"] for s in PART_CATALOGUE.values() if "part_of" in s} <= set(PART_CATALOGUE)


def test_no_robot_and_a_robot_not_read_are_told_apart(brain_db, monkeypatch):  # noqa: F811
    assert ask()["robot"] == {"state": "not_paired"}

    def down():
        raise PyMongoError("down")
    monkeypatch.setattr(node_store, "list_nodes", down)
    r = ask()
    assert r["ok"] and r["robot"] == {"state": "unknown"} and r["channels"]["robot"] == "unknown"


def test_another_accounts_robot_and_doings_are_never_hers_to_tell(brain_db):  # noqa: F811
    robot(brain_db)
    did("list_add", {"ok": True, "reply": "ضفت حليب"})
    r = ask(who=B)
    assert r["robot"] == {"state": "not_paired"} and r["last_actions"] == []


def test_a_channel_nobody_tried_is_unknown_and_a_failing_one_is_said(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S.config, "GEMINI_API_KEY", "k")
    assert ask()["channels"]["voice_call"] == "unknown"
    monitor.note("voice", False)
    assert ask()["channels"]["voice_call"] == "failing"
    monitor.note("voice", True)
    assert ask()["channels"]["voice_call"] == "ok"
    monkeypatch.setattr(S.config, "GEMINI_API_KEY", "")
    assert ask()["channels"]["voice_call"] == "not_set_up"


def test_a_service_nobody_called_is_unknown_and_one_that_refuses_is_said(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(circuit_breaker, "_ALL", {})
    monkeypatch.setattr(S.config, "EXA_API_KEY", "k")
    chat = circuit_breaker.CircuitBreaker(monitor.MODEL_BREAKER, failure_threshold=1)
    exa = circuit_breaker.CircuitBreaker("exa", failure_threshold=1)
    r = ask()
    assert (r["channels"]["chat"], r["services"]["web_search"]) == ("unknown", "unknown")
    chat.call(lambda: 1)
    did("web_search", {"ok": False, "reply": "رصيد خدمة البحث خلص."}, ago=2)
    r = ask()
    assert (r["channels"]["chat"], r["services"]["web_search"]) == ("ok", "last_try_failed")
    did("web_search", {"ok": True, "reply": "…"}, ago=1)
    assert ask()["services"]["web_search"] == "ok"
    for cb in (chat, exa):
        with pytest.raises(OSError):
            cb.call(lambda: (_ for _ in ()).throw(OSError()))
    r = ask()
    assert (r["channels"]["chat"], r["services"]["web_search"]) == ("failing", "failing")


def test_what_she_did_says_whether_it_happened_and_why_not(brain_db):  # noqa: F811
    did("list_add", {"ok": True, "reply": "ضفت حليب"}, ago=5)
    did("web_search", {"ok": False, "reply": "رصيد خدمة البحث خلص."}, ago=4)
    did("list_delete", {"ok": False, "needs_confirmation": True, "summary": "x"}, ago=3)
    did("weather", {"ok": False, "broke": True, "error": "tool failed: KeyError"}, ago=2, source="voice")
    did("self_state", {"ok": True}, ago=1)
    rows = ask("actions")["actions"]
    assert [r["outcome"] for r in rows] == ["broke", "waiting_for_him", "not_done", "done"]
    assert rows[0]["why"] == "tool failed: KeyError" and rows[0]["where"] == "voice"
    assert rows[2]["why"] == "رصيد خدمة البحث خلص." and rows[3]["said"] == "ضفت حليب"
    # A search that answers and refuses trips no breaker: its last try is what tells.
    failed = ask("abilities")["last_try_failed"]
    assert [f["what"] for f in failed] == [rows[0]["what"], rows[2]["what"]]
    did("web_search", {"ok": True, "reply": "…"})
    assert [f["what"] for f in ask("abilities")["last_try_failed"]] == [rows[0]["what"]]


def test_a_why_that_cannot_be_opened_is_unknown(brain_db, monkeypatch):  # noqa: F811
    did("weather", {"ok": False, "error": "x"})
    monkeypatch.setattr(ltm_crypto, "_fernet", Fernet(Fernet.generate_key()))
    assert ask("actions")["actions"][0]["why"] == "unknown"


def test_what_she_did_not_read_is_unknown_not_nothing(brain_db, monkeypatch):  # noqa: F811
    def down(*_a, **_k):
        raise PyMongoError("down")
    monkeypatch.setattr(trace_store, "recent_tools", down)
    r = ask()
    assert r["ok"] and r["last_actions"] == r["last_try_failed"] == "unknown"


def test_an_ability_switched_off_for_him_is_off_and_one_turned_on_moves(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    radio = lang.PHRASES["tool_said_radio_play"]["ar"]
    with lang.using("ar"):
        r = ask("abilities")
        assert radio in r["off"] and "radio" not in r["on"]
        monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA"]}')
        r = ask("abilities")
        assert radio not in r["off"] and radio in r["on"]["radio"]
        assert radio in ask("abilities", who=B)["off"]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_parts_and_abilities_are_named_in_his_language(brain_db, language):  # noqa: F811
    robot(brain_db)
    with lang.using(language):
        neck = next(p for p in ask("parts")["parts"] if p["part"] == "servo")["name"]
        assert neck == PART_CATALOGUE["servo"]["label" if language == "ar" else "label_en"]
        assert lang.PHRASES["tool_said_list_add"][language] in ask("abilities")["on"]["everyday"]


def test_every_channel_has_it_and_each_says_where_she_is(brain_db):  # noqa: F811
    for robot_call in (True, False):
        assert "self_state" in [d["name"] for d in voice.declarations(robot=robot_call, user_id="userA")]
    assert ask()["talking_on"] == "chat"
    from app.blocks import events
    for source, where in (("voice", "app_call"), ("robot", "robot_call")):
        with events.using_source(source):
            assert ask(source="voice")["talking_on"] == where


@pytest.mark.parametrize("message", [
    "شو قطعك؟", "مايكك شغال؟", "شو بتقدري تعملي؟", "زبط اللي طلبته منك؟", "ليش ما زبط؟", "في إشي خربان عندك؟",
    "what can you do?", "is your mic working?", "did it work?", "why did it fail"])
def test_a_question_about_her_sends_the_tool(message):
    turn = tool_groups.Turn(tools.openai_tools("userA"), message)
    assert "self_state" in [s["function"]["name"] for s in turn.specs]


def test_plain_requests_do_not_carry_it():
    for message in ("ضيفي حليب", "شو الطقس بكرا؟", "صباح الخير", "كيف حالك؟", "add milk"):
        assert "self" not in tool_groups.pointed_at(message), message


def test_every_answer_reaches_the_call_whole(brain_db):  # noqa: F811
    """The live model is handed at most `BRIEF_MAX` characters of a result."""
    import json
    robot(brain_db)
    for i in range(20):
        did("web_search", {"ok": False, "reply": "س" * 400}, ago=i)
    for about in ("overview", "parts", "abilities", "actions"):
        size = len(json.dumps(ask(about), ensure_ascii=False))
        assert size < voice.BRIEF_MAX, (about, size)


def test_her_abilities_are_the_live_tool_list_not_one_written_by_hand(brain_db, monkeypatch):  # noqa: F811
    """A tool added to the brain is among them, on or off for him, with no change here."""
    monkeypatch.setitem(tools.HANDLERS, "brand_new", lambda args, ctx: {"ok": True})
    monkeypatch.setitem(lang.PHRASES, "tool_said_brand_new", {"ar": "إشي جديد", "en": "something new"})
    with lang.using("ar"):
        assert "إشي جديد" in ask("abilities")["off"]
        core = tools._offered_core
        spec = {"name": "brand_new", "description": "", "parameters": {"type": "object", "properties": {}}}
        monkeypatch.setattr(tools, "_offered_core", lambda user_id: [*core(user_id), spec])
        r = ask("abilities")
    assert "إشي جديد" in r["on"]["everyday"] and "إشي جديد" not in r["off"]


def test_what_waits_for_the_new_month_is_not_called_on(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(allowance, "over", lambda user_id: user_id == "userA")
    image, listed = lang.PHRASES["tool_said_image"]["ar"], lang.PHRASES["tool_said_list_add"]["ar"]
    r = ask("abilities")
    assert image in r["wait_for_new_month"] and image not in r["off"] + sum(r["on"].values(), [])
    assert listed in r["on"]["everyday"] and image in ask()["wait_for_new_month"]
    assert "wait_for_new_month" not in ask("abilities", who=B)
    # Asking about her is itself one of the few that stay.
    assert "self_state" in allowance.ESSENTIAL


def test_the_services_he_connected_are_hers_to_name(brain_db):  # noqa: F811
    for who, key, status in (("userA", "github", "on"), ("userA", "google_calendar", "expired"),
                             ("userB", "notes.example.com", "on")):
        brain_db["sandy_connections"].insert_one({"user_id": who, "key": key, "name": key, "status": status})
    github, calendar = (connections_list.name(k) for k in ("github", "google_calendar"))
    assert ask("abilities")["connected"] == [{"name": github, "state": "ok"},
                                             {"name": calendar, "state": "sign_in_ended"}]


def test_the_new_parts_and_abilities_are_known_to_her(brain_db):  # noqa: F811
    robot(brain_db, outputs=[*OUTPUTS, {"id": "near", "kind": "relay"}], near_on=False)
    assert states(ask("parts"))["near"] == "switched_off"
    known = ask("abilities")
    said = sum(known["on"].values(), []) + known["off"]
    assert {lang.PHRASES[f"tool_said_{n}"]["ar"] for n in ("services", "service_read", "service_act")} <= set(said)
