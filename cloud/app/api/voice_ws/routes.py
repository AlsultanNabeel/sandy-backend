"""The voice sockets: a call or a robot's radio (`/voice`) and his voice's print (`/voice/enroll`),
each let in by its hello (`handshake`) and given one of this worker's places."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import List

from simple_websocket import ConnectionClosed

from app.api.voice_ws import calls
from app.api.voice_ws._config import logger
from app.api.voice_ws.device_reader import _send_json
from app.api.voice_ws.handshake import _authenticate, _client_addr, _device_var, _mode_var
from app.api.voice_ws.memory import _stm_chat_id, get_voice_identity
from app.api.voice_ws.session import _live_session
from app.brain import lang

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
    except ConnectionClosed:
        logger.info("[voice_ws] %s left before its hello was answered", remote)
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
