"""«She never speaks aloud on her own», held by code (phase nine, `ARCHITECTURE_MAP.md` §2.4e).

Every place in the server that can make her voice or a sound is named here, each with why it is
his: a turn put to the live model (`send_client_content`), a sound on the board (`buzzer`,
`speaker_test`), speech made from text. A new one fails this test until it is named, and named
only when it is something he asked for, on a call he opened, or a reminder he set.
"""
from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "cloud" / "app"

_SPEECH_CALLS = {"send_client_content", "synthesize_voice_with_gemini"}
_SOUNDS = {"buzzer", "speaker_test"}

# (file, function, what) → why it is his.
ALLOWED = {
    ("api/voice_ws/spoken_turn.py", "tell", "send_client_content"):
        "on his call, after her turn: the honesty correction (answered) and the language note "
        "(kept for her next turn, no reply of its own)",
    ("api/voice_ws/live_relay.py", "_inbox_loop", "send_client_content"):
        "background work he asked for, said on the call he still has open (spoken_by: job)",
    ("api/voice_ws/listen_mode.py", "finish_leaving", "send_client_content"):
        "listening mode he started ends, and she asks him about it on his call",
    ("api/voice_ws/speaker.py", "_learn_voice", "send_client_content"):
        "his voice being learned, on the call he opened for it",
    ("api/voice_ws/speaker.py", "_verify_and_inject", "send_client_content"):
        "who is speaking on his call, told to the live model",
    ("api/voice_api.py", "api_voice_tts", "synthesize_voice_with_gemini"):
        "the app asks to hear a reply it shows",
    ("features/robot_voice.py", "_speech", "synthesize_voice_with_gemini"):
        "her reply to his chat message, said on his robot because his switch asks for it",
    ("api/voice_ws/radio_relay.py", "_phrase", "synthesize_voice_with_gemini"):
        "a fixed line on his robot's radio when a station dies, said once and kept",
    ("services/schedule_runner.py", "_ring_robot", "buzzer"):
        "the tone of a reminder he set",
    ("features/focus_store.py", "show_on_robots", "buzzer"):
        "the tones of a focus session he started: its start, its breaks and rounds, its end",
    # Names of the board's outputs and what they are called, not a sound played.
    ("features/node_provision.py", "<module>", "buzzer"): "the buzzer output's description",
    ("features/node_provision.py", "<module>", "speaker_test"): "the speaker output's description",
    ("features/node_store.py", "<module>", "buzzer"): "a capability a board may report",
    ("features/scene_store.py", "<module>", "buzzer"): "the buzzer output's name in a scene",
}


def _found():
    out = set()
    for path in APP.rglob("*.py"):
        where = str(path.relative_to(APP))

        def visit(node, fn):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn = node.name
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                if name in _SPEECH_CALLS:
                    out.add((where, fn, name))
            if isinstance(node, ast.Constant) and node.value in _SOUNDS:
                out.add((where, fn, node.value))
            for child in ast.iter_child_nodes(node):
                visit(child, fn)
        visit(ast.parse(path.read_text(encoding="utf-8")), "<module>")
    return out


def test_every_voice_and_sound_is_named_and_his():
    found = _found()
    unnamed = sorted(found - set(ALLOWED))
    assert not unnamed, f"a new way for her to speak or sound, never named: {unnamed}"
    stale = sorted(set(ALLOWED) - found)
    assert not stale, f"named, but no longer there: {stale}"


def test_the_one_turn_the_server_begins_is_marked_as_the_jobs():
    source = (APP / "api/voice_ws/live_relay.py").read_text(encoding="utf-8")
    start = source.index("async def _inbox_loop")
    body = source[start:source.index("\n    async def ", start)]
    assert '"job"' in body and "spoken_by" in body and "job_id" in body
