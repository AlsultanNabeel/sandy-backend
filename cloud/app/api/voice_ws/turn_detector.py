"""His side of a call, device to Live: when he is really talking (`_voiced`, the room's own floor),
when his turn opens and closes, and when he talks over her. The app's call may leave the turns to
Gemini (`_device_to_live_auto`)."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any, Dict, List, Optional

from app.api.voice_ws import noise
from app.api.voice_ws._config import (
    _APP_BARGE_MS, _BACKLOG_FRAMES, _BARGE_MIN_MS, _CHUNK_BYTES, _CONTINUE_MIN_MS, _HELD_GAP_MS,
    _HELD_MS_MAX, _JUDGED_MAX_BYTES, _ONSET_VOICED_MS, _SILENCE_GAP_S, _VAD_FLOOR_FACTOR,
    _VAD_FLOOR_MIN_FRAMES, _VAD_FLOOR_MS, _VAD_MAX_UTTER_MS, _VAD_MIN_UTTER_MS, _VAD_RMS_FLOOR,
    _VAD_ROOM_MAX, _VAD_ROOM_MS, _VAD_SILENCE_MS, _VAD_STUCK_MS, _VOICED_MIN, logger,
)
from app.api.voice_ws.device_reader import _DeviceReader
from app.api.voice_ws.listen import _is_listening
from app.api.voice_ws.speaker import _RecentAudio, _learn_voice, _verify_and_inject
from app.features import robot_voice

# الردّ بيوصل قطع متلاحقة، فثانيتين بلا ولا قطعة معناها المولّد وقف.
_REPLY_STALE_S = 2.0
# How long a barge_in from the robot vouches for the speech that follows it.
_BARGE_TRUST_S = 3.0
# من سكوت المستخدم لأول صوت منها، بنعتبرها «عم ترد» حتى لو ما وصل بايت.
_REPLY_WARMUP_S = 8.0


def _she_has_not_spoken_yet(state: Dict[str, Any]) -> bool:
    """سكّرنا الدور، وهي لسا ما طلع منها ولا صوت."""
    closed = state.get("turn_closed_at")
    if closed is None:
        return False
    last_out = state.get("last_out_at")
    return last_out is None or float(last_out) < float(closed)


def _voiced(samples) -> bool:
    """A voice, not noise: the frame repeats itself at a speaking pitch (80–400 Hz).

    Engines, road and wind are broadband or far below that, so their energy alone
    can no longer interrupt a reply; a person talking to her still can.
    """
    import numpy as np

    x = samples.astype(np.float32)
    if x.size < 400:
        return False
    x -= x.mean()
    energy = float(np.dot(x, x))
    if energy <= 1e-3:
        return False
    ac = np.correlate(x, x, mode="full")[x.size - 1:]
    lo, hi = 16000 // 400, min(16000 // 80, x.size - 2)
    peak = lo + int(np.argmax(ac[lo:hi + 1]))
    # A real cycle peaks inside the range; a rumble too slow for a voice only slopes
    # down across it, so its highest point sits on the edge.
    if peak in (lo, hi) or ac[peak] < ac[peak - 1] or ac[peak] < ac[peak + 1]:
        return False
    return float(ac[peak]) / energy >= _VOICED_MIN


def _barge_bar_ms(state: Dict[str, Any]) -> float:
    """قدّيش لازم يحكي عشان نعتبرها مقاطعة.

    الحدّ بينزل (مش بينفتح) طالما ما طلع منها ولا صوت بعد إقفال الدور: وقفة التفكير
    بنصّ الجملة غالبًا أقصر من الحدّ الكامل، ومقاطعة ردّ ما بلّش أرخص. While a tool she
    called runs it is the full bar: opening his turn makes Gemini take the call back. On the
    app's call, once his level is known, a short word cuts her (`_APP_BARGE_MS`).
    """
    if state.get("tools_out"):
        return _BARGE_MIN_MS
    if _she_has_not_spoken_yet(state):
        return _CONTINUE_MIN_MS
    if state.get("app") and noise.near_level(state):
        return _APP_BARGE_MS
    return _BARGE_MIN_MS


def _she_is_really_answering(state: Dict[str, Any]) -> bool:
    """هل هي فعلًا بتردّ هلّق؟ (آخر قطعة صوت بعتناها، أو مهلة التحضير بعد إقفال الدور.)

    A tool round out is her answer on its way. Her audio from a reply before his turn closed
    is no answer to it: the warm-up counts from the close (10 Dec 2026: with her last reply's
    time still kept, any 200 ms after his request opened a turn, Gemini took back the tool it
    had called, and she said «أنا معاك وعم بسمعك» to the scrap)."""
    if state.get("tools_out"):
        return True
    now = time.monotonic()
    last_out = state.get("last_out_at")
    closed = state.get("turn_closed_at")
    if last_out is not None and (closed is None or float(last_out) >= float(closed)):
        if now - float(last_out) <= _REPLY_STALE_S:
            return True
    elif closed is not None and now - float(closed) <= _REPLY_WARMUP_S:
        return True
    state["replying"] = False          # ساكتة من زمان — الدور خلص عمليًا
    state.pop("last_out_at", None)
    state.pop("turn_closed_at", None)
    return False


def _without_her_echo(state: Dict[str, Any], chunk: bytes) -> bytes:
    """The app's microphone while she speaks from the robot (`robot_voice`): silence. The
    phone's echo cancelling knows nothing of that speaker, so what it hears then is her, and
    taken as his turn it would cut her off. He speaks once she is done."""
    robot = state.get("robot_node")
    if robot and robot_voice.speaking(robot):
        return bytes(len(chunk))
    return chunk


def _measured(state: Dict[str, Any], chunk: bytes) -> tuple:
    """A frame of his as it goes on (`_without_her_echo`): its bytes, its samples, its level and
    its length in ms."""
    import numpy as np

    chunk = _without_her_echo(state, chunk)
    samples = np.frombuffer(chunk, dtype="<i2")
    return (chunk, samples, float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))),
            samples.size / 16000 * 1000)


async def _device_to_live_auto(reader: "_DeviceReader", session,
                               recent: "_RecentAudio", *,
                               live_state: Optional[Dict[str, Any]] = None) -> None:
    """مكالمة التطبيق بكاشف جيميناي: كل الصوت إله وهو بيقرّر الدور والمقاطعة.

    الشدّة بتنقاس هون للقياس بس («أول صوت بعد ما سكت»).
    """
    from google.genai import types

    state: Dict[str, Any] = live_state if live_state is not None else {}
    frames = 0
    sent = 0
    heard_ms = 0.0
    loudest = 0.0
    window: "deque[tuple[float, float]]" = deque()
    window_ms = 0.0

    async for chunk in reader.frames():
        if not chunk:
            continue
        chunk, samples, rms, ms = _measured(state, chunk)
        heard_ms += ms
        loudest = max(loudest, rms)
        if frames == 0:
            logger.info("[voice_ws] first frame from the app: %d bytes, %.0fms, "
                        "rms %.0f — Gemini decides the turns", len(chunk), ms, rms)

        window.append((ms, rms))
        window_ms += ms
        while window_ms > _VAD_FLOOR_MS and len(window) > _VAD_FLOOR_MIN_FRAMES:
            window_ms -= window.popleft()[0]
        if len(window) >= _VAD_FLOOR_MIN_FRAMES:
            room = min(min(r for _, r in window), _VAD_ROOM_MAX)
            if rms >= max(room * _VAD_FLOOR_FACTOR, _VAD_RMS_FLOOR):
                state["turn_closed_at"] = time.monotonic()

        recent.add(chunk)
        for i in range(0, len(chunk), _CHUNK_BYTES):
            piece = chunk[i:i + _CHUNK_BYTES]
            if piece:
                await session.send_realtime_input(
                    audio=types.Blob(data=piece, mime_type="audio/pcm;rate=16000"))
        frames += 1
        sent += len(chunk)

    logger.info("[voice_ws] device→live done: %d frames, %d bytes, "
                "%.1fs audio, %d frames dropped (heard %.1fs, loudest %.0f) "
                "— turns by Gemini",
                frames, sent, sent / 2 / 16000, reader.dropped,
                heard_ms / 1000, loudest)


async def _device_to_live(reader: "_DeviceReader", session, recent: "_RecentAudio",
                          *, verify: bool = True,
                          live_state: Optional[Dict[str, Any]] = None) -> None:
    """Stream device PCM to Live with manual turn control (our own VAD).

    Before closing a turn we verify the speaker and inject their persona. A turn that opens in
    listening mode (`listen`) is never Live's: its audio is kept for the transcriber and its
    close hands the sentence to `Listening.utterance`, with nothing sent to Gemini.
    """
    from google.genai import types

    speaking = False
    silence_ms = 0.0
    utter_ms = 0.0

    frames = 0
    sent = 0
    heard_ms = 0.0
    # (مدة الإطار بالملي، شدّته): النافذة بالوقت، فاللوح والتطبيق بيغطّوا نفس المدة.
    window: "deque[tuple[float, float]]" = deque()
    window_ms = 0.0
    room: "deque[tuple[float, float]]" = deque()
    room_ms = 0.0
    threshold = float(_VAD_RMS_FLOOR)
    # قدّيش صار إلنا نسمع صوت وما فتحت البوابة ولا مرّة.
    quiet_ms = 0.0
    unstuck = False
    loudest = 0.0
    consumed = 0
    speech_ms = 0.0
    held: List[bytes] = []
    held_ms = 0.0
    # Of the held time, how much was a voice (pitched), not noise: only that interrupts her.
    held_voiced_ms = 0.0
    # The voiced frames' loudness, held and in the open turn: far or near (`noise`).
    held_levels: List[float] = []
    # Quiet since the last speech frame held (the app's call keeps a short gap, `_HELD_GAP_MS`).
    held_gap_ms = 0.0
    turn_levels: List[float] = []
    far_dropped = 0
    # The last barge_in from the robot already acted on.
    barge_taken = getattr(reader, "barged_at", None) or 0.0
    backlog = reader.pending()
    draining = backlog > _BACKLOG_FRAMES
    if draining:
        logger.info("[voice_ws] %d frames were buffered during setup — one turn, "
                    "not several", backlog)

    # The open turn is listening mode's (decided when it opened), and its audio so far.
    heard_only = False
    utter_pcm = bytearray()

    async def _send_audio(chunk: bytes) -> None:
        """Forward one device frame split to 20–40 ms chunks, so turns start and end earlier;
        a listening turn's frame is kept for the transcriber and never leaves."""
        nonlocal frames, sent
        if heard_only:
            utter_pcm.extend(chunk)
            frames += 1     # the gate opened (the room's floor reads it), but nothing is sent
            lis = state.get("listen")
            if lis is not None:
                lis.heard_at = time.monotonic()   # someone is talking: not quiet
            return
        for i in range(0, len(chunk), _CHUNK_BYTES):
            piece = chunk[i:i + _CHUNK_BYTES]
            if not piece:
                continue
            await session.send_realtime_input(
                audio=types.Blob(data=piece, mime_type="audio/pcm;rate=16000")
            )
        frames += 1
        sent += len(chunk)
        if frames == 1:
            logger.info("[voice_ws] first audio frame forwarded to Gemini "
                        "(%d bytes, split into %d)", len(chunk),
                        max(1, -(-len(chunk) // _CHUNK_BYTES)))

    state: Dict[str, Any] = live_state if live_state is not None else {}

    def _talks_over_her() -> None:
        cut = getattr(reader, "on_talk_over", None)
        if cut is not None:
            cut()

    async def _close_turn(reason: str) -> None:
        """End the user's turn and tell Gemini.

        While she is already answering, only a real interruption (long enough to be
        speech) closes it: every activity_end cancels the generation in progress.
        """
        nonlocal speaking, silence_ms, utter_ms, speech_ms, turn_levels, heard_only
        if heard_only:
            # Listening mode: the sentence is the transcriber's. No activity_end, no voice
            # learned or checked, and his level is not taught by other people's voices.
            lis = state.get("listen")
            if lis is not None and lis.listening:
                lis.utterance(bytes(utter_pcm), speech_ms, time.monotonic())
            recent.close(bytes(utter_pcm), silence_ms)
            utter_pcm.clear()
            heard_only = False
            turn_levels = []
            speaking = False
            silence_ms = utter_ms = speech_ms = 0.0
            return
        said = recent.close(recent.snapshot(), silence_ms)
        if utter_ms >= _VAD_MIN_UTTER_MS:
            # This turn's own audio (16 kHz, 16-bit = 32 bytes a millisecond).
            await _learn_voice(session, recent.snapshot()[-min(int(utter_ms * 32), _JUDGED_MAX_BYTES):])
        if verify and utter_ms >= _VAD_MIN_UTTER_MS:
            await _verify_and_inject(session, said)
        await session.send_realtime_input(activity_end=types.ActivityEnd())
        state["replying"] = True
        lis = state.get("listen")
        if lis is not None and lis.listening:
            # Opened before listening began (he spoke over her one word): her answer is not
            # played, so the transcriber gets it too, or «خلصت» said then was heard by no one.
            lis.utterance(recent.snapshot()[-int(utter_ms * 32):], speech_ms, time.monotonic())
        # Quiet or very short: her reply waits until its transcript is known (`noise`).
        turn_level = noise.level(turn_levels)
        state["turn_suspect"] = noise.suspect(state, turn_level, speech_ms)
        if not state["turn_suspect"]:
            noise.learn(state, turn_level)
        turn_levels = []
        # للقياس: من هون لأول صوت منها هو الانتظار اللي بيحسّه المستخدم.
        state["turn_closed_at"] = time.monotonic()
        logger.info("[voice_ws] turn closed after %.1fs of speech (%s)",
                    utter_ms / 1000, reason)
        speaking = False
        silence_ms = 0.0
        utter_ms = 0.0
        speech_ms = 0.0

    # Frames are pulled with a timeout, not iterated: the board stops sending when
    # the user stops, so a gap ends the turn. Never cancel the pull on timeout
    # (that would close the generator and end the call).
    stream = reader.frames().__aiter__()
    frame_task: Optional[asyncio.Task] = None
    # The pull task must never outlive this bridge, or an orphan eats frames
    # (or end-of-stream) from the next bridge after a reconnect.
    try:
        while True:
            if frame_task is None:
                frame_task = asyncio.ensure_future(stream.__anext__())
            finished_now, _ = await asyncio.wait({frame_task}, timeout=_SILENCE_GAP_S)
            if not finished_now:
                # A full gap with a turn open ends it, backlog or not.
                draining = False
                if speaking:
                    await _close_turn("device went quiet")
                continue
            frame_task = None
            try:
                chunk = finished_now.pop().result()
            except StopAsyncIteration:
                break

            consumed += 1
            if not chunk:
                continue
            chunk, samples, rms, ms = _measured(state, chunk)
            heard_ms += ms
            if consumed == 1:
                # مدة الإطار بتقول من وين إجا الصوت (لوح أو تطبيق).
                logger.info("[voice_ws] first frame from the device: "
                            "%d bytes, %.0fms, rms %.0f", len(chunk), ms, rms)

            # Speech = clearly above the room floor (with an absolute minimum). The
            # floor is the quietest moment in recent seconds, learned only while no
            # turn is open: the board now sends speech alone, so learning during
            # an utterance would raise the floor to the quietest word.
            if not speaking:
                window.append((ms, rms))
                window_ms += ms
                while window_ms > _VAD_FLOOR_MS and len(window) > _VAD_FLOOR_MIN_FRAMES:
                    window_ms -= window.popleft()[0]
                room.append((ms, rms))
                room_ms += ms
                while room_ms > _VAD_ROOM_MS and len(room) > _VAD_FLOOR_MIN_FRAMES:
                    room_ms -= room.popleft()[0]
                if len(window) >= _VAD_FLOOR_MIN_FRAMES:
                    quietest = min(r for _, r in window)
                    if not frames:
                        # ما فتحت البوابة ولا مرّة: الموجود ممكن يكون صوته هو.
                        quietest = min(quietest, _VAD_ROOM_MAX)
                    # شبكة الأمان: صوت متواصل بلا فتح بوابة معناها الأرضية هي الكلام نفسه.
                    if quiet_ms >= _VAD_STUCK_MS:
                        quietest = min(quietest, min(r for _, r in room))
                        if not unstuck:
                            unstuck = True
                            logger.info(
                                "[voice_ws] %.0fs of audio and the gate never "
                                "opened — refloored from %.0f to %.0f "
                                "(loudest frame %.0f)",
                                quiet_ms / 1000, threshold,
                                max(quietest * _VAD_FLOOR_FACTOR, _VAD_RMS_FLOOR),
                                loudest)
                    threshold = max(quietest * _VAD_FLOOR_FACTOR, _VAD_RMS_FLOOR)
            # Nothing is speech until the room is known (the board's preroll is the room).
            is_speech = (len(window) >= _VAD_FLOOR_MIN_FRAMES
                         and rms >= threshold)
            # The robot's {"type":"barge_in"} since the last frame: it heard him over her and
            # is sure, so his turn opens on this frame, with no bar of ours to clear first.
            barge_at = getattr(reader, "barged_at", None) or 0.0
            forced = not speaking and barge_at > barge_taken
            if forced:
                barge_taken = barge_at
                is_speech = True
            loudest = max(loudest, rms)
            # عدّ الصمت بس لحد أول فتح للبوابة.
            if is_speech or frames:
                quiet_ms = 0.0
            else:
                quiet_ms += ms

            if is_speech and not speaking:
                # Only a voice opens a turn: a door, the TV, a fan opened one before and
                # she answered the noise («sorry about that…») or cut her own reply. Frames
                # are held until enough of them are voiced; while she answers (activity_start
                # interrupts her) the bar is higher.
                # The robot's {"type":"barge_in"}: it is sure, so no bar of our own.
                barged = time.monotonic() - (getattr(reader, "barged_at", None) or -1e9) < _BARGE_TRUST_S
                answering = ((state.get("replying") or state.get("tools_out"))
                             and _she_is_really_answering(state) and not barged)
                held.append(chunk)
                held_ms += ms
                held_gap_ms = 0.0
                if _voiced(samples):
                    held_voiced_ms += ms
                    held_levels = (held_levels + [rms])[-64:]
                while held_ms > _HELD_MS_MAX and len(held) > 1:
                    # The dropped frame's time leaves with it.
                    held_ms -= len(held.pop(0)) / 2 / 16000 * 1000
                held_voiced_ms = min(held_voiced_ms, held_ms)
                if not forced and held_voiced_ms < (_barge_bar_ms(state) if answering
                                                    else _ONSET_VOICED_MS):
                    continue
                # The other side of his conversation may sit further away while she listens.
                listening = _is_listening(state)
                factor = noise.LISTEN_NEAR_FACTOR if listening else noise.NEAR_FACTOR
                if not barged and noise.far(state, noise.level(held_levels), factor):
                    # Far below his own level: distant talk or the TV. No turn, nothing to
                    # Gemini, and the call's quiet clock keeps running.
                    if far_dropped % 20 == 0:
                        logger.info("[voice_ws] voice at %.0f, under %.0f%% of his level "
                                    "%.0f — far away or the TV, not a turn",
                                    noise.level(held_levels) or 0, factor * 100,
                                    noise.near_level(state) or 0)
                    far_dropped += 1
                    held.clear()
                    held_ms = 0.0
                    held_voiced_ms = 0.0
                    held_levels = []
                    continue
                if answering and not listening:
                    logger.info("[voice_ws] %.1fs of speech while she answers — "
                                "taking it as an interruption", held_ms / 1000)
                    _talks_over_her()

                # Speech onset: open an activity.
                speaking = True
                heard_only = listening
                turn_levels = held_levels
                held_levels = []
                silence_ms = 0.0
                utter_ms = 0.0
                if not heard_only:
                    await session.send_realtime_input(activity_start=types.ActivityStart())
                    # فتح الدور بيلغي التوليد، فنزّل العلامة وإلا الإقفال الجاي بينبلع.
                    state["replying"] = False
                    # Whose voice it is is judged on this turn alone: the turn before it may
                    # have been another's.
                    recent.begin(held[:-1])
                for pending in held[:-1]:       # the last is this frame, sent below
                    await _send_audio(pending)
                held.clear()
                held_ms = 0.0
                held_voiced_ms = 0.0
            elif not speaking and held and state.get("app") and held_gap_ms + ms <= _HELD_GAP_MS:
                # A gap between his words: what was held waits for the rest of them.
                held.append(chunk)
                held_ms += ms
                held_gap_ms += ms
            elif not speaking and held:
                # The noise died before it became a sentence.
                held.clear()
                held_ms = 0.0
                held_voiced_ms = 0.0
                held_levels = []

            if speaking:
                if not heard_only:
                    recent.add(chunk)
                await _send_audio(chunk)
                utter_ms += ms
                # Loud is not talking: the TV or a fan kept a turn open nine seconds after
                # the question ended. Only a voice holds it; anything else counts as quiet.
                talking = is_speech and _voiced(samples)
                if talking:
                    speech_ms += ms
                    turn_levels.append(rms)
                    if not heard_only and speech_ms >= _barge_bar_ms(state):
                        _talks_over_her()       # the tail of a reply Gemini already finished
                silence_ms = 0.0 if talking else silence_ms + ms

                # A startup backlog is one question, not four: no turn closes until
                # the frames queued at call start are consumed (counted once, in
                # consumed frames, then lifted for good).
                if draining and consumed >= backlog:
                    draining = False
                    if backlog:
                        logger.info("[voice_ws] %d buffered frames are through — "
                                    "live now", backlog)
                if draining:
                    continue

                if utter_ms >= _VAD_MAX_UTTER_MS:
                    # ربع دقيقة والدور مفتوح: خلّي السؤال يوصل بدل ما يضلّ مفتوح.
                    await _close_turn("long enough to be a question")
                elif silence_ms >= _VAD_SILENCE_MS:
                    # Kept beside the gap test: old firmware streams the room with no gaps.
                    await _close_turn("quiet frames")
            # Idle silence before any speech: don't forward it, saves bandwidth.
    finally:
        lis = state.get("listen")
        if heard_only and utter_pcm and lis is not None and lis.listening:
            # The line went while someone was still talking: what was heard of it is kept.
            lis.utterance(bytes(utter_pcm), speech_ms, time.monotonic())
        if frame_task is not None:
            frame_task.cancel()

    # `consumed` و`heard_ms` بيفرّقوا «ما وصل صوت» عن «وصل وما عدّى البوابة».
    logger.info("[voice_ws] device→live done: %d frames, %d bytes, "
                "%.1fs audio, %d frames dropped "
                "(heard %d frames / %.1fs, loudest %.0f, threshold %.0f)",
                frames, sent, sent / 2 / 16000, reader.dropped,
                consumed, heard_ms / 1000, loudest, threshold)
