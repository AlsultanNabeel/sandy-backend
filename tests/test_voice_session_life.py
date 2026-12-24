"""Why a long call stops on its own, and what the vendors actually do.

Three numbers from Google's own Live API documentation, none of which this code
had ever heard of:

* a Live **connection** lasts about ten minutes;
* an audio-only **session** dies at fifteen minutes without context compression;
* and the server sends `GoAway` shortly before it closes a connection, with the
  time remaining.

So a conversation that ran long simply ended — mid sentence, with a log that
looked like a clean exit — and from the room that is indistinguishable from her
deciding to ignore him. Which is exactly the complaint.

The fix is the one the documentation prescribes: keep the resumption handle the
server hands back, listen for `GoAway`, reconnect to the *same* session, and
turn on the sliding window so the session never hits the wall in the first
place. Reconnecting without a handle is a stranger asking who you are.

The audio chunk size is from the same page: **twenty to forty milliseconds**.
The board sends a hundred and twenty-eight at a time, and a coarse frame is a
late frame — the earliest anything can notice speech starting or stopping is the
boundary of whichever frame it is inside.
"""
from __future__ import annotations


def test_the_session_is_told_to_compress_instead_of_dying():
    """Without this an audio session is over at fifteen minutes, full stop."""
    import pathlib

    import app.api.voice_ws.session as session_mod

    src = pathlib.Path(session_mod.__file__).read_text(encoding="utf-8")
    assert "context_window_compression=_compression(" in src
    assert "session_resumption" in src


def test_the_window_keeps_the_talk_whatever_the_instruction_size():
    """24 Dec 2026: every turn of a real call reported the same context, about 25,600
    tokens, and she asked again what he had just answered. The instruction and the tools
    alone were over the fixed trigger (25,000) and the window (8,000); the sliding window
    never drops them (Google: system instructions «always stay at the beginning»), so each
    cut threw away every turn before. Both numbers now start from the call's own fixed part."""
    from google.genai import types

    from app.api.voice_ws._config import _TALK_KEPT_TOKENS, _TALK_MAX_TOKENS
    from app.api.voice_ws.session import _compression

    tool = types.Tool(function_declarations=[types.FunctionDeclaration(
        name="recall", description="ابحثي بذاكرته " * 2000)])
    for chars in (2_000, 60_000, 200_000):
        instruction = "ساندي " * (chars // 6)
        bare = _compression(types, instruction, [])
        fixed = len(instruction) / 3.2       # fewer tokens than this many characters
        kept = bare.sliding_window.target_tokens
        assert kept >= fixed + _TALK_KEPT_TOKENS, (chars, kept)
        assert bare.trigger_tokens >= fixed + _TALK_MAX_TOKENS
        assert bare.trigger_tokens > kept
        with_tools = _compression(types, instruction, [tool])
        assert with_tools.sliding_window.target_tokens >= kept + 24_000 / 3.2, \
            "the tools' declarations are part of what is never dropped"
    # Five minutes of both voices at Google's twenty-five tokens a second.
    assert _TALK_KEPT_TOKENS >= 5 * 60 * 25
    assert _TALK_MAX_TOKENS > _TALK_KEPT_TOKENS


def test_the_probe_dials_with_the_calls_own_window():
    import pathlib

    probe = (pathlib.Path(__file__).resolve().parent.parent / "scripts" / "voice_probe.py")
    assert "_compression(types, instruction, live_tools" in probe.read_text(encoding="utf-8")


def test_the_chunk_sent_to_gemini_is_the_size_google_asks_for():
    """Twenty to forty milliseconds. The board's frame is a hundred and
    twenty-eight, and the split costs nothing — the same bytes, more messages."""
    from app.api.voice_ws._config import _CHUNK_BYTES

    ms = _CHUNK_BYTES / 2 / 16000 * 1000
    assert 20 <= ms <= 40, f"{ms:.0f}ms per chunk is outside the documented range"


def test_a_goaway_is_heard_and_the_handle_is_kept():
    """The two together are the whole reconnect. Either alone is useless: a
    handle nobody uses, or a reconnect that has forgotten the conversation."""
    import pathlib

    import app.api.voice_ws.session as session_mod

    src = pathlib.Path(session_mod.__file__).read_text(encoding="utf-8")
    assert 'live_state["goaway"] = True' in src, "the warning is still ignored"
    assert 'live_state["resume"] = handle' in src, "the handle is thrown away"
    assert "reconnecting to the same session" in src


def test_the_reconnect_needs_all_three_conditions():
    """Reconnect when Gemini asked, the robot is still there, and we hold a
    handle. Missing any one of those turns a finished call into a loop."""
    import inspect

    import app.api.voice_ws.session as session_mod

    src = inspect.getsource(session_mod._live_session)
    assert 'live_state.get("goaway")' in src
    assert "resume_handle" in src
    assert "reader.finished" in src, \
        "a robot that hung up would be reconnected to forever"


def test_the_reader_reports_when_the_robot_is_gone():
    """`finished` separates "Gemini hung up" from "the robot did". Without it a
    robot that walked away would be reconnected to forever, and a robot that is
    still waiting would be abandoned."""
    import asyncio

    import app.api.voice_ws.session as session_mod

    class _ClosedSocket:
        def receive(self, timeout=None):
            raise ConnectionError("the robot is gone")

    async def _run() -> None:
        reader = session_mod._DeviceReader(_ClosedSocket())
        assert reader.finished is False, "a fresh reader claims the device left"
        reader.start()
        # The bridge ends when `frames()` returns; that is the same moment.
        async for _ in reader.frames():
            pass
        assert reader.finished is True, \
            "the device went away and nothing recorded it"
        reader.stop()

    asyncio.run(_run())


def test_a_finished_turn_reports_audio_and_not_only_characters():
    """`replied=0 chars` was read for days as "she said nothing".

    It does not mean that. The reply *is* audio; the text beside it is a
    transcript that frequently has not arrived by the time the turn completes.
    So a turn that produced a second of speech and no transcript logged
    identically to one that produced silence — two entirely different faults
    wearing the same line, and a week spent chasing the wrong one.
    """
    import pathlib

    import app.api.voice_ws.session as session_mod

    src = pathlib.Path(session_mod.__file__).read_text(encoding="utf-8")
    assert "bytes of audio" in src, "the one line that matters still counts text"
    assert '_turn_audio["n"] = 0' in src, \
        "the counter is never reset, so every turn reports the whole call"


def test_the_voice_path_does_not_think_before_it_speaks():
    """**Six and a half seconds of thinking, and a board that waits eight.**

    Measured locally with `scripts/voice_probe.py` against the real API: the
    first audio arrived 6.4s after the question ended, and the model's own
    reasoning was leaking into the transcript (`**Analyzing the Inquiry**`).
    The firmware closes an idle session eight seconds after the last word, so
    the answer was arriving at a socket that had closed, or barely beating it.

    With thinking off, the same question came back in 3.7s. Nobody in a
    conversation waits three extra seconds for a slightly better sentence —
    thinking belongs to the chat path, not to speech.
    """
    import pathlib

    import app.api.voice_ws.session as session_mod

    src = pathlib.Path(session_mod.__file__).read_text(encoding="utf-8")
    assert "thinking_budget=0" in src, "the voice path is thinking again"
    assert "include_thoughts=False" in src, \
        "the model's reasoning would be read aloud as if it were the answer"


def test_the_probe_exists_and_needs_no_deploy():
    """The loop this replaces: deploy, call the robot, read a log, one
    hypothesis per round trip, with the owner as the transport."""
    import pathlib

    probe = (pathlib.Path(__file__).resolve().parent.parent
             / "scripts" / "voice_probe.py")
    assert probe.exists()
    src = probe.read_text(encoding="utf-8")
    # It must use the real instruction builder — that is the part most likely
    # to be the thing telling her to stay quiet.
    assert "_build_system_instruction" in src
    assert "VERDICT" in src
