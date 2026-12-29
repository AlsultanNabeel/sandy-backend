"""The tools the live model calls on a call: run side by side and beside the relay, a sensitive one
gated on his voice, one switch sent once, and each answer told to her, on this connection or the
next."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, List, Optional

from websockets.exceptions import WebSocketException

from app.api.voice_ws import scenes
from app.api.voice_ws._config import TOOL_TIMEOUT_S, _ROBOT_CHANNEL, logger
from app.api.voice_ws.carried import _Carried
from app.api.voice_ws.listen import _is_listening
from app.api.voice_ws.listen_mode import _ListenMode
from app.api.voice_ws.memory import get_voice_channel, get_voice_identity
from app.api.voice_ws.playback import _Playback
from app.api.voice_ws.speaker import _is_sensitive_call, _print_unreadable, _verify_owner
from app.api.voice_ws.spoken_turn import _Turn
from app.api.voice_ws.tools import _dispatch_tool
from app.brain import lang, tool_order
from app.brain.voice import END_CALL, LISTEN_START, LISTEN_STOP
from app.utils import timed

# The calls that switch a device: the same one twice for one request is answered with the
# first's result, never sent again (a learned IR code toggles: on, then off; 20 Dec 2026).
_SWITCH_ONCE = ("device_control", "scene_apply")
# What she is told when a tool gives no answer in time: it may still happen, so no claim.
_TOOL_TIMED_OUT = ("The tool gave no answer in time. Whether it happened is unknown: do not "
                   "say it was done; tell him it is taking too long.")
# «عم أشتغل» كل هالقد والأداة شغّالة: أقل من مهلة السكون بالروبوت (تمن ثواني) بكتير.
_WORKING_EVERY_S = 3.0


async def _keep_saying_working(send_msg, every: float = _WORKING_EVERY_S,
                               frame: Optional[Dict[str, Any]] = None) -> None:
    """Repeat {"type": "working"} (``frame``, with its line) until cancelled (when the tool calls
    return)."""
    while True:
        await asyncio.sleep(every)
        await send_msg(frame or {"type": "working"})


def working_frame(user_id: str, calls: List[Any], language: str) -> Dict[str, Any]:
    """The working frame of a tool round: the scene of a search (`scenes`), and with the live
    lines on (`step_lines`), what she does, in the turn's language; the board ignores both."""
    from app.brain import step_lines
    frame = {"type": "working"}
    scene = scenes.while_working(fc.name for fc in calls)
    if scene:
        frame["scene"] = scene
    if step_lines.offered(user_id):
        with lang.using(language):
            frame["line"] = step_lines.joined([(fc.name, dict(fc.args or {})) for fc in calls])
    return frame


class _ToolRounds:
    """The tool calls of one connection, and what is kept of them for the next."""

    def __init__(self, session, live_state: Dict[str, Any], carried: "_Carried", turn: "_Turn",
                 play: "_Playback", listening: "_ListenMode", gate_on: bool):
        self.session, self.live_state, self.carried = session, live_state, carried
        self.turn, self.play, self.listening = turn, play, listening
        self.gate_on = gate_on
        self.loop = asyncio.get_event_loop()
        self.turn_worked = self.carried.worked
        self.switched = self.carried.switched
        # A tool's own turn may not be her answer: the live model may speak in it («هلا بشغّلها»),
        # end it, and answer the tool's result in the next. `on` while this turn holds a tool call;
        # `said`, what she said in a turn that ended before its tools answered, waiting for them.
        self.tool_turn: Dict[str, Any] = {"on": False, "said": []}
        # Tool rounds running beside the relay, the call ids still out, and those Gemini took back.
        self.tool_rounds = self.carried.rounds
        # This connection is over: an answer still coming goes to the next one (`undelivered`).
        self.over = {"on": False}
        self.inflight: set = set()
        self.cancelled: set = set()
        # What each call that worked answered, by its id, until its round is over.
        self.ran: Dict[str, str] = {}
        # The scene of what this turn's tools did, for its `end_turn`.
        self.scene = ""

    def her_answer(self, said: str) -> "tuple[str, bool]":
        """At a turn's end: what she answered so far, and whether the turn held a tool call. A
        tool's turn keeps what it did for her answer in the next: forgetting it told her «تم»
        there that nothing did it, and she said «لم أتمكن» of a fan that went on (20 Dec
        2026). One that ended before its tools answered is no answer yet: what she said in
        it («هلا بشغّلها», even «تم») waits for their result, checked and kept with it."""
        in_tool_turn, self.tool_turn["on"] = self.tool_turn["on"], False
        if in_tool_turn and self.inflight:
            if said:
                self.tool_turn["said"].append(said)
            return "", True
        if self.tool_turn["said"]:
            before = " ".join(self.tool_turn["said"])
            said = f"{before} {said}".strip()
        return said, in_tool_turn

    def tool_answer(self, fc: Any, output: str) -> Any:
        """A tool call's answer, naming the language he just spoke: without it the live model
        answered «add lemon to the list» in the Arabic of its instructions (29 Oct 2026)."""
        from google.genai import types

        spoken = self.turn.spoken_in("".join(self.turn.user_buf))
        return types.FunctionResponse(id=fc.id, name=fc.name, response={
            "output": output, "answer_in": "English" if spoken == lang.EN else "Arabic"})

    def round_done(self, task: asyncio.Task) -> None:
        self.tool_rounds.discard(task)
        if not task.cancelled() and task.exception() is not None:
            # Gemini's socket closed under the answer: the bridge sees that on its own.
            logger.warning("[voice_ws] tool answer not delivered: %r", task.exception())

    def failed(self, fc: Any) -> Any:
        with lang.using(self.turn.spoken_in("".join(self.turn.user_buf))):
            return self.tool_answer(fc, lang.say("voice_tool_failed", name=fc.name))

    async def one_tool(self, fc: Any, asked: bytes) -> Any:
        """One call's answer to Gemini: run under `TOOL_TIMEOUT_S`, gated when sensitive on the
        voice that `asked` for it, not on whoever talks by now."""
        if fc.name == END_CALL:
            # The session's own: the call closes after the reply this starts.
            self.live_state["end_after_reply"] = True
            self.live_state["end_asked_at"] = time.monotonic()
            return self.tool_answer(fc, self.turn.in_turn_language("voice_end_call"))
        if fc.name == LISTEN_STOP:
            return self.tool_answer(fc, self.listening.listen_stop())
        # V4.4–V4.5: أمر حسّاس + البوابة مفعّلة → تأكّد إنه صوت المالك أولاً.
        if self.gate_on and _is_sensitive_call(fc.name, dict(fc.args or {})):
            verified = await self.loop.run_in_executor(
                None, _verify_owner, asked, get_voice_identity()
            )
            if verified is None:
                relearn = await self.loop.run_in_executor(
                    None, _print_unreadable, get_voice_identity())
                return self.tool_answer(fc, self.turn.in_turn_language(
                    "voice_gate_relearn" if relearn else "voice_gate_not_ready"))
            if not verified:
                return self.tool_answer(fc, self.turn.in_turn_language("voice_gate_refused"))
        if fc.name == LISTEN_START:
            # The session's own: recording others is the account owner's call (gated above).
            return self.tool_answer(fc, await self.listening.listen_start(dict(fc.args or {})))
        if fc.name in _SWITCH_ONCE:
            key = fc.name + json.dumps(dict(fc.args or {}), sort_keys=True, ensure_ascii=False,
                                       default=str)
            first = self.switched.get(key)
            if first is not None:
                # The live model asked for the same switch again (twice in one round, or once
                # more after its answer): what the first did is the answer.
                logger.info("[voice_ws] %s asked again for one request — not sent twice", fc.name)
                return self.tool_answer(fc, (await first).get("reply", ""))
            mine = self.switched[key] = self.loop.create_future()
            try:
                result = await self.run_tool(fc)
            except BaseException:
                result = {"ok": False, "unsure": True, "reply": _TOOL_TIMED_OUT}
                raise
            finally:
                mine.set_result(result)
                if not result.get("ok") and not result.get("unsure"):
                    # Not done: asked again, it is tried again. One that may have been done
                    # (no answer from the robot, some of several) is not: he asks again himself.
                    self.switched.pop(key, None)
        else:
            result = await self.run_tool(fc)
        return self.tool_answer(fc, result.get("reply", ""))

    async def run_tool(self, fc: Any) -> Dict[str, Any]:
        """Run one call under `TOOL_TIMEOUT_S`; one that worked is kept as done this turn."""
        # Bulk changes (more than five rows) hold for `confirm` inside the brain.
        # The identity travels with the tool call.
        try:
            running = self.carried.tools.submit(
                _dispatch_tool, fc.name,
                dict(fc.args or {}), get_voice_identity(), self.carried.turn_id, self.carried.trace,
                self.turn.spoken_in("".join(self.turn.user_buf)),
                "robot" if get_voice_channel() == _ROBOT_CHANNEL else "app", self.carried.browsed,
                " ".join([*self.turn.heard, "".join(self.turn.user_buf)]).strip())
            self.carried.untold.append(running)
            result = await timed.wait_for(asyncio.wrap_future(running), TOOL_TIMEOUT_S)
        except asyncio.TimeoutError:
            logger.warning("[voice_ws] tool %s gave no answer in %.0fs — told her so",
                           fc.name, TOOL_TIMEOUT_S)
            return {"ok": False, "unsure": True, "reply": _TOOL_TIMED_OUT}
        if result.get("ok"):
            # What she reads she did before backs saying it (`honesty.with_past`).
            self.turn_worked.extend([fc.name, *(result.get("did") or [])])
            self.ran[fc.id] = str(result.get("reply") or "")
            self.scene = scenes.of_done(fc.name, dict(fc.args or {})) or self.scene
            if result.get("radio"):
                await self.radio_to_device(result["radio"])
        return result

    async def radio_to_device(self, radio: Dict[str, Any]) -> None:
        """The radio tool's change, to the device of this call (phase six). The robot's call is
        told whether its radio is wanted once the call ends, and a station started from it ends
        the call after her reply; the app's player is handed the change itself."""
        if get_voice_channel() != _ROBOT_CHANNEL:
            await self.play.send_msg({"type": "radio", **radio})
            return
        if radio.get("where") != "robot":
            return
        want = radio.get("action") != "stop"
        await self.play.send_msg({"type": "radio", "want": want})
        if want and radio.get("action") == "play":
            self.live_state["end_after_reply"] = True
            self.live_state["end_asked_at"] = time.monotonic()

    async def tool_round(self, calls: List[Any], asked: bytes) -> None:
        """The calls of one tool_call, side by side but for a read and a change, which keep their
        order (`tool_order`); each answer under its own call's id, except those Gemini cancelled
        meanwhile."""
        # «لحظة، عم دوّر» وقت الأداة: التطبيق بيعرض جملة، والروبوت بيمدّد مهلة السكون
        # عليها. بتتكرّر لحد ما ترجع الأدوات، وإلا أداة أبطأ من تمن ثواني (بحث، صورة)
        # بتسكّر جلسة الروبوت قبل الرد، والأداة بتنحسب وما حدا بيسمع نتيجتها.
        keep_working = None
        # Out while it runs: a word or a noise must not open his turn over it (`_barge_bar_ms`).
        self.live_state["tools_out"] = int(self.live_state.get("tools_out") or 0) + 1
        try:
            frame = working_frame(get_voice_identity(), calls, self.turn.spoken_in("".join(self.turn.user_buf)))
            await self.play.send_msg(frame)
            keep_working = asyncio.ensure_future(_keep_saying_working(self.play.send_msg, frame=frame))
            answers: List[Any] = []
            for batch in tool_order.batches(calls, lambda fc: fc.name):
                answers += await asyncio.gather(*(self.one_tool(fc, asked) for fc in batch),
                                                return_exceptions=True)
        finally:
            self.live_state["tools_out"] = max(0, int(self.live_state.get("tools_out") or 0) - 1)
            if keep_working is not None:
                keep_working.cancel()
            self.inflight.difference_update(fc.id for fc in calls)
        ran = {fc.id: (fc.name, self.ran.pop(fc.id)) for fc in calls if fc.id in self.ran}
        for fc, answer in zip(calls, answers):
            if isinstance(answer, BaseException):
                logger.error("[voice_ws] tool %s failed: %s", fc.name, type(answer).__name__)
        wanted = [self.failed(fc) if isinstance(a, BaseException) else a
                  for fc, a in zip(calls, answers) if fc.id not in self.cancelled]
        # Taken back by Gemini when his turn opened, but done all the same (a task made, a row
        # written): she is told, so she neither says nothing of it nor does it twice.
        unheard = [ran[fc.id] for fc in calls if fc.id in self.cancelled and fc.id in ran]
        self.cancelled.difference_update(fc.id for fc in calls)
        if self.over["on"]:
            await self.undelivered(calls, wanted, unheard)
            return
        if any(fc.name == "settings" for fc in calls):
            # «خلي الروبوت يرد»: her answer to it already comes from where he asked.
            await self.play.robot_route()
        if wanted:
            try:
                await self.session.send_tool_response(function_responses=wanted)
            except (asyncio.TimeoutError, WebSocketException, OSError, RuntimeError) as exc:
                # Gemini's socket closed under the answer: the bridge sees that on its own.
                logger.warning("[voice_ws] tool answer not delivered: %r", exc)
                await self.undelivered(calls, wanted, unheard)
                return
        if unheard:
            logger.info("[voice_ws] %d tool call(s) taken back after they ran: %s",
                        len(unheard), ", ".join(n for n, _ in unheard))
            with lang.using(self.turn.spoken_in("".join(self.turn.user_buf))):
                note = lang.say("voice_ran_unheard", what="; ".join(
                    f"{name}: {out}" if out else name for name, out in unheard))
            await self.turn.tell(note, False, "a taken-back tool's result")

    async def undelivered(self, calls: List[Any], wanted: List[Any], unheard: List[Any]) -> None:
        """This round's answers, for the connection that comes after this one: the session it
        takes up is from before the calls, so she knows nothing of them."""
        self.carried.undelivered += [(a.name, str(a.response.get("output") or "")) for a in wanted
                                     if a.name not in (END_CALL, LISTEN_START, LISTEN_STOP)] + unheard
        if self.carried.on_undelivered is not None:
            await self.carried.on_undelivered()

    async def tell_undelivered(self) -> None:
        """What his request before the drop came to, told to her as the line is back: she
        answers him with it and does none of it twice."""
        if not self.carried.undelivered or self.tool_rounds - {asyncio.current_task()}:
            return                   # the last round still out tells it all
        ran, self.carried.undelivered = self.carried.undelivered, []
        logger.info("[voice_ws] %d tool answer(s) from before the drop told to her: %s",
                    len(ran), ", ".join(n for n, _ in ran))
        said = " ".join(self.turn.heard)
        with lang.using(self.turn.spoken_in(said)):
            note = lang.say("voice_ran_before_drop", said=said or "—", what="; ".join(
                f"{name}: {out}" if out else name for name, out in ran))
        # Over him, or in listening mode, it waits for her next turn.
        if not await self.turn.tell(note, not self.turn.user_buf and not _is_listening(self.live_state),
                                    "what ran before the drop"):
            self.carried.undelivered = ran + self.carried.undelivered
