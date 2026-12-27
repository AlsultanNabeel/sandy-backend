"""Her replies spoken by the robot (20 Dec 2026).

His switch, `reply_on_robot` on his user row: while it is on, what she answers in the app's chat
is spoken by the robot in her own voice (Gemini TTS, as the app's read-aloud, made a few
sentences at a time so a long story starts at once and never runs past Gemini's deadline), and
on the app's
call her live voice plays from the robot's speaker instead of the phone. The words still show in
the chat: the conversation stays whole, and he can read what she said if he missed it.

No new path to the robot. Her audio goes down the robot's radio socket (§2.4f): the server
sends `radio` `open` on its control link, the robot opens its socket with ``"mode": "radio"``,
and `voice_ws/radio_relay` plays what waits here, the same 24 kHz PCM a station is. So it needs a
robot with the `radio` capability (firmware 0.13.0 on) and no firmware change. While a station
plays there, her words go into the station's stream.

What waits is kept per robot in this process: the app runs one worker (§2.1), and the socket
and the turn that speaks are served by it. A robot that does not open its socket within
`OPEN_WAIT_S` drops what was waiting, so old words never play late.

The robot's own call already answers from the robot: nothing here touches it. A robot holding a
call of its own (`calls`) is busy, and the reply stays on the phone.
"""
from __future__ import annotations

import contextvars
import io
import logging
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, Deque, Dict, Iterator, List, Optional, Tuple

from app.features import allowance, radio_stream
from app.utils.user_profiles import active_user_profile_context, as_user

logger = logging.getLogger(__name__)

CHUNK = radio_stream.CHUNK_BYTES
# Words not taken by a robot's socket within this are dropped: never her answer minutes late.
OPEN_WAIT_S = 15.0
# The robot is asked to open its socket again at most this often while words wait.
REOPEN_S = 5.0
# How long the robot takes to open its socket and fill its one-second cushion: the
# estimate of when she is done speaking (`speaking`) counts it.
OPEN_DELAY_S = 2.5
CUSHION_S = 1.0
# Her speech is made a few sentences at a time (`pieces`): the first piece small, so the robot
# starts within a second or two, the rest made while it speaks. One request for a whole story
# ran past Gemini's deadline (`GEMINI_TTS_TIMEOUT_MS`) and the robot said nothing, or spoke
# only after the whole reply was made.
FIRST_CHARS = 120
PIECE_CHARS = 400
# Pieces made at once; they are pushed in order.
MAKERS = 3
# A reply's longest text read aloud: a story, not a book.
MAX_CHARS = 4000
_CACHE_S = 3.0

# Why a reply stayed on the phone: `off` (his switch), `none` (no robot), `old` (no radio
# socket in its firmware), `offline`, `on_call` (the robot holds a call of its own),
# `minutes` (the day's voice minutes are spent), `allowance` (the month's allowance is).
OFF, NONE, OLD, OFFLINE, ON_CALL, MINUTES = "off", "none", "old", "offline", "on_call", "minutes"


class _Line:
    """One robot's speaker: the words waiting for its socket."""

    def __init__(self) -> None:
        self.q: Deque[bytes] = deque()
        self.since = 0.0          # when the oldest waiting chunk came
        self.sockets = 0          # its socket is open (served by `radio_relay`)
        self.asked_at = -REOPEN_S  # the last `radio open`
        self.cut = False          # dropped: the robot is to drop what it holds too
        self.held_until = 0.0     # a call keeps its socket open between her turns
        self.busy_until = 0.0     # when the robot should be done saying what it was given
        self.coming_until = 0.0   # her speech is being made (`coming`): its socket waits for it
        self.whose = ""           # the account whose replies it says (`robot`)


_lines: Dict[str, _Line] = {}
# How many replies each robot was given: the newest is the one it says (`reply`).
_reply_no: Dict[str, int] = {}
_lock = threading.Lock()
_wanted: Dict[str, Tuple[bool, float]] = {}


def _line(node_id: str) -> _Line:
    line = _lines.get(node_id)
    if line is None:
        line = _lines[node_id] = _Line()
    return line


def _drop_old(node_id: str, line: _Line) -> None:
    """Under `_lock`: words no socket took within `OPEN_WAIT_S` are dropped, whoever looks first:
    the next words, or a socket that opened for something else."""
    if line.q and not line.sockets and time.monotonic() - line.since > OPEN_WAIT_S:
        logger.info("[robot_voice] %s never opened its socket: %d chunks dropped", node_id, len(line.q))
        line.q.clear()
        line.busy_until = 0.0


# ── His switch ───────────────────────────────────────────────────────────────

def wanted(user_id: str) -> bool:
    """His switch, read at most every `_CACHE_S` (a call asks it at every turn)."""
    if not user_id:
        return False
    now = time.monotonic()
    hit = _wanted.get(user_id)
    if hit is not None and now - hit[1] < _CACHE_S:
        return hit[0]
    from app.features import users_store
    on = users_store.reply_on_robot(user_id)
    _wanted[user_id] = (on, now)
    return on


def set_wanted(user_id: str, on: bool) -> bool:
    from app.features import users_store
    if not users_store.set_reply_on_robot(user_id, on):
        return False
    _wanted[user_id] = (bool(on), time.monotonic())
    return True


# ── Which robot ──────────────────────────────────────────────────────────────

def robot(user_id: str) -> Tuple[Optional[str], str]:
    """``(node_id, "")`` of his robot that can speak now, or ``(None, why)``."""
    from app.api.voice_ws import calls
    from app.features import node_store
    from app.features import radio_store as R
    with active_user_profile_context(as_user(user_id)):
        node, why = R.robot_for(node_store.list_nodes())
    if node is None:
        return None, why
    node_id = str(node.get("node_id") or "")
    if calls.device_on_call(user_id) == node_id:
        return None, ON_CALL
    with _lock:
        _line(node_id).whose = user_id
    return node_id, ""


def route(user_id: str) -> Tuple[Optional[str], str]:
    """Where her reply goes: ``(node_id, "")``, or ``(None, why)`` with `OFF` when his switch
    is off."""
    if not wanted(user_id):
        return None, OFF
    return robot(user_id)


# ── Her words, in ────────────────────────────────────────────────────────────

def push(node_id: str, pcm: bytes) -> None:
    """Her audio (24 kHz 16-bit mono) for the robot; its socket is asked for when none is open."""
    if not node_id or not pcm:
        return
    now = time.monotonic()
    with _lock:
        line = _line(node_id)
        _drop_old(node_id, line)
        if not line.q:
            line.since = now
        for i in range(0, len(pcm), CHUNK):
            line.q.append(pcm[i:i + CHUNK])
        start = max(line.busy_until, now + (CUSHION_S if line.sockets else OPEN_DELAY_S))
        line.busy_until = start + len(pcm) / radio_stream.BYTES_PER_S
        ask = not line.sockets and now - line.asked_at >= REOPEN_S
        if ask:
            line.asked_at = now
    if ask:
        _ask_to_open(node_id)


def coming(node_id: str, seconds: float) -> None:
    """Her speech for this robot is being made and comes within ``seconds`` (0: no more comes).
    The robot is asked to open its socket now, so it is open by the time her first words are,
    and its socket waits for them."""
    now = time.monotonic()
    with _lock:
        line = _line(node_id)
        line.coming_until = now + max(0.0, seconds)
        ask = seconds > 0 and not line.sockets and now - line.asked_at >= REOPEN_S
        if ask:
            line.asked_at = now
    if ask:
        _ask_to_open(node_id)


def _ask_to_open(node_id: str) -> None:
    """In the background: the ask waits for the robot's answer, and a call's loop never does."""
    from app.utils.thread_pool import submit_soon
    submit_soon(_open, node_id, _label="robot_voice_open")


def _open(node_id: str) -> None:
    from app.features import radio_store as R
    with _lock:
        whose = _line(node_id).whose
    # Asked in his name: a robot that is another's by now is not his to open.
    with active_user_profile_context(as_user(whose) if whose else None):
        asked = R.open_on_robot(node_id)
    if not asked:
        logger.warning("[robot_voice] %s was not asked to open its socket", node_id)


def _open_again(node_id: str) -> None:
    """Asked once more after its socket closed under her words, when they still wait: not once they
    were cut, or the robot changed hands or opened it by itself."""
    if unopened(node_id):
        _open(node_id)


def cut(node_id: str) -> None:
    """He spoke over her: nothing more of this reply plays, and the robot drops what it holds."""
    with _lock:
        line = _lines.get(node_id)
        if line is None:
            return
        line.q.clear()
        line.cut = True
        line.busy_until = 0.0


def forget(node_id: str) -> None:
    """The robot changed hands: words waiting for it, or still being made, are not said on it."""
    with _lock:
        _reply_no[node_id] = _reply_no.get(node_id, 0) + 1
        line = _lines.get(node_id)
        if line is not None:
            line.q.clear()
            line.whose = ""
            line.busy_until = line.held_until = line.coming_until = 0.0


def hold(node_id: str, seconds: float) -> None:
    """Keep the robot's socket open this long past now (a call between her turns); 0 lets go."""
    with _lock:
        _line(node_id).held_until = time.monotonic() + max(0.0, seconds)


def unopened(node_id: str) -> bool:
    """Words wait for this robot and no socket of its is open to take them."""
    line = _lines.get(node_id or "")
    return line is not None and bool(line.q) and not line.sockets


def take_back(node_id: str) -> List[bytes]:
    """What waits for the robot, off its line: it goes to the phone instead."""
    with _lock:
        line = _line(node_id)
        words = list(line.q)
        line.q.clear()
        line.busy_until = 0.0
        return words


def speaking(node_id: str) -> bool:
    """The robot is, by estimate, still saying what it was given."""
    line = _lines.get(node_id or "")
    return line is not None and time.monotonic() < line.busy_until


# ── Her words, out (the robot's socket, `radio_relay`) ───────────────────────

@contextmanager
def attached(node_id: str) -> Iterator[None]:
    """The robot's socket is open for as long as this runs. Words that came as it closed ask
    for it again shortly, once the robot has finished closing this one."""
    with _lock:
        line = _line(node_id)
        _drop_old(node_id, line)
        line.sockets += 1
        waited = time.monotonic() - line.asked_at
    if waited < OPEN_WAIT_S:
        logger.info("[robot_voice] %s opened its socket %.1f s after it was asked", node_id, waited)
    try:
        yield
    finally:
        with _lock:
            line = _line(node_id)
            line.sockets -= 1
            again = not line.sockets and bool(line.q)
            if again:
                line.asked_at = line.since = time.monotonic()
        if again:
            # A `radio open` that lands before the robot acted on this socket's end is undone
            # by that end, so it is sent once the robot is done with it.
            timer = threading.Timer(OPEN_DELAY_S, _open_again, args=(node_id,))
            timer.daemon = True
            timer.start()


def pending(node_id: str) -> bool:
    """Words wait for this robot, or are being made for it (`coming`)."""
    with _lock:
        line = _lines.get(node_id or "")
        if line is None:
            return False
        _drop_old(node_id, line)
        return bool(line.q) or time.monotonic() < line.coming_until


def attached_to(node_id: str) -> bool:
    """The robot's radio socket is open."""
    line = _lines.get(node_id or "")
    return line is not None and line.sockets > 0


def take(node_id: str) -> Optional[bytes]:
    """The next chunk of her words for this robot, or None."""
    with _lock:
        line = _lines.get(node_id)
        if line is None or not line.q:
            return None
        return line.q.popleft()


def take_cut(node_id: str) -> bool:
    """Whether her words were cut since the last ask (the socket then drops what the robot holds)."""
    with _lock:
        line = _lines.get(node_id)
        if line is None or not line.cut:
            return False
        line.cut = False
        return True


def held(node_id: str) -> bool:
    line = _lines.get(node_id or "")
    return line is not None and time.monotonic() < line.held_until


# ── The chat's reply ─────────────────────────────────────────────────────────

_CODE = re.compile(r"```.*?(?:```|\Z)", re.S)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"https?://\S+")
_MARKS = re.compile(r"[*_#`>|~]+")
_SPACE = re.compile(r"[ \t]+")


def speakable(text: str) -> str:
    """What of a chat reply is read aloud: no markdown, no links, no block of code."""
    text = _LINK.sub(r"\1", _CODE.sub("", text or ""))
    text = _URL.sub("", text)
    text = _MARKS.sub("", text)
    text = "\n".join(_SPACE.sub(" ", ln).strip() for ln in text.splitlines())
    return text.strip()[:MAX_CHARS]


_SENTENCE = re.compile(r"(?<=[.!?؟…])\s+|\n+")
_BREAK = re.compile(r"[،,;:]\s")
_makers = ThreadPoolExecutor(max_workers=MAKERS, thread_name_prefix="robot_voice_tts")


def _cut(text: str, limit: int) -> Tuple[str, str]:
    """``text`` cut before ``limit``: at its last comma, else its last space, else hard."""
    head = text[:limit]
    at = max((m.end() for m in _BREAK.finditer(head)), default=0) or head.rfind(" ") + 1
    at = at or limit
    return text[:at].strip(), text[at:].strip()


def pieces(text: str) -> List[str]:
    """``text`` as the pieces her speech is made in: whole sentences, the first piece at most
    `FIRST_CHARS`, the others at most `PIECE_CHARS`; a sentence too long is cut at a comma."""
    out: List[str] = []
    cur = ""

    def limit() -> int:
        return FIRST_CHARS if not out else PIECE_CHARS
    for sentence in (s.strip() for s in _SENTENCE.split(text or "")):
        if not sentence:
            continue
        if cur and len(cur) + 1 + len(sentence) > limit():
            out.append(cur)
            cur = ""
        cur = f"{cur} {sentence}" if cur else sentence
        while len(cur) > limit():
            head, cur = _cut(cur, limit())
            out.append(head)
    if cur:
        out.append(cur)
    return out


def _speech(words: str) -> Optional[bytes]:
    """One piece in her voice as 24 kHz PCM, or None."""
    from app.integrations.gemini_tts import synthesize_voice_with_gemini
    wav = synthesize_voice_with_gemini(words)
    if not wav:
        return None
    try:
        return b"".join(radio_stream.pcm_chunks(io.BytesIO(wav)))
    except radio_stream.StreamError as exc:
        logger.warning("[robot_voice] the reply's speech could not be read: %s", exc)
        return None


def say(user_id: str, node_id: str, text: str, number: int = 0) -> bool:
    """``text`` in her voice on the robot, piece by piece (`pieces`): each goes to the robot as
    soon as it and those before it are made. A piece that cannot be made ends her words there,
    so she never skips a part, and so does a newer reply (``number``, `_reply_no`). It spends voice minutes as `/api/voice/tts` does."""
    from app.features import trace_store
    parts = pieces(speakable(text))
    if not parts:
        return False
    with active_user_profile_context(as_user(user_id)), trace_store.background(user_id, "robot_voice"):
        return _say(user_id, node_id, parts, number)


def _say(user_id: str, node_id: str, parts: List[str], number: int = 0) -> bool:
    from app.features.usage_store import add_voice_seconds
    t0 = time.monotonic()
    coming(node_id, OPEN_WAIT_S)
    # Each in a copy of this context, so what it costs is on this reply's row.
    made = [_makers.submit(contextvars.copy_context().run, _speech, words) for words in parts]
    said, first_ms = 0, 0.0
    try:
        for job in made:
            pcm = job.result()
            if not pcm:
                logger.warning("[robot_voice] no speech made for piece %d of %d", said + 1,  # gate: not private, a count
                               len(parts))
                break
            if number and _reply_no.get(node_id) != number:
                break
            push(node_id, pcm)
            coming(node_id, OPEN_WAIT_S)   # the next piece is on its way
            add_voice_seconds(user_id, len(pcm) / radio_stream.BYTES_PER_S)
            if not said:
                first_ms = (time.monotonic() - t0) * 1000
            said += 1
    finally:
        for job in made:
            job.cancel()
        if not number or _reply_no.get(node_id) == number:
            coming(node_id, 0)
    logger.info("[robot_voice] %s: %d of %d pieces, %d chars, first speech after %.0f ms, "
                "all after %.0f ms", node_id, said, len(parts), sum(map(len, parts)), first_ms,  # gate: not private, a count
                (time.monotonic() - t0) * 1000)
    return said > 0


def reply(user_id: str, text: str) -> Optional[Dict[str, Any]]:
    """A chat reply, on his robot when his switch is on: None when it is off, else
    ``{"spoken": True}`` (the speech is made in the background, so the reply is not held up)
    or ``{"spoken": False, "why": …}`` and the reply stays in the chat alone."""
    from app.api.metering import voice_seconds_left
    from app.utils.thread_pool import submit_soon
    if not text or not wanted(user_id):
        return None
    node_id, why = robot(user_id)
    if node_id is None:
        return {"spoken": False, "why": why}
    if voice_seconds_left(user_id) <= 0:
        return {"spoken": False, "why": MINUTES}
    if allowance.over(user_id):
        return {"spoken": False, "why": allowance.CODE}
    with _lock:
        _reply_no[node_id] = number = _reply_no.get(node_id, 0) + 1
    cut(node_id)        # what is left of the reply before it gives way to this one
    submit_soon(say, user_id, node_id, text, number, _label="robot_voice")
    return {"spoken": True}


def _reset_for_tests() -> None:
    with _lock:
        _lines.clear()
        _reply_no.clear()
    _wanted.clear()
