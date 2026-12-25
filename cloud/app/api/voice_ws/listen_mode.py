"""Listening mode inside the call: its start on his word, its clocks, and every way out of it. What
is heard meanwhile, and its transcript, are `listen.Listening`."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

from websockets.exceptions import WebSocketException

from app.api.metering import listen_seconds_left
from app.api.voice_ws import listen
from app.api.voice_ws._config import _ROBOT_CHANNEL, logger
from app.api.voice_ws.device_reader import _DeviceReader
from app.api.voice_ws.memory import get_voice_channel, get_voice_identity
from app.api.voice_ws.playback import _Playback
from app.api.voice_ws.spoken_turn import _Turn
from app.brain import lang
from app.brain.voice import LISTEN_START

# How often listening mode's clocks are read (`_ListenMode.listen_loop`).
_LISTEN_TICK_S = 0.25


class _ListenMode:
    """Listening mode's start, clocks and end, for one connection."""

    def __init__(self, session, live_state: Dict[str, Any], turn: "_Turn", play: "_Playback",
                 reader: Optional["_DeviceReader"]):
        self.session, self.live_state, self.reader = session, live_state, reader
        self.turn, self.play = turn, play
        self.loop = asyncio.get_event_loop()

    async def begin_listening(self, lis: "listen.Listening") -> None:
        lis.begin(time.monotonic())
        await self.play.send_msg({"type": "mode", "mode": "listen"})
        logger.info("[voice_ws] listening mode on (session %s)", lis.listen_id)

    def leave_window(self, lis: "listen.Listening") -> float:
        """The window's seconds, kept on the call; the call's own clocks moved on by them, or
        its deadline would have passed and its last understood turn be an hour old."""
        now = time.monotonic()
        took = lis.close_window(now)
        self.live_state["listened_s"] = float(self.live_state.get("listened_s") or 0.0) + took
        self.live_state["call_deadline"] = float(self.live_state["call_deadline"]) + took
        self.live_state["understood_at"] = now
        return took

    async def stop_listening(self, lis: "listen.Listening", why: str, *, more: bool = False) -> None:
        """Out of listening: the last batches written, the session ended, talk again, and the
        live model told to ask him what to keep (after two hours: whether to go on)."""
        lis.leaving = (why, more, self.leave_window(lis))
        lis.phase = listen.ASKING_MORE if more else listen.ASKED
        await self.finish_leaving(lis)

    async def finish_leaving(self, lis: "listen.Listening") -> None:
        """What is left once the window closed (`Listening.leaving`), from its start: writing the
        last words takes seconds, and Gemini's connection may go meanwhile."""
        from google.genai import types

        why, more, took = lis.leaving
        await lis.drain()
        await self.loop.run_in_executor(None, lis.end_in_store, took)
        await self.play.send_msg({"type": "mode", "mode": "talk"})
        self.live_state["listen_last"] = lis
        lis.leaving = None
        if not more:
            self.live_state["listen"] = None
            self.live_state.setdefault("listen_ended", []).append(lis)
            lis.finish_trace(why)
        key = ("voice_listen_more" if more else
               "voice_listen_ask" if lis.heard_any else "voice_listen_ask_empty")
        with lang.using(self.live_state.get("lang") or lis.language):
            text = lang.say(key, minutes=lang.number(max(1, round(lis.listened_s / 60))))
        logger.info("[voice_ws] listening mode off (%s, session %s)", why, lis.listen_id)
        try:
            # The one text that reaches her about it, and only once she is out of it.
            await self.session.send_client_content(
                turns=[types.Content(role="user", parts=[types.Part(text=text)])],
                turn_complete=True)
        except (asyncio.TimeoutError, WebSocketException, OSError, RuntimeError) as exc:
            # Gemini's socket closing under it: the bridge sees that on its own.
            logger.warning("[voice_ws] listening mode's question not sent: %s", exc)

    async def listen_idle(self, lis: "listen.Listening") -> None:
        """Ten minutes with nothing said: a soft cue, the note kept, the call closed."""
        from app.utils.thread_pool import submit_background
        await self.play.send_msg({"type": "listen_cue"})
        await asyncio.sleep(listen.CUE_S)
        took = self.leave_window(lis)
        await lis.drain()
        lis.finish_trace("listen_idle")
        self.live_state["listen"] = None
        submit_background(lis.finish, took, _label="listen-finish")
        self.live_state["ended"] = "listen_idle"

    async def listen_loop(self) -> None:
        """Listening mode's clocks: a batch sent after a gap, and every way out of it."""
        while True:
            await asyncio.sleep(_LISTEN_TICK_S)
            lis = self.live_state.get("listen")
            if lis is None or self.live_state.get("ended"):
                continue
            if lis.leaving is not None:
                await self.finish_leaving(lis)
                continue
            now = time.monotonic()
            if lis.phase == listen.ARMING:
                if now - lis.armed_at >= listen.ARM_MAX_S:
                    await self.begin_listening(lis)
                continue
            if not lis.listening:
                continue
            lis.tick(now)
            end_at = getattr(self.reader, "listen_end_at", None)
            if end_at is not None and end_at > lis.started_at:
                await self.stop_listening(lis, self.reader.listen_end_by or "button")
            elif lis.exit_by:
                await self.stop_listening(lis, lis.exit_by)
            elif now - lis.heard_at >= listen.IDLE_S:
                await self.listen_idle(lis)
                return
            elif now >= lis.window_until:
                await self.stop_listening(lis, "daily_cap" if lis.capped else "window",
                                          more=not lis.capped)

    def open_session(self, who: str, channel: str, language: str) -> str:
        from app.features import listen_store
        from app.utils.user_profiles import active_user_profile_context, as_user
        with active_user_profile_context(as_user(who)):
            return listen_store.open_session(channel, language)

    def consent_told(self, who: str) -> bool:
        """She reminds him, the first time only, that the others should know she listens."""
        from app.features import users_store
        if users_store.listen_consent_told(who):
            return True
        users_store.mark_listen_consent(who)
        return False

    async def listen_start(self, args: Dict[str, Any]) -> str:
        """`listen_start`: a session opens (or the last one goes on), and listening begins after
        the word her answer asks for."""
        who = get_voice_identity()
        said = await self.turn.his_words()
        spoken = self.turn.spoken_in(said)
        with lang.using(spoken):
            if not self.live_state.get("listen_ok"):
                return lang.say("voice_tool_failed", name=LISTEN_START)
            cur = self.live_state.get("listen")
            if cur is not None and cur.phase in (listen.ARMING, listen.LISTENING):
                return lang.say("voice_listen_start")
            go_on = bool(args.get("continue")) and cur is not None and cur.phase == listen.ASKING_MORE
            if not listen.asks_to_listen(said, go_on=go_on):
                # Only his own words open it: never her own call after «done», nor a task he asked.
                logger.info("[voice_ws] listen_start refused: his words (%d chars) do not ask for it",
                            len(said))
                return lang.say("voice_listen_not_asked")
            left = await self.loop.run_in_executor(None, listen_seconds_left, who)
            if left <= 0:
                return lang.say("listen_daily_cap")
            now = time.monotonic()
            last = self.live_state.get("listen_last")
            if args.get("continue") and last is not None \
                    and await self.loop.run_in_executor(None, last.reopen_in_store):
                lis = last
                lis.rearm(now, left)
                ended = self.live_state.get("listen_ended") or []
                if lis in ended:
                    ended.remove(lis)
            else:
                if cur is not None:
                    # Asked whether to go on, and a new one was asked for instead.
                    cur.phase = listen.ASKED
                    self.live_state.setdefault("listen_ended", []).append(cur)
                    cur.finish_trace("replaced")
                sid = await self.loop.run_in_executor(
                    None, self.open_session, who,
                    "robot" if get_voice_channel() == _ROBOT_CHANNEL else "app", spoken)
                if not sid:
                    return lang.say("voice_tool_failed", name=LISTEN_START)
                lis = listen.Listening(who, sid, spoken, now=now, allowed_s=left)
            self.live_state["listen"] = lis
            told = await self.loop.run_in_executor(None, self.consent_told, who)
            return lang.say("voice_listen_start" if told else "voice_listen_start_first")

    def listen_stop(self) -> str:
        """`listen_stop`: «no» to going on after two hours."""
        lis = self.live_state.get("listen")
        with lang.using(self.turn.spoken_in("".join(self.turn.user_buf))):
            if lis is None or lis.phase != listen.ASKING_MORE:
                return lang.say("voice_listen_not_now")
            lis.phase = listen.ASKED
            self.live_state["listen"] = None
            self.live_state.setdefault("listen_ended", []).append(lis)
            lis.finish_trace("stopped")
            return lang.say("voice_listen_stopped")
