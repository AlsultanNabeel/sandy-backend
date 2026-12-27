"""The steps of one turn: model -> tool calls -> results -> model, until text, at most MAX_STEPS."""

from __future__ import annotations

import contextvars
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from app.brain import (confirm, honesty, lang, model, quick_answer, refusals, step_lines, tool_groups, tool_order,
                       tools)
from app.brain.ctx import TurnCtx
from app.brain.loop_held import hold, settled_outcome
from app.utils import turn_timing

logger = logging.getLogger(__name__)

MAX_STEPS = 6
# What runs first in a step whatever order the model wrote it in: a table made, then a table's
# fields changed, then the rest (a page that shows them).
_FIRST = {"table_create": 0, "table_change": 1}
# Slow tools that touch nothing another call reads: several in one step run side by side.
# Not `image`: a turn draws one, and two at once could both find none drawn yet.
SIDE_BY_SIDE = frozenset({"web_search", "weather", "recall", "summarize", "device_state", "table_query"})
# Tools that only look something up and take a while. When the first step calls only these and
# the model wrote a line with them (`prompt_rules.LOOKUP_LINE_RULE`), that line has already streamed:
# it stays on top of the answer instead of being wiped when the second call starts, so his
# first words come before the tool and the second call, not after. Never before a change: a
# line said ahead of an add or a delete would be a promise the tool may not keep.
LOOKUP_TOOLS = SIDE_BY_SIDE | {"page_read", "person_recall", "service_read", "self_state"}


def _for_model(result: Dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)


def _assistant_msg(reply: model.Reply) -> Dict[str, Any]:
    msg = {"role": "assistant", "content": reply.text or None, "tool_calls": [
        {"id": c.id, "type": "function",
         "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
        for c in reply.tool_calls]}
    if reply.items:
        # The Responses API's own answer, sealed reasoning included (`brain/responses.py`).
        msg["_items"] = reply.items
    return msg


# What the model reads for a held call: the system asks, the model goes on with the rest.
HELD_NOTE = ("مستنّي تأكيده؛ النظام بيسأله بآخر الرد. ما تسأليه انتِ، وما تحكي إنه انعمل، "
             "وما تعيدي هالأداة، وكمّلي باقي طلبه إذا في.")
# What the model reads when its whole answer was a promise («خليني أشوف») with no tool called.
PROMISE_NOTE = ("[حكيتي إنك رح تشوفي أو تعملي وما ناديتي أداة، والدور بيخلص هون. نادي الأداة هلأ، أو "
                "جاوبي جواب كامل بلا وعد. You promised and called no tool: call it now, or answer "
                "in full. Reply in his language.]")


def run_loop(messages: List[Dict[str, Any]], ctx: TurnCtx,
             complete: Callable, stopped: Callable[[], bool] = lambda: False,
             single: bool = False) -> Dict[str, Any]:
    """{"text", "pending", "tools"} after at most MAX_STEPS model calls. Once the app
    stops the reply (`stopped`), no further tool or model call runs.

    A bulk change that waits for a yes does not end the turn: the rest of the request still
    runs, every held action joins one question, and the reply is the model's answer (or,
    with none, what the tools did) plus that question, which is ours, never the model's."""
    hooks = model.stream_hooks()
    on_text = None
    if hooks:
        hooks[0]()
        on_text = hooks[1]
    # The line the first step streamed ahead of its lookups, kept above the answer (`LOOKUP_TOOLS`).
    said = ""
    nudged = False
    used: List[str] = []
    replies: List[str] = []
    told: List[Dict[str, Any]] = []
    held: Optional[Dict[str, Any]] = None
    with turn_timing.step("tools_spec"):
        # The core, what his message points at, and `more_tools` for the rest (`tool_groups`).
        turn = tool_groups.Turn(tools.openai_tools(ctx.user_id), ctx.message,
                                thread_id=ctx.thread_id, with_image=ctx.with_image)
    # The groups this turn used stay sent in the conversation's next turns, however it ends.
    try:
        on_step = model.step_hook()
        lines = step_lines.offered(ctx.user_id)
        for step in range(MAX_STEPS):
            if step and stopped():
                return {"text": "\n".join(replies), "pending": None, "tools": used, "stopped": True}
            # Once something is held the reply is ours, so nothing of the model's is streamed.
            shown = None if held or on_text is None else _after(said, on_text)
            with turn_timing.step("model"):
                reply = refusals.step(complete, messages, turn.specs, shown, first=not step)
            if reply is None:
                if held is not None:
                    return settled_outcome(replies, held, used)
                if replies or any(name not in LOOKUP_TOOLS for name in ctx.worked):
                    # Part of it is done: he hears what, never a bare error he would answer by
                    # asking for all of it again. Not an error either, or a resend would run it twice.
                    return {"text": "\n".join([*replies, lang.say("after_writes")]), "pending": None,
                            "tools": used}
                return {"text": lang.say("no_answer_now"), "pending": None, "tools": used, "error": True}
            if not reply.tool_calls:
                if held is None and not nudged and honesty.promises(reply.text, ctx.worked):
                    nudged = True
                    messages += [{"role": "assistant", "content": reply.text},
                                 {"role": "system", "content": PROMISE_NOTE}]
                    continue
                if held is not None:
                    # The model's answer to the rest of the line stays (it has the tools'
                    # results), then the question; its own words replace the tools' replies. What
                    # it says of the held step itself («…ناطرة موافقتك») goes: the question says it
                    # once.
                    said = confirm.unasked(reply.text or "")
                    return settled_outcome([said] if said else replies, held, used)
                # On a yes that carries his request on (`_carry_note`), nothing left is no reply.
                quiet = ctx.artifacts.get("carried")
                text = reply.text or ("" if quiet else lang.say("gave_up"))
                if reply.cut and reply.text:
                    text = f"{text}\n\n{lang.say('reply_cut')}"
                return {"text": _joined_line(said, text), "pending": None, "tools": used, "alone": bool(reply.refused)}
            if not step and on_text is not None and reply.text and \
                    all(c.name in LOOKUP_TOOLS for c in reply.tool_calls):
                said = reply.text
            messages.append(_assistant_msg(reply))
            # A table made in this step comes before what checks it (its alert) or shows it (a page),
            # and a table's new field before the page that shows it, whatever the order the model
            # wrote them in.
            in_order = sorted(reply.tool_calls, key=lambda c: _FIRST.get(c.name, len(_FIRST)))
            starts = {batch[0].id: batch for batch in tool_order.batches(in_order, lambda c: c.name)}
            early: Dict[str, Dict[str, Any]] = {}
            answered = True
            for call in in_order:
                if stopped():
                    return {"text": "\n".join(replies), "pending": None, "tools": used, "stopped": True}
                slow = [c for c in starts.get(call.id, ()) if c.name in SIDE_BY_SIDE]
                if len(slow) >= 2:
                    if on_step and lines:
                        # Run side by side, said in one line before they run.
                        on_step(slow[0].name, step_lines.joined([(c.name, c.args) for c in slow]))
                    with turn_timing.step("tools"):
                        early.update(_run_side_by_side(slow, ctx))
                used.append(call.name)
                if on_step and not lines:
                    on_step(call.name)
                elif on_step and call.id not in early:
                    on_step(call.name, step_lines.line(call.name, call.args))
                result = early.get(call.id)
                if call.name == tool_groups.MORE:
                    result = turn.load(call.args.get("group"))
                elif not result:
                    with turn_timing.step("tools"):
                        result = tools.execute(call.name, call.args, ctx)
                answered &= quick_answer.stands(call.name, call.args, result, single)
                held, waiting = hold(held, call.name, call.args, result)
                if waiting:
                    result = {"ok": False, "held": True, "note": HELD_NOTE}
                else:
                    told.append(result)
                    replies = honesty.standing(told)
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "content": _for_model(result)})
            if held is None and answered and set(used) <= quick_answer.NAMES:
                # Two of the same kind (two jobs, two lamps) say the same sentence: once is enough.
                return {"text": "\n".join(dict.fromkeys(replies)), "pending": None, "tools": used, "quick": True}
            if on_step and lines:
                on_step(step_lines.THINK, step_lines.line(step_lines.THINK))
        logger.warning("[brain] step cap (%d) reached; tools=%s", MAX_STEPS, used)
        return settled_outcome(replies, held, used)
    finally:
        turn.used(used)


def _after(said: str, on_text: Callable[[str], None]) -> Callable[[str], None]:
    """``on_text`` with the line already shown kept on top: the stream is cumulative, and a
    second call's first piece would otherwise replace it on the screen."""
    if not said:
        return on_text
    return lambda text: on_text(_joined_line(said, text))


def _joined_line(said: str, text: str) -> str:
    return f"{said}\n\n{text}" if said and text else (text or said)


def _run_side_by_side(slow, ctx: TurnCtx) -> Dict[str, Dict[str, Any]]:
    """{call id: result} for slow calls that wait for nothing of one another, run at once. Each
    thread gets the turn's context (tenant, undo journal)."""
    with ThreadPoolExecutor(max_workers=len(slow)) as pool:
        futures = {c.id: pool.submit(contextvars.copy_context().run,
                                     tools.execute, c.name, c.args, ctx) for c in slow}
    return {cid: f.result() for cid, f in futures.items()}
