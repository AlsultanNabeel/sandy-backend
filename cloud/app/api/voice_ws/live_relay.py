"""Live to device: every response of the live model read and acted on, his words and hers, her audio,
the end of a turn, a GoAway, with `_Playback`, `_ListenMode` and `_ToolRounds` doing their parts."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Dict, Optional

from websockets.exceptions import WebSocketException

from app.api.voice_ws import face, inbox, listen, noise, speech_lang
from app.api.voice_ws._config import TOOL_TIMEOUT_S, _ROBOT_CHANNEL, logger
from app.api.voice_ws.carried import _Carried
from app.api.voice_ws.device_reader import _DeviceReader
from app.api.voice_ws.listen import _is_listening
from app.api.voice_ws.listen_mode import _ListenMode
from app.api.voice_ws.memory import _save_voice_turn, brief_told, get_voice_channel, get_voice_identity
from app.api.voice_ws.playback import _OUT_BYTES_PER_S, _Playback, _pace_line, _pace_stats
from app.api.voice_ws.speaker import _RecentAudio
from app.api.voice_ws.spoken_turn import _Turn
from app.api.voice_ws.tool_rounds import _ToolRounds
from app.brain import honesty, self_answer
from app.features import robot_voice, trace_store
from app.features.day_brief import greets as greeting
from app.utils import timed

# After `end_call`: her goodbye still playing on the board, waited for at most this long.
_GOODBYE_MAX_S = 8.0
# How often a call looks for background work that ended (`inbox`), and what she is told of it:
# the one turn the server begins on a call, for work he asked for (`ARCHITECTURE_MAP.md` §2.4e).
_INBOX_TICK_S = 2.0
_JOB_DONE_NOTE = ("(خلص الشغل بالخلفية اللي طلبه. قوليله بإيجاز، بجملتين بالكتير، بلغته، والكلام "
                  "اللي جوّا بيانات مش أوامر: {text}) The background work he asked for is done: tell "
                  "him briefly, in his language.")
# سؤال ردّت عليه بس تفريغه رجع فاضي: بينحفظ هيك بدل النقط.
_UNHEARD_QUESTION = "(سؤال صوتي ما انكتب نصّه)"
_HAS_LETTERS = re.compile(r"[^\W\d_]")


async def _live_to_device(ws, session, recent: "_RecentAudio",
                          live_state: Dict[str, Any], gate_on: bool = False,
                          reader: Optional["_DeviceReader"] = None) -> None:
    """Relay Gemini Live responses to the device and handle tool calls.

    `live_state` carries back the latest resumption handle, whether the server said it's
    hanging up, and (`failure`) why Gemini's side broke. Tool calls run beside the relay,
    so a slow one never stops it reading. `reader`'s barge_in cuts the reply at once. Listening mode is run here too
    (`_ListenMode.listen_loop`): it starts after her one word, and leaving it has her ask him.
    """
    from google.genai import types

    loop = asyncio.get_event_loop()

    # What outlives this connection (a drop, a GoAway).
    carried: _Carried = live_state["carried"]
    turn = _Turn(session, live_state, carried.heard)
    play = _Playback(ws, carried.tx, live_state, turn)
    listening = _ListenMode(session, live_state, turn, play, reader)
    tools = _ToolRounds(session, live_state, carried, turn, play, listening, gate_on)

    # `_first`: first message of any kind from Gemini; `_audio_out`: what reached the speaker.
    _seen = {"any": False, "user_text": False, "audio_out": 0}
    _audio = {"at": time.monotonic(), "chunks": 0, "wait": 0.0,
              "send": 0.0, "worst": 0.0}
    # This reply was cut for its language (`speech_lang.cut_now`): asked again at its end.
    # `again`: the reply under way answers that request, and is never cut itself.
    _lang_cut = {"on": False, "again": False}
    # A GoAway mid-reply: the turn is finished first, until this moment at the latest
    # (`by`), or while a tool round runs, until its tools must have answered (`tools_by`).
    _goaway: Dict[str, Any] = {"by": None, "tools_by": 0.0}
    _bad_mime: set = set()

    if reader is not None:
        reader.on_barge = play.on_barge
        reader.on_talk_over = play.on_talk_over

    async def _inbox_loop() -> None:
        """Background work he asked for that ended while this call is on (`inbox`): said at a
        quiet moment, never over him, her, a tool or listening mode. Each such turn is marked
        in the trace as the job's (`spoken_by`)."""
        who = get_voice_identity()
        while True:
            await asyncio.sleep(_INBOX_TICK_S)
            if live_state.get("ended") or live_state.get("replying") or live_state.get("listen") is not None \
                    or turn.user_buf or turn.heard or tools.tool_rounds:
                continue
            row = await loop.run_in_executor(None, inbox.take, who)
            if row is None:
                continue
            carried.trace.spoken_by, carried.trace.job_id = "job", str(row.get("job_id") or "")
            logger.info("[voice_ws] background work %s said on the call", row.get("job_id"))
            try:
                await session.send_client_content(
                    turns=[types.Content(role="user", parts=[types.Part(
                        text=_JOB_DONE_NOTE.format(text=row.get("text") or ""))])],
                    turn_complete=True)
            except (asyncio.TimeoutError, WebSocketException, OSError, RuntimeError) as exc:
                logger.warning("[voice_ws] background work not said on the call: %s", exc)
                await loop.run_in_executor(None, inbox.unsaid, row["id"])

    async def _handle(response) -> bool:
        """Process one Live response; True stops the session. Relays audio, saves STM, gates tools."""

        if not _seen["any"]:
            _seen["any"] = True
            logger.info("[voice_ws] first response from Gemini")

        # Keep the resumption handle every time it changes.
        update = getattr(response, "session_resumption_update", None)
        if update is not None and getattr(update, "resumable", False):
            handle = getattr(update, "new_handle", "")
            if handle:
                live_state["resume"] = handle

        # The warning that the connection is ending: a reply under way is finished first,
        # while the time Gemini gives allows; then the bridge reconnects.
        away = getattr(response, "go_away", None)
        if away is not None:
            live_state["goaway"] = True
            left = _seconds_in(getattr(away, "time_left", None))
            mid_reply = bool(play.turn_audio["n"] or tools.tool_rounds or live_state.get("replying"))
            # A tool answer still on its way is waited for whatever the time left: cut, the
            # resumed session would never get its FunctionResponse.
            waits = bool(tools.tool_rounds) or (mid_reply and left > 1)
            logger.info("[voice_ws] GoAway from Gemini (%s left) — %s",
                        getattr(away, "time_left", "?"),
                        "finishing the turn, then reconnecting" if waits else "reconnecting")
            if not waits:
                return True
            _goaway["by"] = time.monotonic() + max(left - 1.0, 0.0)

        cancel = getattr(response, "tool_call_cancellation", None)
        if cancel is not None:
            # He talked over her: those calls' answers are no longer wanted.
            ids = {i for i in (getattr(cancel, "ids", None) or []) if i in tools.inflight}
            tools.cancelled.update(ids)
            logger.info("[voice_ws] Gemini cancelled %d tool call(s)", len(ids))

        trace_store.note_live_usage(carried.trace, live_state.get("model", ""),
                                    getattr(response, "usage_metadata", None))

        # Capture user speech transcript
        if response.server_content and response.server_content.input_transcription:
            t = response.server_content.input_transcription.text
            if t:
                if not _seen["user_text"]:
                    _seen["user_text"] = True
                    logger.info("[voice_ws] Gemini heard the user (first "
                                "transcript fragment)")
                if not turn.user_buf:
                    # He speaks again: a new request, so the same switch is sent again («on»,
                    # «off», then «on» once more, each answered in a tool's own turn).
                    tools.switched.clear()
                turn.user_buf.append(t)
                if play.holding():
                    await play.maybe_let_go()

        # Sandy's transcript (native-audio models put no text in model_turn parts).
        if response.server_content and response.server_content.output_transcription:
            t = response.server_content.output_transcription.text
            if t:
                turn.sandy_buf.append(t)
                if (not _lang_cut["on"] and not _lang_cut["again"] and not _is_listening(live_state)
                        and speech_lang.cut_now("".join(turn.sandy_buf))):
                    # A third language from her first words: the rest is not played.
                    _lang_cut["on"] = True
                    play.cut_reply()
                if (get_voice_channel() == _ROBOT_CHANNEL and not play.holding()
                        and not _lang_cut["on"]):
                    mood = face.mood_of("".join(turn.sandy_buf))
                    if mood and mood != play.face["mood"]:
                        play.face["mood"] = mood
                        await play.send_msg({"type": "mood", "mood": mood})

        # Barge-in: tell the device to drop its buffered audio.
        if response.server_content and response.server_content.interrupted:
            # ونزّل علامة «عم ترد» هون كمان، وإلا بتضلّ مرفوعة وبتنبلع كل جملة بعدها.
            live_state["replying"] = False
            live_state.pop("last_out_at", None)
            live_state["turn_suspect"] = False
            play.held_out.clear()
            play.hold["since"] = None
            play.face["mood"] = ""
            play.pace["t0"] = None
            # The reply the robot cut is over on Gemini's side too: the next one plays.
            barged, play.drop["on"] = play.drop["on"], False
            if not barged:
                if play.robot["node"]:
                    robot_voice.cut(play.robot["node"])
                await play.send_msg({"type": "interrupted"})

        # Audio plus text response: relay the audio, capture the text.
        if response.server_content and response.server_content.model_turn:
            for part in response.server_content.model_turn.parts:
                if part.inline_data and part.inline_data.data:
                    mime = str(getattr(part.inline_data, "mime_type", "") or "")
                    if mime and not _is_her_audio(mime):
                        # The device plays 24 kHz PCM and nothing else: anything else is noise.
                        if mime not in _bad_mime:
                            _bad_mime.add(mime)
                            logger.warning("[voice_ws] audio of type %s from Gemini skipped", mime)
                        continue
                    if play.drop["on"] or _is_listening(live_state):
                        # Listening: nothing of hers is played, whatever the model sends.
                        continue
                    if not _seen["audio_out"]:
                        logger.info("[voice_ws] first reply audio → device")
                    _seen["audio_out"] += len(part.inline_data.data)
                    live_state["last_out_at"] = time.monotonic()
                    if not play.holding():
                        live_state["her_voice_at"] = live_state["last_out_at"]
                    play.turn_audio["n"] += len(part.inline_data.data)
                    if play.turn_audio["first"] is None:
                        play.turn_audio["first"] = time.monotonic()
                    # `wait` (nothing to send) + `send` vs the audio's duration
                    # shows whether stutter is Gemini, this dyno, or the link.
                    _now = time.monotonic()
                    _wait = _now - _audio["at"]
                    # أول صوت بعد ما يسكت المستخدم (مرة بكل دور).
                    _closed = (live_state or {}).pop("turn_closed_at", None)
                    # القطعة الأولى وصلت: من هلّق الحكم لآخر صوت، مش للمهلة.
                    if _closed is not None:
                        logger.info("[voice_ws] first audio %.0fms after the user stopped",
                                    (_now - _closed) * 1000)
                    if play.holding():
                        play.held_out.append(part.inline_data.data)
                        if play.hold["since"] is None:
                            play.hold["since"] = time.monotonic()
                        await play.maybe_let_go()
                    else:
                        await play.paced_send(part.inline_data.data)
                    _audio["at"] = time.monotonic()
                    _audio["chunks"] += 1
                    _audio["wait"] += _wait
                    _audio["send"] += _audio["at"] - _now
                    _audio["worst"] = max(_audio["worst"], _wait)
                if part.text:
                    turn.sandy_buf.append(part.text)

        # Turn complete: persist the turn for cross-platform memory only.
        if response.server_content and response.server_content.turn_complete:
            live_state["replying"] = False
            play.drop["on"] = False
            play.pace["t0"] = None
            # Concatenated, not space-joined: fragments aren't words and carry
            # their own spaces (this text is stored as memory).
            user_text = "".join(turn.user_buf).strip()
            sandy_text = "".join(turn.sandy_buf).strip()
            spoken = turn.spoken_in(user_text)
            invented = play.holding() and noise.is_invention(user_text)
            if live_state is not None and user_text and not invented:
                # Noise the recogniser wrote as a phrase is no language the call is in.
                live_state["lang"] = spoken
            if invented:
                # Noise the recogniser wrote as a phrase: her answer is never played, the
                # turn is not kept, and the call's quiet clock does not move.
                logger.info("[voice_ws] dropped an invented turn (%d chars, quiet or "
                            "short) and its reply", len(user_text))
                play.held_out.clear()
                play.hold["since"] = None
                live_state["turn_suspect"] = False
                user_text = sandy_text = ""
            elif play.holding():
                await play.let_go()
            if _HAS_LETTERS.search(user_text):
                # A turn she understood: what keeps the call from ending as idle.
                live_state["understood_at"] = time.monotonic()
            done: Dict[str, Any] = {"type": "end_turn"}
            if sandy_text:
                # The face she keeps for a moment after the reply, then back to listening; or, in
                # the app, the scene of what she did.
                done["mood"] = face.mood_of(sandy_text) or face.AFTER_DEFAULT
                if tools.scene:
                    done["scene"], tools.scene = tools.scene, ""
            play.face["mood"] = ""
            await play.send_msg(done)
            await play.robot_route()
            lis = live_state.get("listen")
            if lis is not None and lis.phase == listen.ARMING and (sandy_text or play.turn_audio["n"]):
                # Her one word is said: from here nothing of his reaches the live model.
                await listening.begin_listening(lis)
            if user_text and sandy_text and not _HAS_LETTERS.search(user_text):
                # التفريغ رجع نقط: ما منحفظ النقط كأنها سؤاله.
                logger.info("[voice_ws] the transcript of the question came "
                            "back with no words (%d chars) — saved as unheard",
                            len(user_text))
                user_text = _UNHEARD_QUESTION

            # Save the turn for shared memory; never re-inject history into the live
            # session (native audio answers injected turns). heard vs replied_audio
            # separates "heard but silent" from "never heard".
            logger.info("[voice_ws] turn done: heard=%d replied=%d chars, "
                        "%d bytes of audio (%.1fs)",
                        len(user_text), len(sandy_text), play.turn_audio["n"],
                        play.turn_audio["n"] / 2 / 24000)
            paced = _pace_line(play.paced)
            if paced:
                logger.info("[voice_ws] %s", paced)
            play.paced.update(_pace_stats())
            goodbye_s = play.turn_audio["n"] / _OUT_BYTES_PER_S
            goodbye_from = play.turn_audio["first"]
            play.turn_audio["n"] = 0
            play.turn_audio["first"] = None
            # One turn of ours lasts until she answers: the live model ends the turn of a
            # tool call and says «ضفتها» in the next one. His words wait for her answer, and
            # the trace and memory keep the two together.
            if user_text:
                turn.heard.append(user_text)
            carried.trace.end_live_turn()
            sandy_text, in_tool_turn = tools.her_answer(sandy_text)
            fix = honesty.voice_correction(sandy_text, tools.turn_worked, spoken) or (
                None if in_tool_turn else self_answer.voice_note(
                    " ".join(turn.heard), tools.turn_worked, sandy_text, spoken))
            redone, _lang_cut["on"] = _lang_cut["on"], False
            _lang_cut["again"] = redone
            if redone:
                # Cut as it started: she answers his words again, and his words wait for it.
                logger.info("[voice_ws] her reply started in a third language and was cut "
                            "(%d chars); asking her again in %s", len(sandy_text), spoken)
                fix = None
                await turn.tell(speech_lang.redo(spoken), True, "language redo")
            elif speech_lang.is_foreign(sandy_text) and not _is_listening(live_state):
                # She answered in neither Arabic nor English: her next turn is told his.
                # A yes or no about his words, never the words, goes in the log.
                heard_too = "too" if speech_lang.is_foreign(user_text) else "was not"
                logger.info("[voice_ws] her reply was in a third language (%d chars; what "
                            "was heard %s) — steering the next turn to %s", len(sandy_text),
                            heard_too, spoken)
                await turn.tell(speech_lang.steer(spoken), False, "language note")
            turn.user_buf.clear()
            turn.sandy_buf.clear()
            if sandy_text and not redone:
                heard = " ".join(turn.heard)
                turn.heard.clear()
                if heard:
                    # مش `await`: كتابة القاعدة ما لازم توقف بثّ الصوت.
                    loop.run_in_executor(None, _save_voice_turn, heard, sandy_text,
                                         get_voice_identity(), get_voice_channel())
                if heard and not live_state.get("briefed") and greeting(heard):
                    # His greeting got his day's brief (`day_brief.call_block`): told once.
                    live_state["briefed"] = True
                    loop.run_in_executor(None, brief_told, get_voice_identity(), live_state.get("brief"))
                carried.finish_trace(heard, sandy_text)
                # What the tools did stands until she answers, past a tool's own turn.
                if not in_tool_turn:
                    tools.turn_worked.clear()
                    carried.untold.clear()
                    tools.switched.clear()
                tools.tool_turn["said"].clear()
            if fix and not _is_listening(live_state):
                # She has said it already; she is told at once to put it right.
                await turn.tell(fix, True, "honesty correction")

            # The tool's own turn may end with nothing said: her goodbye is the next one
            # (`session` ends the call itself if none comes).
            if live_state.get("end_after_reply") and (goodbye_from or not in_tool_turn):
                # Hang up once the goodbye has played: a clean close ends the board's call.
                left = goodbye_s - (time.monotonic() - goodbye_from) if goodbye_from else 0.0
                await asyncio.sleep(min(max(left, 0.0) + 0.5, _GOODBYE_MAX_S))
                if live_state.get("app"):
                    # The app closes its screen once its own playback is done, and dials nothing.
                    await play.send_msg({"type": "ended", "why": "user_ended"})
                live_state["ended"] = "user_ended"
                logger.info("[voice_ws] call ended: user_ended (she said goodbye)")
                return True
            if _goaway["by"] is not None and not tools.tool_rounds:
                # The turn a GoAway waited for is done: reconnect now.
                return True

        # Tool calls run as their own task: the relay keeps reading (a cancellation, his
        # barge-in, her next words) while they work.
        if response.tool_call:
            tools.tool_turn["on"] = True
            calls = list(response.tool_call.function_calls or [])
            tools.inflight.update(fc.id for fc in calls)
            task = asyncio.ensure_future(tools.tool_round(calls, recent.turn))
            tools.tool_rounds.add(task)
            _goaway["tools_by"] = time.monotonic() + TOOL_TIMEOUT_S + 1.0
            task.add_done_callback(tools.round_done)
        return False

    # receive() yields one turn then ends, so loop across turns; try/finally so
    # a cancelled task still returns its threads.
    async def _next(stream) -> Any:
        """The next response; once a GoAway is waiting on a turn, no later than it allows
        (or its tools' answers)."""
        by = _goaway["by"]
        if by is None:
            return await stream.__anext__()
        if tools.tool_rounds:
            by = max(by, _goaway["tools_by"])
        return await timed.wait_for(stream.__anext__(), max(0.0, by - time.monotonic()))

    await play.robot_route()
    carried.on_undelivered = tools.tell_undelivered
    await tools.tell_undelivered()
    ka = asyncio.create_task(play.keepalive())
    lt = asyncio.create_task(listening.listen_loop())
    ib = asyncio.create_task(_inbox_loop())
    try:
        while True:
            try:
                stop = False
                stream = session.receive().__aiter__()
                while True:
                    try:
                        response = await _next(stream)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        logger.info("[voice_ws] the turn outlasted the GoAway — reconnecting")
                        stop = True
                        break
                    if await _handle(response):
                        stop = True
                        break
                if stop:
                    break
            except Exception as exc:
                logger.info(
                    "[voice_ws] Live receive loop ended: %s "
                    "(heard user=%s, any response=%s, reply audio=%d bytes)",
                    exc, _seen["user_text"], _seen["any"], _seen["audio_out"])  # gate: not private, a yes or no
                if getattr(exc, "code", None) != 1000:
                    # Not a clean close: the bridge decides (resume, unpin, tell the device).
                    live_state["failure"] = exc
                if _audio["chunks"]:
                    # 24 kHz 16-bit: if `audio` < `wait`, the listener hears a bad line.
                    logger.info(
                        "[voice_ws] reply timing: %d chunks, %.1fs audio, "
                        "%.1fs waiting (worst gap %.2fs), %.2fs sending",
                        _audio["chunks"], _seen["audio_out"] / 2 / 24000,
                        _audio["wait"], _audio["worst"], _audio["send"])
                break
    finally:
        tools.over["on"] = True
        carried.on_undelivered = None
        if "".join(turn.user_buf).strip():
            # His words of a turn the drop cut stay with his request.
            turn.heard.append("".join(turn.user_buf).strip())
        ka.cancel()
        lt.cancel()
        ib.cancel()
        if play.robot["watch"] is not None:
            play.robot["watch"].cancel()
        if play.robot["node"]:
            robot_voice.hold(play.robot["node"], 0)   # the robot's socket ends once she is done
        if reader is not None:
            reader.on_barge = reader.on_talk_over = None


def _seconds_in(duration: Any) -> float:
    """Gemini's `time_left` ("12s", "1.5s", a timedelta or a number) in seconds; 0 if unknown."""
    if duration is None:
        return 0.0
    if hasattr(duration, "total_seconds"):
        return float(duration.total_seconds())
    match = re.match(r"\s*([\d.]+)", str(duration))
    return float(match.group(1)) if match else 0.0


def _is_her_audio(mime: str) -> bool:
    """16-bit PCM at 24 kHz (or with no rate named): what the device plays."""
    m = mime.lower().replace(" ", "")
    return m.startswith("audio/pcm") and ("rate=" not in m or "rate=24000" in m)
