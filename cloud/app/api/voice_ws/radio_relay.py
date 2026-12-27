"""The robot's radio socket (phase six): a signed hello with ``"mode": "radio"`` comes here
instead of a call (`routes._voice_stream`), and the station plays on her speaker in her own
voice's format, 24 kHz 16-bit mono, as binary frames.

The same socket carries her replies when his «reply on the robot» switch is on
(`features/robot_voice`, 20 Dec 2026): with a station playing they go into its stream (`Relay`),
and with none the socket is hers alone (`Speaking`) until she has said all and a short while
passed with nothing more, or a station starts on it.

No Gemini, no call slot, no call lease: its own `RADIO_MAX` slots per worker. Nothing of the
robot's mic comes up (the board sends none while its radio plays). What plays is the account's
row (`radio_store`), read every `POLL_S`: a new station, the volume (`{"type": "radio", "gain":
N}`), a stop, the sleep timer, all reach the robot within two seconds from any worker. It ends
with ``{"type": "radio_end", "why": …}``:

- ``nothing``: no radio asked for this robot (a robot that opened by mistake, the switch off);
- ``stopped``: stopped, or moved to the phone or another robot;
- ``sleep``: the sleep timer; ``limit``: `RADIO_QUIET_MAX_S` with no word to her;
- ``dead``: no station of the mood or the search plays; ``busy``: the worker's slots are full;
- ``restart``: this worker is going down (a deploy), before gunicorn's graceful timeout.

A station that dies (`DEAD_S` with no audio, a decode error, the end of its stream) gives way to
its backup, then the next of its mood or search, with a short sentence first made once a
language by Gemini's voice and kept in this worker (`_phrase`), so no call minute is spent.
At the end, one background trace row: a stand-in tool ``radio_stream`` with the station, the
seconds, the bytes sent, the decoder's CPU time, the switches and why it ended, and its fee
(`pricing.FEES["radio_hour"]`).
"""
from __future__ import annotations

import io
import json
import logging
import queue
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.api.voice_ws._config import RADIO_MAX, RADIO_QUIET_MAX_S
from app.brain import lang
from app.features import radio_store as R
from app.features import radio_stream
from app.features import robot_voice
from app.utils.stopping import STOPPING

logger = logging.getLogger(__name__)

slots = threading.BoundedSemaphore(RADIO_MAX)
# Each robot's socket of now, by its id: one that opened after it ends the older, which may be
# dead without knowing it and would take a part of her words.
_sockets: Dict[str, object] = {}
# How far ahead of the robot's playback the stream may run (its radio buffer holds about 10 s).
AHEAD_S = 6.0
DEAD_S = 6.0
POLL_S = 1.0
QUIET_EVERY_S = 60.0
_QUEUE_CHUNKS = 400          # 16 s of decoded audio between the decoder and the socket
# Her words on a socket with no station: it ends this long after the last of them played, unless
# a call holds it (`robot_voice.hold`).
LINGER_S = 4.0
# Silence after her last words: the robot plays nothing until a second is buffered, and its last
# chunk only with one more behind it, so a short reply would wait or lose its end.
_TAIL = bytes(int(radio_stream.BYTES_PER_S * 1.2) & ~1)
_phrases: Dict[str, List[bytes]] = {}
_phrases_lock = threading.Lock()
# One that could not be made is tried again after this, never asked for at every station.
_PHRASE_AGAIN_S = 60.0
_phrase_failed: Dict[str, float] = {}


def _phrase(key: str, language: str) -> List[bytes]:
    """A short sentence in her voice as 24 kHz chunks, made once a language and accent
    in this worker (Gemini's text to speech, `gemini_tts._style`); none when it cannot be made."""
    from app.brain.persona import dialect_of
    from app.utils.user_profiles import current_user_id
    name = f"{key}:{language}:{dialect_of(current_user_id())}"
    with _phrases_lock:
        if name in _phrases:
            return _phrases[name]
        if time.monotonic() - _phrase_failed.get(name, float("-inf")) < _PHRASE_AGAIN_S:
            return []
    from app.integrations.gemini_tts import synthesize_voice_with_gemini
    with lang.using(language):
        wav = synthesize_voice_with_gemini(lang.say(key))
    chunks: List[bytes] = []
    if wav:
        try:
            chunks = list(radio_stream.pcm_chunks(io.BytesIO(wav)))
        except radio_stream.StreamError:
            chunks = []
    with _phrases_lock:
        if chunks:
            _phrases[name] = chunks
        else:
            _phrase_failed[name] = time.monotonic()
    return chunks


def _station_for(row: Dict[str, Any], device_id: str) -> Optional[Dict[str, Any]]:
    """His station when it plays on this robot, else None."""
    now = R.playing(row)
    if now is None or now.get("where") != R.ROBOT:
        return None
    if now.get("node_id") and now["node_id"] != device_id:
        return None
    return now


def _louder(chunk: bytes, gain: int) -> bytes:
    """Her words at her own level over a station the robot plays at ``gain`` of 100."""
    if gain >= 100 or gain <= 0:
        return chunk
    import numpy as np
    samples = np.frombuffer(chunk[:len(chunk) & ~1], dtype="<i2").astype(np.int32) * 100 // gain
    return np.clip(samples, -32768, 32767).astype("<i2").tobytes()


class _Feeder:
    """One station, opened and decoded on its own thread into a queue."""

    def __init__(self, url: str):
        self.url = url
        self.q: "queue.Queue[bytes]" = queue.Queue(_QUEUE_CHUNKS)
        self.stop = threading.Event()
        self.failed = ""
        self.ended = False
        self.last_at = time.monotonic()
        self.cpu_s = 0.0
        self.thread = threading.Thread(target=self._run, name="radio_feed", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        cpu0 = time.thread_time()
        try:
            resp, _ = radio_stream.open_stream(self.url)
            with resp:
                for chunk in radio_stream.pcm_chunks(resp, self.stop):
                    self.last_at = time.monotonic()
                    while not self.stop.is_set():
                        try:
                            self.q.put(chunk, timeout=0.2)
                            break
                        except queue.Full:
                            self.last_at = time.monotonic()   # held back on purpose, not dead
                    if self.stop.is_set():
                        return
        except radio_stream.StreamError as exc:
            self.failed = exc.code
        except radio_stream.READ_ERRORS as exc:  # a read that failed is a station that stopped
            self.failed = type(exc).__name__
        finally:
            self.ended = True
            self.cpu_s = time.thread_time() - cpu0

    def dead(self, now: float) -> bool:
        if self.failed == "killed":
            return True
        if not self.q.empty():
            return False
        return bool(self.failed) or self.ended or now - self.last_at > DEAD_S

    def close(self) -> None:
        self.stop.set()


def _last_talk(user_id: str, row: Dict[str, Any]) -> float:
    """When he last spoke to her (a turn anywhere, a radio tool), as a Unix time."""
    from app.brain import stm
    times = [row.get("last_talk_at"), (row.get("now") or {}).get("started_at")]
    for turn in stm.recent_turns_for_user(user_id, limit=6):
        if turn.get("role") == "user":
            times.append(turn.get("timestamp"))
    best = 0.0
    for t in times:
        if isinstance(t, str):
            try:
                t = datetime.fromisoformat(t)
            except ValueError:
                continue
        if isinstance(t, datetime):
            best = max(best, (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp())
    return best


class Relay:
    """One robot's radio, for as long as its socket lasts."""

    def __init__(self, send: Callable[[Any], None], user_id: str, device_id: str, *,
                 is_open: Callable[[], bool] = lambda: True,
                 phrase: Callable[[str, str], List[bytes]] = _phrase,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 nap: Callable[[float], None] = time.sleep):
        self.send, self.user_id, self.device_id = send, user_id, device_id
        self.is_open, self.phrase, self.clock, self.wall, self.nap = is_open, phrase, clock, wall, nap
        self.language = lang.for_user(user_id)
        self.rev = -1
        self.gain = R.GAIN_DEFAULT
        self.station: Dict[str, Any] = {}
        self.chain: List[str] = []
        self.tried: List[str] = []
        self.kill = 0
        self.feeder: Optional[_Feeder] = None
        self.bytes_out = 0
        self.switches = 0
        self.cpu_s = 0.0
        self.t0 = self.clock()
        self.sent_s = 0.0
        self.next_poll = self.t0 + POLL_S
        self.next_beat = self.t0

    # The socket

    def _json(self, payload: Dict[str, Any]) -> None:
        self.send(json.dumps(payload))

    def _audio(self, chunk: bytes) -> None:
        self.send(chunk)
        self.bytes_out += len(chunk)
        # A gap the robot sat silent through is not owed: made up for in one burst, it would
        # pass what the robot's buffer holds, which drops the rest.
        self.sent_s = max(self.sent_s, self.clock() - self.t0) + len(chunk) / radio_stream.BYTES_PER_S

    def _ahead(self) -> float:
        return self.sent_s - (self.clock() - self.t0)

    def _say(self, key: str) -> None:
        for chunk in self.phrase(key, self.language):
            self._audio(chunk)

    # What plays

    def _mine(self, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return _station_for(row, self.device_id)

    def _tune(self, station: Dict[str, Any]) -> None:
        """Play ``station``: its own link, then its backups."""
        self.station = station
        self.chain = [station["url"], *station.get("backups", [])]
        self._open_next_link()

    def _open_next_link(self) -> bool:
        if self.feeder is not None:
            self.feeder.close()
            self.cpu_s += self.feeder.cpu_s
        self.feeder = None
        if not self.chain:
            return False
        self.feeder = _Feeder(self.chain.pop(0))
        return True

    def _alternative(self, tried: List[str]) -> Optional[Dict[str, Any]]:
        """The next station of the same mood or search that was not tried."""
        from app.brain import tools_radio
        seen = set(tried) | {self.station.get("uuid")}
        try:
            if self.station.get("mood"):
                stations = R.mood_stations(self.station["mood"], self.language)
            elif self.station.get("query"):
                with lang.using(self.language):
                    stations, _ = tools_radio._candidates(self.station["query"], R.ROBOT)
            else:
                stations = []
        except R.DirectoryDown:
            stations = []
        return next((s for s in stations if s["uuid"] not in seen), None)

    def _station_died(self) -> bool:
        """The station stopped: its next link, else another station with a sentence first.
        False when nothing is left. A station he picked meanwhile is his, read at once."""
        logger.info("[radio] %s: a station stopped (%s)", self.device_id,
                    self.feeder.failed if self.feeder else "?")
        if self._open_next_link():
            return True
        nxt = self._alternative(self.tried)
        if nxt is None:
            return False
        tried = [*self.tried, nxt["uuid"]][-R.TRIED_KEPT:]
        try:
            row = R.change(at_rev=self.rev, station=nxt, tried=tried)
            if not row:
                self.next_poll = self.clock()
                self.nap(0.05)
                return True
            self.rev = int(row.get("rev") or self.rev)
        except PyMongoError as exc:
            logger.warning("[radio] the station it moved to was not kept: %s", exc)
        self.switches += 1
        self.tried = tried
        self._say("radio_switched")
        self._tune(nxt)
        return True

    # The loop

    def _poll(self) -> Optional[str]:
        """The row read again: why it ends, or None. A database that does not answer ends
        nothing: what plays goes on, and the next poll reads it."""
        try:
            return self._read_again()
        except PyMongoError as exc:
            logger.warning("[radio] %s: its row was not read: %s", self.device_id, exc)
            return None

    def _read_again(self) -> Optional[str]:
        row = R.read()
        now = self._mine(row)
        if now is None:
            return "stopped"
        self.tried = list(now.get("tried") or self.tried)
        stop_at = now.get("stop_at")
        if isinstance(stop_at, datetime):
            at = (stop_at if stop_at.tzinfo else stop_at.replace(tzinfo=timezone.utc)).timestamp()
            if self.wall() >= at:
                R.stop()
                return "sleep"
        if self.clock() >= self.next_beat:
            self.next_beat = self.clock() + R.BEAT_S
            R.beat()
        rev = int(row.get("rev") or 0)
        if rev != self.rev:
            self.rev = rev
            if int(now.get("kill") or 0) != self.kill:
                # The owner's «cut the station» (`POST /api/owner/radio/kill`): it dies here.
                self.kill = int(now.get("kill") or 0)
                if self.feeder is not None:
                    self.feeder.failed = "killed"
                    self.feeder.close()
            if int(now.get("gain") or self.gain) != self.gain:
                self.gain = int(now.get("gain") or self.gain)
                self._json({"type": "radio", "gain": self.gain})
            station = now.get("station") or {}
            if station.get("uuid") != self.station.get("uuid") or station.get("url") != self.station.get("url"):
                self._tune(station)
        return None

    def _quiet_too_long(self) -> bool:
        try:
            if self.wall() - _last_talk(self.user_id, R.read()) < RADIO_QUIET_MAX_S:
                return False
            R.stop()
        except PyMongoError as exc:
            logger.warning("[radio] %s: when he last spoke was not read: %s", self.device_id, exc)
            return False
        return True

    def run(self) -> str:
        try:
            row = R.read()
        except PyMongoError as exc:
            # Not «nothing to play»: the robot tries again in a moment, as after a restart.
            logger.warning("[radio] %s: its row was not read: %s", self.device_id, exc)
            self._json({"type": "radio_end", "why": "restart"})
            return "restart"
        now = self._mine(row)
        if now is None:
            self._json({"type": "radio_end", "why": "nothing"})
            return "nothing"
        self.rev = int(row.get("rev") or 0)
        self.kill = int(now.get("kill") or 0)
        self.gain = int(now.get("gain") or R.GAIN_DEFAULT)
        self._json({"type": "radio", "gain": self.gain})
        self.tried = list(now.get("tried") or [])
        try:
            self._tune(now["station"])
            why = self._loop()
        finally:  # whatever ends the loop, an error too, the station's thread and stream close
            if self.feeder is not None:
                self.feeder.close()
                self.cpu_s += self.feeder.cpu_s
        if why != "gone":
            try:
                self._json({"type": "radio_end", "why": why})
            except (OSError, RuntimeError):  # the robot may be gone already
                pass
        return why

    def _loop(self) -> str:
        next_quiet = self.clock() + QUIET_EVERY_S
        while True:
            if STOPPING.is_set():
                return "restart"
            if not self.is_open():
                return "gone"
            now = self.clock()
            if now >= self.next_poll:
                self.next_poll = now + POLL_S
                why = self._poll()
                if why:
                    return why
            if now >= next_quiet:
                next_quiet = now + QUIET_EVERY_S
                if self._quiet_too_long():
                    return "limit"
            feeder = self.feeder
            if feeder is None or feeder.dead(now):
                if not self._station_died():
                    self._say("radio_all_dead")
                    try:
                        R.stop()
                    except PyMongoError as exc:      # `R.sweep` stops it
                        logger.warning("[radio] %s: its stop was not kept: %s", self.device_id, exc)
                    return "dead"
                continue
            if self._ahead() >= AHEAD_S:
                self.nap(0.05)
                continue
            robot_voice.take_cut(self.device_id)   # the station's sound is not hers to drop
            words = robot_voice.take(self.device_id)
            if words is not None:
                # Her reply goes in before the station's next chunk; the station waits.
                try:
                    self._audio(_louder(words, self.gain))
                except (OSError, RuntimeError):
                    return "gone"
                continue
            try:
                chunk = feeder.q.get(timeout=0.05)
            except queue.Empty:
                continue
            try:
                self._audio(chunk)
            except (OSError, RuntimeError):  # the robot hung up
                return "gone"

    def trace(self, why: str) -> None:
        """One background trace row of this stream, with its fee."""
        from app.features import trace_store
        seconds = self.clock() - self.t0
        with trace_store.background(self.user_id, "radio", keep=True):
            trace_store.note_tool("radio_stream",
                                  {"station": self.station.get("name", ""), "uuid": self.station.get("uuid", ""),
                                   "node": self.device_id, "where": R.ROBOT},
                                  {"ok": why not in ("dead", "nothing"), "seconds": round(seconds, 1),
                                   "bytes": self.bytes_out, "cpu_s": round(self.cpu_s, 2),
                                   "switches": self.switches, "why": why}, ms=seconds * 1000)
            trace_store.note_fee("radio_hour", seconds / 3600)


class Speaking:
    """The socket with no station: her words as they come (`robot_voice`), paced like a
    station's, then `LINGER_S` with nothing more and it ends (``stopped``). Ends ``radio`` when a
    station starts on this robot, and the same socket goes on as its `Relay`."""

    def __init__(self, send: Callable[[Any], None], user_id: str, device_id: str, *,
                 is_open: Callable[[], bool] = lambda: True,
                 clock: Callable[[], float] = time.monotonic,
                 nap: Callable[[float], None] = time.sleep):
        self.send, self.user_id, self.device_id = send, user_id, device_id
        self.is_open, self.clock, self.nap = is_open, clock, nap
        self.bytes_out = 0

    def _json(self, payload: Dict[str, Any]) -> None:
        self.send(json.dumps(payload))

    def _station(self) -> bool:
        return R.offered(self.user_id) and _station_for(R.row(), self.device_id) is not None

    def run(self) -> str:
        why = self._loop()
        if why not in ("gone", "radio"):
            try:
                self._json({"type": "radio_end", "why": why})
            except (OSError, RuntimeError):  # the robot may be gone already
                pass
        return why

    def _loop(self) -> str:
        dev = self.device_id
        # Her words at the robot's own level: a station's gain does not apply to them.
        self._json({"type": "radio", "gain": 100})
        play_end = self.clock()   # when the robot will have played all it was sent
        tailed = True             # the silence after her last words went
        next_poll = self.clock() + POLL_S
        while True:
            if STOPPING.is_set():
                return "restart"
            if not self.is_open():
                return "gone"
            now = self.clock()
            if robot_voice.take_cut(dev):
                # He spoke over her: the robot drops what it holds (`want: false` flushes it).
                self._json({"type": "radio", "want": False})
                play_end, tailed = now, True
            if now >= next_poll:
                next_poll = now + POLL_S
                if self._station():
                    return "radio"
            ahead = play_end - now
            piece = robot_voice.take(dev) if ahead < AHEAD_S else None
            if piece is None and not tailed and ahead < 0.3:
                piece, tailed = _TAIL, True
            elif piece is not None:
                tailed = False
            if piece is not None:
                try:
                    self.send(piece)
                except (OSError, RuntimeError):  # the robot hung up
                    return "gone"
                self.bytes_out += len(piece)
                play_end = max(play_end, now) + len(piece) / radio_stream.BYTES_PER_S
                continue
            if (tailed and now - play_end >= LINGER_S and not robot_voice.pending(dev)
                    and not robot_voice.held(dev)):
                return "stopped"
            self.nap(0.05)


def end_on(device_id: str) -> None:
    """The robot changed hands: its open radio socket was the one's before."""
    _sockets.pop(device_id, None)


def serve(ws, remote: str, user_id: str, device_id: str) -> None:
    """A robot's radio socket, after its signed hello said ``mode: radio``."""
    from app.utils.user_profiles import active_user_profile_context, as_user

    def send(payload: Any) -> None:
        ws.send(payload)

    words = robot_voice.pending(device_id)
    if not user_id or not (words or R.offered(user_id)):
        send(json.dumps({"type": "radio_end", "why": "nothing"}))
        return
    if not slots.acquire(blocking=False):
        logger.warning("[radio] %s refused: this worker is at its radio limit", remote)
        send(json.dumps({"type": "radio_end", "why": "busy"}))
        return
    _sockets[device_id] = ws

    def is_open() -> bool:
        return bool(getattr(ws, "connected", True)) and _sockets.get(device_id) is ws
    try:
        with active_user_profile_context(as_user(user_id)), robot_voice.attached(device_id):
            if words and not (R.offered(user_id) and _station_for(R.row(), device_id)):
                speaking = Speaking(send, user_id, device_id, is_open=is_open)
                why = speaking.run()
                logger.info("[radio] %s: her words ended: %s, %d bytes", device_id, why,
                            speaking.bytes_out)
                if why != "radio":
                    return
            relay = Relay(send, user_id, device_id, is_open=is_open)
            why = relay.run()
            logger.info("[radio] %s ended: %s after %.0fs, %d bytes, %d switches", device_id, why,
                        relay.clock() - relay.t0, relay.bytes_out, relay.switches)
            if why != "nothing":
                relay.trace(why)
    finally:
        if _sockets.get(device_id) is ws:
            _sockets.pop(device_id, None)
        slots.release()
