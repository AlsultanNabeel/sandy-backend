"""What goes out to the device on a call: every frame of it, her audio paced to its playback, held
while the turn is in doubt, cut when he talks over her, and sent to his robot when he asked for it."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.api.voice_ws import noise
from app.api.voice_ws._config import _ROBOT_CHANNEL, logger
from app.api.voice_ws.device_reader import _send_json
from app.api.voice_ws.listen import _is_listening
from app.api.voice_ws.memory import get_voice_channel, get_voice_identity
from app.api.voice_ws.spoken_turn import _Turn
from app.features import robot_voice

# Her audio out: 24 kHz, 16-bit mono.
_OUT_BYTES_PER_S = 2 * 24000
# How far ahead of the robot's playback her audio may run (its buffer holds about 21 s).
_OUT_AHEAD_MAX_S = 10.0
# With his «reply on the robot» on (`robot_voice`), the robot's socket stays open this long after
# her last words on the call, so her next turn does not wait for it to open again.
_ROBOT_HOLD_S = 60.0
# How long the robot has to open its socket for them before the phone says them instead.
_ROBOT_OPEN_S = 5.0


def _pace_stats() -> Dict[str, Any]:
    """One reply's pacing (`_Playback.paced_send`): how far ahead of the device's playback its audio
    went, the least after its first piece and the most, and how often the device would have
    run out of it, all on the server's own clock of the device's playback."""
    return {"least": None, "most": 0.0, "dry": 0, "n": 0}


def _pace_note(stats: Dict[str, Any], ahead: float, ran_dry: bool) -> None:
    """A piece of the reply, as it leaves, `ahead` seconds before the device plays it."""
    if stats["n"]:   # the first piece of a reply has nothing queued before it
        stats["least"] = ahead if stats["least"] is None else min(stats["least"], ahead)
    stats["most"] = max(stats["most"], ahead)
    stats["dry"] += int(ran_dry)
    stats["n"] += 1


def _pace_line(stats: Dict[str, Any]) -> Optional[str]:
    """The reply's pacing as one log line; None for a reply that sent no audio."""
    if not stats["n"]:
        return None
    least = stats["least"] if stats["least"] is not None else 0.0
    return (f"reply sent ahead of playback: least {least:.2f}s, most {stats['most']:.2f}s, "
            f"ran dry {stats['dry']} times, {stats['n']} pieces")


# Heroku's router closes a connection with <~50 bytes in 55 s (H15); healthy
# voice sessions go quiet that long all the time.
_KEEPALIVE_S = 20.0


class _Playback:
    """Her side of one connection, as the device hears it."""

    def __init__(self, ws, tx, live_state: Dict[str, Any], turn: "_Turn"):
        self.ws, self.tx, self.live_state, self.turn = ws, tx, live_state, turn
        self.loop = asyncio.get_event_loop()
        self.last_send = time.monotonic()
        # The mood her face shows for this reply (robot only), sent again only when it changes.
        self.face = {"mood": ""}
        # This reply's audio: bytes sent and when its first chunk left (her goodbye's length).
        self.turn_audio: Dict[str, Any] = {"n": 0, "first": None}
        # A suspect turn's reply (`noise.suspect`), held until its transcript is known.
        self.held_out: List[bytes] = []
        self.hold: Dict[str, Any] = {"since": None}
        # The board's playback clock (`paced_send`): when its buffer last started, and how many
        # seconds of her audio went since; and when it will have played all of it.
        self.pace: Dict[str, Any] = {"t0": None, "sent": 0.0, "plays_until": 0.0}
        # This reply's pacing, logged with its end (`_pace_line`).
        self.paced = _pace_stats()
        # The robot heard someone over her: the rest of this reply is dropped, never resumed.
        self.drop = {"on": False}
        # His «reply on the robot» on the app's call (`robot_voice`): the robot her audio goes to
        # instead of the phone, and why not when his switch is on and none can (sent to the app).
        self.robot: Dict[str, Any] = {"node": None, "why": robot_voice.OFF, "watch": None}

    async def send_bytes(self, data: bytes) -> None:
        self.last_send = time.monotonic()
        await self.loop.run_in_executor(self.tx, self.ws.send, data)

    async def send_msg(self, obj: Dict[str, Any]) -> None:
        self.last_send = time.monotonic()
        await self.loop.run_in_executor(self.tx, _send_json, self.ws, obj)

    async def keepalive(self) -> None:
        """Send a tiny frame only when the socket has been quiet too long."""
        while True:
            await asyncio.sleep(_KEEPALIVE_S / 2)
            if time.monotonic() - self.last_send >= _KEEPALIVE_S:
                try:
                    await self.send_msg({"type": "ping"})
                except Exception:  # noqa: BLE001 — a dead socket ends the session anyway
                    return

    async def robot_route(self) -> None:
        """Read again where her voice goes: at the call's start, after each of her turns, and
        after his switch changed by talk. The robot's own call already speaks from it."""
        if get_voice_channel() == _ROBOT_CHANNEL or self.live_state.get("robot_silent"):
            return
        try:
            node, why = await self.loop.run_in_executor(None, robot_voice.route, get_voice_identity())
        except PyMongoError as exc:   # her voice stays where it was
            logger.warning("[voice_ws] where her voice goes was not read: %s", exc)
            return
        self.live_state["robot_node"] = node
        if (node, why) == (self.robot["node"], self.robot["why"]):
            return
        if self.robot["node"] and self.robot["node"] != node:
            robot_voice.hold(self.robot["node"], 0)
        self.robot.update(node=node, why=why)
        frame: Dict[str, Any] = {"type": "robot_voice", "on": bool(node)}
        if not node and why != robot_voice.OFF:
            frame["why"] = why
        await self.send_msg(frame)

    async def robot_or_phone(self, node: str) -> None:
        """The robot was asked to open its socket for her words: one that has not within
        `_ROBOT_OPEN_S` is not going to say them. They play on the phone, from the first, and
        so does the rest of the call."""
        deadline = time.monotonic() + _ROBOT_OPEN_S
        while robot_voice.unopened(node):
            if time.monotonic() < deadline:
                await asyncio.sleep(0.25)
                continue
            words = robot_voice.take_back(node)
            logger.warning("[voice_ws] %s never opened its socket: her voice goes to the phone", node)
            self.live_state["robot_silent"], self.live_state["robot_node"] = True, None
            self.robot.update(node=None, why=robot_voice.OFFLINE)
            self.pace["t0"] = time.monotonic()
            self.pace["sent"] = sum(map(len, words)) / _OUT_BYTES_PER_S
            # All handed over before anything newer: the thread they share keeps their order.
            await asyncio.gather(
                self.loop.run_in_executor(self.tx, _send_json, self.ws, {
                    "type": "robot_voice", "on": False, "why": robot_voice.OFFLINE}),
                *(self.loop.run_in_executor(self.tx, self.ws.send, w) for w in words))
            return

    async def paced_send(self, data: bytes) -> None:
        """Her audio to the device at most `_OUT_AHEAD_MAX_S` ahead of its playback: Gemini
        makes it faster than real time, and the robot's buffer holds only about 21 s. With his
        «reply on the robot» on, it goes to the robot's speaker instead (paced there)."""
        if self.drop["on"]:
            return
        if self.robot["node"]:
            robot_voice.push(self.robot["node"], data)
            robot_voice.hold(self.robot["node"], _ROBOT_HOLD_S)
            if robot_voice.unopened(self.robot["node"]) and (
                    self.robot["watch"] is None or self.robot["watch"].done()):
                self.robot["watch"] = asyncio.ensure_future(self.robot_or_phone(self.robot["node"]))
            return
        now = time.monotonic()
        ran_dry = self.pace["t0"] is not None and self.pace["sent"] < now - self.pace["t0"]
        if self.pace["t0"] is None or ran_dry:
            # Its buffer ran dry since: playback starts again with this chunk.
            self.pace["t0"], self.pace["sent"] = now, 0.0
        ahead = self.pace["sent"] - (now - self.pace["t0"])
        if ahead > _OUT_AHEAD_MAX_S:
            await asyncio.sleep(ahead - _OUT_AHEAD_MAX_S)
            if self.drop["on"]:
                return
            ahead = self.pace["sent"] - (time.monotonic() - self.pace["t0"])
        _pace_note(self.paced, max(ahead, 0.0), ran_dry)
        self.pace["sent"] += len(data) / _OUT_BYTES_PER_S
        self.pace["plays_until"] = self.pace["t0"] + self.pace["sent"]
        await self.send_bytes(data)

    def on_barge(self) -> None:
        """The robot's {"type":"barge_in"}: it already silenced her. Nothing more of this reply
        goes out, and the device drops what it holds. With none of a reply out yet there is
        nothing to cut: his turn opening stops Gemini (`_device_to_live`)."""
        if not (self.turn_audio["n"] or self.held_out):
            return
        self.cut_reply()

    def on_talk_over(self) -> None:
        """Our own detector is sure he talks over her. Gemini's «interrupted» stands behind all
        the audio it already made, which is read at the pace it plays, and one that finished the
        reply sends none: so she is cut here, and what the device still holds goes too."""
        if self.drop["on"] or _is_listening(self.live_state):
            return
        if self.turn_audio["n"] or self.held_out:
            self.cut_reply()
        elif self.pace["plays_until"] > time.monotonic():
            self.stop_the_device()

    def cut_reply(self) -> None:
        """Nothing more of this reply is played, and the device drops what it holds."""
        self.drop["on"] = True
        self.held_out.clear()
        self.hold["since"] = None
        self.pace["t0"] = None
        self.live_state["turn_suspect"] = False
        self.face["mood"] = ""
        if self.robot["node"]:
            robot_voice.cut(self.robot["node"])
        self.stop_the_device()

    def stop_the_device(self) -> None:
        self.pace["plays_until"] = 0.0
        task = asyncio.ensure_future(self.send_msg({"type": "interrupted"}))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())

    def holding(self) -> bool:
        return bool(self.live_state.get("turn_suspect"))

    async def let_go(self) -> None:
        """Not an invention after all: send what was held, and stop holding."""
        self.live_state["turn_suspect"] = False
        self.hold["since"] = None
        for data in list(self.held_out):
            await self.paced_send(data)
        if self.held_out:
            self.live_state["her_voice_at"] = time.monotonic()
        self.held_out.clear()

    async def maybe_let_go(self) -> None:
        heard = "".join(self.turn.user_buf)
        if heard.strip() and not noise.could_be_invention(heard):
            await self.let_go()
        elif not heard.strip() and self.hold["since"] is not None \
                and time.monotonic() - self.hold["since"] >= noise.HOLD_MAX_S:
            await self.let_go()
