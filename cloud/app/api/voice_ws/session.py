"""voice_ws session."""
from __future__ import annotations
import asyncio
import json
import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional

from app.api.metering import voice_seconds_left
from app.api.voice_ws import calls, listen, resume, speech_lang
from app.api.voice_ws._config import (
    _APP_CHANNEL, _APP_PREFIX_MS, _APP_SILENCE_MS, _APP_TURNS_BY_GEMINI, _CALL_IDLE_S, _CALL_MAX_S,
    _ROBOT_CHANNEL, forget_live_model, logger, remember_live_model,
)
from app.api.voice_ws.carried import _Carried
from app.api.voice_ws.device_reader import _DeviceReader, _send_json
from app.api.voice_ws.handshake import _authenticate, _caps_var, _client_addr, _device_var, _mode_var
from app.api.voice_ws.listen import _is_listening
from app.api.voice_ws.live_dial import (
    _REFUSAL_FRAME, _BoundedSession, _compression, _live_client, _live_refusal, _open_live_session,
)
from app.api.voice_ws.live_relay import _GOODBYE_MAX_S, _live_to_device
from app.api.voice_ws.memory import (
    _stm_chat_id, get_voice_channel, get_voice_identity, load_recent_turns, resolve_speaker_label,
    session_context_for, set_voice_speaker_label,
)
from app.api.voice_ws.speaker import _RecentAudio, speaker_gate
from app.api.voice_ws.tool_rounds import _keep_saying_working
from app.api.voice_ws.tools import _build_cached_instruction, _build_live_tools, with_recent_turns
from app.api.voice_ws.turn_detector import _device_to_live, _device_to_live_auto
from app.brain import lang
from app.features import monitor
from app.features.usage_store import add_listen_seconds, add_voice_seconds
from app.utils.stopping import STOPPING


# Gemini dropping a resumable call: resumed this many times, waiting 0.5, 1, 2 s.
_RESUME_RETRIES = 3
_RESUME_BACKOFF_S = 0.5
# A resume refused because the device's old call still holds the session («already connected»):
# dialled again every second for this long, while the old call sees it was replaced and ends.
_TAKEOVER_S = 8.0
_TAKEOVER_EVERY_S = 1.0
_ALREADY_RE = re.compile(r"already connected", re.IGNORECASE)
# A resume its own model refused for the handle (a policy or argument close, or words about the
# session or its handle), not the account's quota or key: a fresh session instead.
_HANDLE_RE = re.compile(r"\b100[78]\b|handle|session", re.IGNORECASE)
# Reading or keeping a dropped call's handle (`resume`) may take at most this long.
_RESUME_STORE_S = 2.0
# A reconnect to Gemini in a quiet moment shorter than this is not shown on the device.
_QUIET_REDIAL_S = 2.0

# The largest message a caller may send: a board's frame is 4 KB, a hello far less.
_WS_MAX_MESSAGE_BYTES = 64 * 1024

# Enough for a generous enrolment (16 kHz · 16-bit · mono = 32 KB/s → ~2 min).
_ENROLL_MAX_BYTES = 4 * 1024 * 1024
# It holds a call's place, so it ends after this long whatever comes, and an account has one.
_ENROLL_MAX_S = 300.0
_enrolling: set = set()
_enrolling_lock = threading.Lock()

# A socket is asked for a sign of life this often, and closed when the last ask was not answered:
# a phone or a robot that fell off the network without a word gives its place back.
_PING_S = 25


def register_voice_ws(app) -> None:
    """Attach the /voice WebSocket route to an existing Flask app."""
    try:
        from flask_sock import Sock
    except ImportError:
        logger.warning("[voice_ws] flask-sock not installed — /voice disabled")
        return

    # A message bigger than this closes the socket (1009) before it is read into memory.
    options = dict(app.config.get("SOCK_SERVER_OPTIONS") or {})
    options.setdefault("max_message_size", _WS_MAX_MESSAGE_BYTES)
    options.setdefault("ping_interval", _PING_S)
    app.config["SOCK_SERVER_OPTIONS"] = options
    sock = Sock(app)
    sock.route("/voice")(_voice_stream)
    sock.route("/voice/enroll")(_voice_enroll)


# A robot nobody paired talks with no account's memory, on the key every robot has: one call of
# them at a time, whoever they are, so his own calls keep their places.
_unpaired_call = threading.BoundedSemaphore(1)


def _voice_stream(ws) -> None:
    remote = _client_addr(ws)
    logger.info("[voice_ws] device connected from %s", remote)
    try:
        if _authenticate(ws, remote):
            if _mode_var.get() == "radio":
                # A robot's radio socket: its own slots, no Gemini, no call (phase six).
                from app.api.voice_ws import radio_relay
                radio_relay.serve(ws, remote, get_voice_identity(), _device_var.get())
            elif get_voice_identity():
                _in_a_slot(ws, remote, lambda: asyncio.run(_live_session(ws, remote)))
            elif _unpaired_call.acquire(blocking=False):
                try:
                    _in_a_slot(ws, remote, lambda: asyncio.run(_live_session(ws, remote)))
                finally:
                    _unpaired_call.release()
            else:
                _send_json(ws, {"type": "error", "msg": "server_busy"})
    except Exception as exc:
        logger.warning("[voice_ws] session error (%s): %s", remote, exc)
    finally:
        logger.info("[voice_ws] device disconnected from %s", remote)


def _in_a_slot(ws, remote: str, work) -> None:
    """Run `work` in one of this worker's call slots, taken only after the handshake (a
    socket still saying hello holds none), or refuse `server_busy` when all are taken."""
    if not calls.slots.acquire(blocking=False):
        # Every call this worker may hold is taken: the thread goes back at once.
        logger.warning("[voice_ws] %s refused: this worker is at its call limit", remote)
        _send_json(ws, {"type": "error", "msg": "server_busy"})
        return
    try:
        work()
    finally:
        calls.slots.release()


def _voice_enroll(ws) -> None:
    """تسجيل بصمة المالك من نفس مايك الاختبار (يحلّ اختلاف القناة عن تيليجرام)."""
    remote = _client_addr(ws)
    logger.info("[voice_ws] enroll connected from %s", remote)
    try:
        if _authenticate(ws, remote):
            who = _stm_chat_id()
            with _enrolling_lock:
                first = who not in _enrolling
                _enrolling.add(who)
            if not first:
                _send_json(ws, {"type": "error", "msg": "server_busy"})
                return
            try:
                _in_a_slot(ws, remote, lambda: _enroll_session(ws, remote))
            finally:
                with _enrolling_lock:
                    _enrolling.discard(who)
    except Exception as exc:
        logger.warning("[voice_ws] enroll error (%s): %s", remote, exc)
    finally:
        logger.info("[voice_ws] enroll disconnected from %s", remote)


def _enroll_session(ws, remote: str) -> None:
    """يجمع مقاطع PCM من العميل ويبني بصمة المالك.

    البروتوكول (بعد المصافحة):
      • frames ثنائية = PCM 16-bit/16kHz mono (المقطع الحالي).
      • {"type":"utterance_end"} = أنهِ المقطع الحالي وضِفه للقائمة.
      • {"type":"enroll_done"}   = ابنِ البصمة واحفظها وأرسل النتيجة.
      • {"type":"enroll_cancel"} = ألغِ بدون حفظ.
    """
    from app.features import speaker_id

    chat_id = _stm_chat_id()
    if not chat_id:
        _send_json(ws, {"type": "error", "msg": "no_owner"})
        return

    samples: List[bytes] = []
    # Its own messages in the owner's language: no request sets one here.
    language = lang.for_user(chat_id)
    cur = bytearray()
    total = 0
    ends = time.monotonic() + _ENROLL_MAX_S
    while (left := ends - time.monotonic()) > 0:
        try:
            frame = ws.receive(timeout=min(120, left))
        except Exception:
            break
        if frame is None:
            break
        if isinstance(frame, (bytes, bytearray)):
            # Bounded, or a client that kept streaming held a thread and grew this forever.
            total += len(frame)
            if total > _ENROLL_MAX_BYTES:
                _send_json(ws, {"type": "enroll_result", "ok": False, "msg": "too_long"})
                return
            cur.extend(frame)
            continue
        try:
            msg = json.loads(frame)
        except Exception:  # noqa: BLE001
            continue
        kind = msg.get("type")
        if kind == "utterance_end":
            if cur:
                samples.append(bytes(cur))
                cur = bytearray()
            _send_json(ws, {"type": "enrolled", "n": len(samples)})
        elif kind == "enroll_cancel":
            with lang.using(language):
                _send_json(ws, {"type": "enroll_result", "ok": False,
                                "msg": lang.say("enroll_cancelled")})
            return
        elif kind == "enroll_done":
            if cur:  # آخر مقطع بدون utterance_end صريح
                samples.append(bytes(cur))
                cur = bytearray()
            with lang.using(language):
                ok, n, text = speaker_id.enroll_speaker(chat_id, samples)
            logger.info("[voice_ws] enroll result ok=%s n=%d (%s)", ok, n, remote)
            _send_json(ws, {"type": "enroll_result", "ok": ok, "n": n, "msg": text})
            return


async def _kept_handle(fn, *args: Any) -> Any:
    """`resume.take` / `resume.keep` off the call's loop, bounded by `_RESUME_STORE_S`: a slow
    database costs the call its resume, never its start or its end."""
    try:
        return await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(None, fn, *args),
                                      _RESUME_STORE_S)
    except asyncio.TimeoutError:
        logger.warning("[voice_ws] the kept session handle took over %.0f s — going on without it",
                       _RESUME_STORE_S)
        return None


async def _while_away(ws, state: Dict[str, Any]) -> None:
    """The device is told while Gemini is dialled again, until cancelled: her cut reply is
    stopped, and she is «working». A quiet reconnect of under `_QUIET_REDIAL_S` says nothing."""
    loop, tx = asyncio.get_running_loop(), state["carried"].tx

    async def send(frame: Dict[str, Any]) -> None:
        await loop.run_in_executor(tx, _send_json, ws, frame)
    answering = bool(state.get("replying"))
    if answering and state.get("last_out_at"):
        await send({"type": "interrupted"})
    state["replying"] = state["turn_suspect"] = False
    state.pop("last_out_at", None)
    state.pop("turn_closed_at", None)
    if not answering:
        await asyncio.sleep(_QUIET_REDIAL_S)
    if _is_listening(state) or state.get("tools_out"):
        return                       # her silence is right, or the tool's own frames say it
    state["said_working"] = True
    await send({"type": "working"})
    await _keep_saying_working(send)


async def _live_session(ws, remote: str) -> None:
    """Open a Gemini Live speech-to-speech session and bridge it to the device WS."""
    try:
        from google.genai import types
    except ImportError:
        logger.error("[voice_ws] google-genai not installed")
        _send_json(ws, {"type": "error", "msg": "server_error"})
        return

    from app.config import GEMINI_API_KEY, GEMINI_TTS_VOICE

    # Checked before the reader starts.
    if not GEMINI_API_KEY:
        logger.error("[voice_ws] GEMINI_API_KEY not set")
        _send_json(ws, {"type": "error", "msg": "server_error"})
        return

    # A board nobody paired has no account: no paid call, and the board says so itself.
    if not get_voice_identity():
        logger.info("[voice_ws] no call for a board nobody paired (remote=%s)", remote)
        _send_json(ws, {"type": "error", "msg": "not_paired"})
        return

    # One call per account at a time (`calls`): the same device replaces its old call,
    # another device of the account waits for this one to end.
    _account, _device = get_voice_identity(), _device_var.get() or "app"
    _loop = asyncio.get_running_loop()
    _token = await _loop.run_in_executor(None, calls.claim, _account, _device)
    if _token is None:
        logger.info("[voice_ws] %s refused: the account is already in a call (remote=%s)",
                    _device, remote)
        _send_json(ws, {"type": "error", "msg": "call_busy"})
        return

    # Start listening BEFORE the slow setup (see _DeviceReader). Everything below
    # is inside one try/finally so the reader's thread is never leaked; bound to
    # None first and constructed inside the try.
    reader: Optional["_DeviceReader"] = None
    _held = ""
    # The call's own state, shared by both bridges and kept across GoAway reconnects.
    live_state: Dict[str, Any] = {"resume": None, "goaway": False, "carried": _Carried()}
    # Where the session's handle is kept for this device (`resume`).
    call_device = _device_var.get() or get_voice_channel()
    lease = asyncio.create_task(
        _keep_call_claim(_account, _token, _device, live_state, call_device))
    away: Optional["asyncio.Task"] = None
    try:
        reader = _DeviceReader(ws).start()

        # الهوية بتتمرّر كوسيط: متغيّر السياق ما بيعبر لخيط المجمّع.
        _who = get_voice_identity()
        _channel = get_voice_channel()
        # The app's call: a short word cuts her, and a gap between words keeps what was held.
        live_state["app"] = _channel == _APP_CHANNEL
        # التسخين بيستنّى لآخر المكالمة (شوف `prompt_prewarm.hold`).
        from app.utils import prompt_prewarm
        prompt_prewarm.hold(_who)
        _held = _who
        if _channel == _ROBOT_CHANNEL:
            # He is talking to her at home: her face welcomes him if she was waiting for him.
            from app.features import idle_life
            from app.utils.thread_pool import submit_background
            submit_background(idle_life.heard_on_robot, _who, _label="idle_welcome")
        # الاسم والتعليمات وآخر المحادثات بيتقرّوا بالتوازي بالمجمّع (قراءات حاجبة)،
        # والاسم بينحطّ بسياق الحلقة قبل أول جملة.
        _t_seed = time.monotonic()
        # The speaker gate too: a voiceprint lookup, read once here and handed down,
        # never again on the loop that relays audio.
        _label, _base, _recent, gate_on, _left, live_state["lang"] = await asyncio.gather(
            _loop.run_in_executor(None, resolve_speaker_label, _who),
            _loop.run_in_executor(None, _build_cached_instruction, _who, _channel),
            _loop.run_in_executor(None, load_recent_turns, _who),
            _loop.run_in_executor(None, speaker_gate, _who, _channel),
            _loop.run_in_executor(None, voice_seconds_left, _who),
            # The language a turn with nothing heard yet is answered in, till one is heard.
            _loop.run_in_executor(None, lang.for_user, _who),
        )
        if _left <= 0:
            # The day's minutes are spent (a robot's are its owner's).
            _send_json(ws, {"type": "error", "msg": "call_minutes_exceeded"})
            logger.info("[voice_ws] no call minutes left today for %s", _who)
            return
        set_voice_speaker_label(_label)
        _ms_seed = (time.monotonic() - _t_seed) * 1000
        _context = await _loop.run_in_executor(
            None, session_context_for, _who, _channel, _label, _recent, live_state)
        system_instruction = with_recent_turns(_base, _context)
        live_state["listen_ok"] = _listen_allowed(_who, _channel)
        live_tools = _build_live_tools(types, robot=_channel == _ROBOT_CHANNEL, user_id=_who,
                                       listen=live_state["listen_ok"])

        voice_name = (GEMINI_TTS_VOICE or "Aoede").strip()
        config_kwargs: Dict[str, Any] = dict(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                ),
                # His language; the native-audio models choose their own (`speech_lang`).
                language_code=speech_lang.LANGUAGE_CODE[live_state["lang"]],
            ),
            system_instruction=types.Content(
                parts=[types.Part(text=system_instruction)],
                role="user",
            ),
            tools=live_tools or [],
            # بدون هدول التفريغ ما بيوصل، فالمحادثات الصوتية ما بتنحفظ بالذاكرة.
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),

            # Resumption (reconnect after GoAway with state intact) and context
            # compression keep long calls alive past Google's ~10/15-minute limits.
            context_window_compression=_compression(types, system_instruction, live_tools),
        )
        # The thinking setting is per model, set at each dial (`_thinking_for`).

        # نهاية الدور بتتقرّر عنا دايمًا (إلا بمكالمة التطبيق مع SANDY_APP_TURNS=gemini):
        # كاشف جيميناي ما بيلاقي صمت ببثّ الروبوت، فالردّ كان يوصل بعد ما اللوح سكّر.
        auto_turns = _APP_TURNS_BY_GEMINI and get_voice_channel() == _APP_CHANNEL
        if auto_turns:
            # مكالمة التطبيق: جيميناي بيقرّر — شوف `_APP_TURNS_BY_GEMINI`.
            config_kwargs["realtime_input_config"] = types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    disabled=False,
                    start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                    prefix_padding_ms=_APP_PREFIX_MS,
                    silence_duration_ms=_APP_SILENCE_MS,
                ),
            )
        else:
            config_kwargs["realtime_input_config"] = types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(disabled=True),
            )
        # The session outlives the connection: on GoAway or a drop we reconnect with the
        # resumption handle; a board back within its grace takes up the one it left.
        kept = await _kept_handle(resume.take, _who, call_device)
        resume_handle: Optional[str] = kept[0] if kept else None
        live_state["resume"] = resume_handle
        if kept:
            # The model the handle was made on: the only one it opens on.
            live_state["model"] = kept[1]
        from_cache = resume_handle is not None
        retries = 0
        takeover_by = time.monotonic() + _TAKEOVER_S
        bridge_started = time.monotonic()
        # One clock for the whole call, reconnects included (`_call_watchdog`).
        live_state["call_started"] = time.monotonic()
        live_state["call_deadline"] = live_state["call_started"] + min(_CALL_MAX_S, _left)
        if _left < _CALL_MAX_S:
            live_state["deadline_reason"] = "call_minutes_exceeded"
        client = _live_client(GEMINI_API_KEY)

        while True:
            config_kwargs["session_resumption"] = types.SessionResumptionConfig(
                handle=resume_handle)
            config = types.LiveConnectConfig(**config_kwargs)

            _t_dial = time.monotonic()
            cm, session, model_name, last_error = await _open_live_session(
                client, config, only=live_state.get("model", "") if resume_handle else "")
            _ms_dial = (time.monotonic() - _t_dial) * 1000

            refusal = _live_refusal(last_error)
            if (not model_name and from_cache and _ALREADY_RE.search(str(last_error or ""))
                    and time.monotonic() < takeover_by and not reader.finished):
                # The device's old call still holds the session; it ends within
                # `calls.REPLACED_S` of seeing this one's claim, on either worker.
                logger.info("[voice_ws] the session is still held by this device's old call — "
                            "trying it again")
                await asyncio.sleep(_TAKEOVER_EVERY_S)
                continue
            if (not model_name and resume_handle and not refusal
                    and (from_cache or _HANDLE_RE.search(str(last_error or ""))
                         or getattr(last_error, "code", None) in (1007, 1008))):
                # The handle is stale (the board's, or a drop's): a fresh session instead.
                logger.info("[voice_ws] the session could not be resumed (%r) — opening a new one",
                            last_error)
                resume_handle = live_state["resume"] = None
                from_cache = False
                continue
            if (not model_name and resume_handle and refusal in ("", "timeout")
                    and retries < _RESUME_RETRIES and not reader.finished):
                # A reconnect after a drop or a GoAway that did not open: one more try.
                retries += 1
                await asyncio.sleep(_RESUME_BACKOFF_S * 2 ** (retries - 1))
                logger.warning("[voice_ws] the reconnect did not open (%r) — try %d of %d",
                               last_error, retries, _RESUME_RETRIES)
                continue
            if not model_name:
                _send_json(ws, {"type": "error",
                                "msg": _REFUSAL_FRAME.get(refusal, "live_model_unavailable")})
                logger.error("[voice_ws] no live session (%s); last: %r",
                             refusal or "no model accepted audio", last_error)
                monitor.note("voice", False)
                return

            from_cache = False
            remember_live_model(model_name)
            monitor.note("voice", True)
            live_state["model"] = model_name
            session = _BoundedSession(session)
            failure: Optional[BaseException] = None
            if time.monotonic() - bridge_started > resume.KEPT_S:
                retries = 0          # a while since the last drop: the next one gets all its tries
            bridge_started = time.monotonic()
            if away is not None:
                await _stop_side(away)
                away = None
                if live_state.pop("said_working", False):
                    await _loop.run_in_executor(live_state["carried"].tx, _send_json, ws,
                                                {"type": "end_turn"})
            try:
                # وين راح وقت فتح المكالمة (المايك شغّال طول الوقت؛ مئات المللي = الكاش انكسر).
                logger.info(
                    "[voice_ws] session open: seed=%.0fms dial=%.0fms total=%.0fms "
                    "(model=%s gate=%s cached=%s resumed=%s) %s",
                    _ms_seed, _ms_dial, _ms_seed + _ms_dial, model_name, gate_on,
                    "yes" if _ms_seed < 400 else "no", "yes" if resume_handle else "no", remote,
                )

                if reader.dropped:
                    logger.warning(
                        "[voice_ws] setup took long enough to drop %d buffered frames",
                        reader.dropped,
                    )

                recent = _RecentAudio()
                t_in = asyncio.create_task(
                    _device_to_live_auto(reader, session, recent,
                                         live_state=live_state)
                    if auto_turns else
                    _device_to_live(reader, session, recent, verify=gate_on,
                                    live_state=live_state))
                t_out = asyncio.create_task(
                    _live_to_device(ws, session, recent, live_state, gate_on, reader=reader))
                t_end = asyncio.create_task(_call_watchdog(live_state))

                # Whichever ends first ends this bridge: the device gone (nothing to send a
                # reply to), Gemini's side over, or the call over.
                done, pending = await asyncio.wait(
                    [t_in, t_out, t_end],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if t_end in done:
                    # Over: tell the device why.
                    _send_json(ws, _ended_frame(live_state["ended"], _channel))

                for t in pending:
                    await _stop_side(t)
                # Name which side ended and why (otherwise only the other task's CancelledError shows).
                for t in done:
                    if t is t_end:
                        logger.info("[voice_ws] call ended: %s", live_state.get("ended"))
                        continue
                    side = "device→live" if t is t_in else "live→device"
                    if t.cancelled():
                        logger.info("[voice_ws] %s cancelled", side)
                    elif t.exception():
                        failure = t.exception()
                        logger.error("[voice_ws] %s failed: %r", side, failure,
                                     exc_info=failure)
                    else:
                        logger.info("[voice_ws] %s ended cleanly, closing session", side)
                # Gemini's receive failing is told here by the relay, never swallowed.
                failure = live_state.pop("failure", None) or failure
            finally:
                # What `async with` would have done.
                await cm.__aexit__(None, None, None)

            resume_handle = live_state.get("resume") or resume_handle
            device_here = reader is not None and not reader.finished
            if live_state.get("ended") or not device_here:
                dropped = not device_here and not live_state.get("ended")
                if (dropped or live_state.get("ended") == RESTART) and resume_handle:
                    # The board dropped: kept a moment, it reconnects within its grace.
                    await _kept_handle(resume.keep, _who, call_device, resume_handle, model_name)
                elif live_state.get("ended") != "call_replaced":
                    # Over for good: the next call is a new one. (A newer call of this device
                    # has taken the handle, or keeps its own there.)
                    await _kept_handle(resume.drop, _who, call_device)
                break
            if live_state.get("goaway") and resume_handle:
                live_state["goaway"] = False
                logger.info("[voice_ws] reconnecting to the same session after GoAway")
                away = asyncio.create_task(_while_away(ws, live_state))
                continue
            if failure is None:
                break
            kind = _live_refusal(failure)
            if "CONTENT_TYPE_AUDIO" in str(failure) or "1007" in str(failure):
                # A refusal that got past the probe: unpin so the next call re-walks.
                forget_live_model(model_name)
            elif kind in ("", "timeout") and resume_handle and retries < _RESUME_RETRIES:
                # Dropped (1011, a reset) with the session resumable: back to it.
                retries += 1
                away = asyncio.create_task(_while_away(ws, live_state))
                await asyncio.sleep(_RESUME_BACKOFF_S * 2 ** (retries - 1))
                logger.warning("[voice_ws] Gemini dropped the call (%r) — resuming, try %d of %d",
                               failure, retries, _RESUME_RETRIES)
                continue
            _send_json(ws, {"type": "error", "msg": _REFUSAL_FRAME.get(kind, "live_error")})
            break

    except Exception as exc:
        logger.error("[voice_ws] Live session error (%s): %s", remote, exc)
        _send_json(ws, {"type": "error", "msg": "live_error"})
    finally:
        lease.cancel()
        if away is not None:
            away.cancel()
        live_state["carried"].close()
        if reader is not None:
            reader.stop()
        # Listening mode's time is its own, never the call's minutes (`listen`).
        listened = listen.listened_now(live_state, time.monotonic())
        if _held and (live_state.get("listen") or live_state.get("listen_ended")):
            await listen.wrap_up(live_state)
        await _loop.run_in_executor(None, calls.release, _account, _token)
        # The call's length counts against the day, also when it ended in an error.
        if _held and live_state.get("call_started"):
            from app.utils.thread_pool import submit_background
            submit_background(add_voice_seconds, _held,
                              time.monotonic() - float(live_state["call_started"]) - listened,
                              _label="voice-seconds")
            if listened:
                submit_background(add_listen_seconds, _held, listened, _label="listen-seconds")
        if _held:
            from app.utils import prompt_prewarm
            prompt_prewarm.release(_held)


def _ended_frame(why: str, channel: str) -> Dict[str, Any]:
    """What a call's end is told as. An app that does not know `restart` would show the word: it
    is told a server error's sentence, and why beside it."""
    if why == RESTART and channel == _APP_CHANNEL:
        return {"type": "error", "msg": "live_error", "why": RESTART}
    return {"type": "error", "msg": why}


def _listen_allowed(user_id: str, channel: str) -> bool:
    """Listening mode is offered on this call: its switch is on, and the call can hold it (the
    app with our own turn detector, or a board whose hello says it can)."""
    from app.features import listen_store
    if not listen_store.offered(user_id):
        return False
    if channel == _APP_CHANNEL:
        return not _APP_TURNS_BY_GEMINI
    return "listen" in _caps_var.get()


async def _keep_call_claim(account: str, token: str, device: str,
                           state: Dict[str, Any], kept_as: str) -> None:
    """Renew the call's claim while it lasts; once the same device opened a newer call,
    this one ends (`call_replaced`), seen within `calls.REPLACED_S`. The session's handle is kept beside it (as ``kept_as``,
    `resume`): a device whose Wi-Fi went is back before its old socket is seen closed, and its
    new call finds the session there."""
    loop = asyncio.get_running_loop()
    kept, kept_at = None, 0.0
    while True:
        beat = time.monotonic() + calls.HEARTBEAT_S
        look = time.monotonic() + calls.REPLACED_S
        while (left := beat - time.monotonic()) > 0:
            await asyncio.sleep(min(left, 0.5))
            if calls.told_to_end(token):
                logger.info("[voice_ws] the account is being erased — ending its call")
                state.setdefault("ended", "user_ended")
                return
            if time.monotonic() >= look:
                look = time.monotonic() + calls.REPLACED_S
                if await loop.run_in_executor(None, calls.replaced, account, token):
                    logger.info("[voice_ws] a newer call of the same device took over — "
                                "ending this one")
                    state.setdefault("ended", "call_replaced")
                    return
        if not await loop.run_in_executor(None, calls.still_ours, account, token, device):
            logger.info("[voice_ws] a newer call of the same device took over — ending this one")
            state.setdefault("ended", "call_replaced")
            return
        handle, now = state.get("resume"), time.monotonic()
        if handle and state.get("model") and (handle != kept or now - kept_at >= resume.KEPT_S / 2):
            await _kept_handle(resume.keep, account, kept_as, handle, state["model"])
            kept, kept_at = handle, now


# How long the bridge waits for a side it stopped before it stops it again (`_stop_side`).
_STOP_AGAIN_S = 0.5


async def _stop_side(t: "asyncio.Task") -> None:
    """Stop one side of a bridge and wait until it has stopped. On Python 3.11 a stop sent to
    the device side was now and then missed, and a bare `await` on it then waited for good:
    the call never ended. So the stop is sent again every `_STOP_AGAIN_S` until it is done."""
    try:
        while not t.done():
            t.cancel()
            await asyncio.wait({t}, timeout=_STOP_AGAIN_S)
    except asyncio.CancelledError:
        # Ours, not only the bridge's: the call itself is being cancelled.
        t.cancel()
        raise
    if not t.cancelled() and t.exception() is not None:
        logging.getLogger(__name__).debug("ignoring non-critical error", exc_info=t.exception())


# The worker is stopping: how long her reply may still go on, and how the call's end is named.
_RESTART_WAIT_S = 6.0
RESTART = "restart"


async def _call_watchdog(state: Dict[str, Any]) -> None:
    """Return once the call is over, with the reason in `state["ended"]`:
    `user_ended` when `end_call` ran and her goodbye never finished,
    `call_time_limit` at `state["call_deadline"]`, or `call_idle` after `_CALL_IDLE_S` with
    neither a turn she understood (`understood_at`: words in its transcript, not dropped as
    far or invented, so a TV in the room does not hold the call) nor her voice, or `restart` when the
    worker is stopping (`utils/stopping`). One per bridge; the deadline and the last turns live in `state`, so a GoAway
    reconnect neither resets nor extends them."""
    stop_by = None
    while True:
        if STOPPING.is_set() and not state.get("ended"):
            # The worker is stopping (a deploy, the daily restart): what she is saying is let
            # finish, for a moment, then each end is told and the board calls back.
            stop_by = stop_by or time.monotonic() + _RESTART_WAIT_S
            if _is_listening(state) or time.monotonic() >= stop_by \
                    or not (state.get("replying") or state.get("tools_out")):
                state["ended"] = RESTART
                return
            await asyncio.sleep(0.2)
            continue
        if state.get("ended"):
            # Ended from outside the bridge (`_keep_call_claim`, listening mode's quiet).
            return
        lis = state.get("listen")
        if lis is not None and lis.listening:
            # Listening mode keeps its own clocks (`_ListenMode.listen_loop`); the
            # call's are moved on by its length when it ends.
            await asyncio.sleep(min(1.0, max(0.05, _CALL_IDLE_S / 10)))
            continue
        now = time.monotonic()
        asked = state.get("end_asked_at")
        if asked is not None and now - float(asked) >= 2 * _GOODBYE_MAX_S:
            # `end_call` ran and no reply ever finished: hang up anyway.
            state["ended"] = "user_ended"
            return
        if now >= float(state["call_deadline"]):
            state["ended"] = state.get("deadline_reason") or "call_time_limit"
            return
        heard = max(float(state.get("call_started") or now),
                    float(state.get("understood_at") or 0),
                    float(state.get("her_voice_at") or 0))
        if now - heard >= _CALL_IDLE_S:
            state["ended"] = "call_idle"
            return
        await asyncio.sleep(min(1.0, max(0.05, _CALL_IDLE_S / 10)))
