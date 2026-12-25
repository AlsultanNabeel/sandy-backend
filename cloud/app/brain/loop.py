"""One chat turn: model -> tool calls -> results -> model, until text.

A held action is resolved first, then the fast path, then at most MAX_STEPS
model calls. `run_turn` returns what the chat routes read: the reply, the pending
to store for the next turn, and any image a tool made.
"""

from __future__ import annotations

import base64
import contextvars
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from pymongo.errors import PyMongoError

from app import notify
from app.blocks import _base as blocks_base
from app.blocks import changes, events
from app.utils.ltm_crypto import decrypt_field
from app.brain import (confirm, context, future, honesty, lang, language_guard, model, parts, quick_answer, router,
                       step_lines, stm, stops, tool_groups, tools, tools_browser,
                       tools_skills)
from app.brain.fast_path import try_fast_route
from app.brain.ctx import TurnCtx
from app.features import day_brief, jobs, trace_store
from app.utils.tenant_version import turn_scope
from app.utils import turn_timing
from app.utils.thread_pool import at_once

logger = logging.getLogger(__name__)

MAX_STEPS = 6
# What runs first in a step whatever order the model wrote it in: a table made, then a table's
# fields changed, then the rest (a page that shows them).
_FIRST = {"table_create": 0, "table_change": 1}
# Slow tools that touch nothing another call reads: several in one step run side by side.
# Not `image`: a turn draws one, and two at once could both find none drawn yet.
SIDE_BY_SIDE = frozenset({"web_search", "weather", "recall", "summarize", "device_state", "table_query"})
# Tools that only look something up and take a while. When the first step calls only these and
# the model wrote a line with them (`context.LOOKUP_LINE_RULE`), that line has already streamed:
# it stays on top of the answer instead of being wiped when the second call starts, so his
# first words come before the tool and the second call, not after. Never before a change: a
# line said ahead of an add or a delete would be a promise the tool may not keep.
LOOKUP_TOOLS = SIDE_BY_SIDE | {"page_read", "person_recall"}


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


# A turn's model steps share this long. With a slow tool after the last of them it stays under the
# send ledger's own limit (`conversations_api._TURN_STALE_S`), past which a resend runs it again.
TURN_S = 90
# What the model is told when his message is answered without what came before it (`_past_a_filter`).
UNSEEN_NOTES = {
    model.SELF_HARM: "[اللي قبل هالرسالة من المحادثة مش ظاهر إلك، وكان فيه كلام بيدل إنه يمكن مش بخير. "
                     "جاوبيه على رسالته بلطف، واسأليه بجملة وحدة كيف حاسس هلّق. ما تحكيله إنه في إشي مش ظاهر.]",
    model.OTHER: "[اللي قبل هالرسالة من المحادثة مش ظاهر إلك. جاوبي على رسالته، وإذا ناقصك إشي منه اسأليه.]",
}


def _run_loop(messages: List[Dict[str, Any]], ctx: TurnCtx,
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
                reply = complete(messages, turn.specs, on_text=shown)
            if reply is not None and reply.refused:
                reply, refused = _past_a_filter(messages, turn.specs, complete, shown, reply.refused)
                if refused and not (step or held or replies):
                    return {"text": lang.say("care" if refused == model.SELF_HARM else "not_taken"),
                            "pending": None, "tools": used, "alone": True}
            if reply is None:
                if held is not None:
                    return _settled(replies, held, used)
                if replies or any(name not in LOOKUP_TOOLS for name in ctx.worked):
                    # Part of it is done: he hears what, never a bare error he would answer by
                    # asking for all of it again. Not an error either, or a resend would run it twice.
                    return {"text": "\n".join([*replies, lang.say("after_writes")]), "pending": None,
                            "tools": used}
                return {"text": lang.say("error"), "pending": None, "tools": used, "error": True}
            if not reply.tool_calls:
                if held is None and not nudged and honesty.promises(reply.text):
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
                    return _settled([said] if said else replies, held, used)
                # On a yes that carries his request on (`_carry_note`), nothing left is no reply.
                quiet = ctx.artifacts.get("carried")
                text = reply.text or ("" if quiet else lang.say("gave_up"))
                if reply.cut and reply.text:
                    text = f"{text}\n\n{lang.say('reply_cut')}"
                return {"text": _joined_line(said, text), "pending": None, "tools": used}
            if not step and on_text is not None and reply.text and \
                    all(c.name in LOOKUP_TOOLS for c in reply.tool_calls):
                said = reply.text
            messages.append(_assistant_msg(reply))
            slow = [c for c in reply.tool_calls if c.name in SIDE_BY_SIDE]
            if on_step and lines and len(slow) >= 2:
                # Run side by side, said in one line before they run.
                on_step(slow[0].name, step_lines.joined([(c.name, c.args) for c in slow]))
            with turn_timing.step("tools"):
                early = _run_side_by_side(reply.tool_calls, ctx)
            # A table made in this step comes before what checks it (its alert) or shows it (a page),
            # and a table's new field before the page that shows it, whatever the order the model
            # wrote them in.
            answered = True
            for call in sorted(reply.tool_calls, key=lambda c: _FIRST.get(c.name, len(_FIRST))):
                if stopped():
                    return {"text": "\n".join(replies), "pending": None, "tools": used, "stopped": True}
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
                held, waiting = _hold(held, call.name, call.args, result)
                if waiting:
                    result = {"ok": False, "held": True, "note": HELD_NOTE}
                elif result.get("reply"):
                    replies.append(result["reply"])
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "content": _for_model(result)})
            if held is None and answered and set(used) <= quick_answer.NAMES:
                return {"text": "\n".join(replies), "pending": None, "tools": used, "quick": True}
            if on_step and lines:
                on_step(step_lines.THINK, step_lines.line(step_lines.THINK))
        logger.warning("[brain] step cap (%d) reached; tools=%s", MAX_STEPS, used)
        return _settled(replies, held, used)
    finally:
        turn.used(used)


def _past_a_filter(messages: List[Dict[str, Any]], specs: List[Dict[str, Any]], complete: Callable,
                   on_text: Optional[Callable[[str], None]], why: str):
    """(reply, "") when his message is answered without the conversation before it, else (None,
    why). A filter reads the whole prompt: one hard line in it would refuse every message after
    it, for as long as the conversation keeps it."""
    before = messages[1:-2]
    if not before or any(m["role"] not in ("user", "assistant") for m in before):
        return None, why
    reply = complete([messages[0], messages[-2], {"role": "system", "content": UNSEEN_NOTES[why]},
                      messages[-1]], specs, on_text=on_text)
    if reply is None or reply.refused:
        return None, why if reply is None else reply.refused
    return reply, ""


def _after(said: str, on_text: Callable[[str], None]) -> Callable[[str], None]:
    """``on_text`` with the line already shown kept on top: the stream is cumulative, and a
    second call's first piece would otherwise replace it on the screen."""
    if not said:
        return on_text
    return lambda text: on_text(_joined_line(said, text))


def _joined_line(said: str, text: str) -> str:
    return f"{said}\n\n{text}" if said and text else (text or said)


def _run_side_by_side(calls, ctx: TurnCtx) -> Dict[str, Dict[str, Any]]:
    """{call id: result} for this step's slow independent calls, run at once when there
    are two or more; every other call runs in order as usual. Each thread gets the turn's
    context (tenant, undo journal)."""
    slow = [c for c in calls if c.name in SIDE_BY_SIDE]
    if len(slow) < 2:
        return {}
    with ThreadPoolExecutor(max_workers=len(slow)) as pool:
        futures = {c.id: pool.submit(contextvars.copy_context().run,
                                     tools.execute, c.name, c.args, ctx) for c in slow}
    return {cid: f.result() for cid, f in futures.items()}


def _hold(held: Optional[Dict[str, Any]], name: str, args: Dict[str, Any],
          result: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], bool]:
    """(the turn's pending, whether this call joined it). Every action waiting for a yes
    joins one question; a «which one?» waits behind what is already asked."""
    if result.get("needs_confirmation") or result.get("needs_choice"):
        return confirm.add(held, name, args, result), True
    return held, False


def _done(outcome: Dict[str, Any]) -> str:
    """The outcome's text without its question."""
    return outcome["done"] if outcome.get("pending") is not None else outcome["text"]


def _asked_first(waiting: Optional[Dict[str, Any]], first: str,
                 outcome: Dict[str, Any]) -> Dict[str, Any]:
    """``outcome`` after ``first`` (what the answer already did), with ``waiting`` (what
    the earlier question still waits for) asked first: the reply's own hold, if any, waits
    behind it and is asked once it is answered."""
    if waiting is None:
        return {**outcome, "text": "\n".join(t for t in (first, outcome["text"]) if t)}
    text = "\n".join(t for t in (first, _done(outcome), confirm.ask(waiting)) if t)
    return {**outcome, "text": text, "pending": confirm.then(waiting, outcome["pending"])}


def _settled(replies: List[str], held: Optional[Dict[str, Any]],
             used: List[str]) -> Dict[str, Any]:
    """What was done, then the question when something waits for the user. `done` is
    the first part alone."""
    done = "\n".join(replies)
    if held is None:
        return {"text": done or lang.say("gave_up"), "pending": None, "tools": used, "done": done}
    return {"text": "\n".join([*replies, confirm.ask(held)]), "pending": held, "tools": used,
            "done": done}


def _rest_note(settled: str) -> str:
    return (f"[جوابه على السؤال انحسب: {settled}. نفّذي بس الباقي من رسالته، وما تعيدي "
            "هالإشي ولا تحكي عنه.]")


def _taken(pending: Dict[str, Any], ctx: TurnCtx) -> bool:
    """Whether this turn may run what ``pending`` holds: one answer runs it, whoever sends two."""
    return ctx.claim is None or ctx.claim(str(pending.get("nonce") or ""))


def _resolve_choice(pending: Dict[str, Any], message: str,
                    ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    """The turn's outcome when the message picks from «which one?», else None. The pick is
    read from the opening only; a request after it («التانية وضيفي خبز») goes to the model."""
    said, rest = confirm.read(message)
    if said == "no":
        outcome = {"text": lang.say("cancelled"), "pending": None, "tools": []}
        if rest:
            outcome["rest"] = _rest_note("قال لأ على «أي وحدة؟»، فما انعمل")
        return outcome
    ids, rest = confirm.pick(message, pending.get("candidates") or [])
    if ids is None:
        return None
    if not _taken(pending, ctx):
        return {"text": lang.say("already_answered"), "pending": None, "tools": []}
    name, args = confirm.picked_call(pending, ids)
    # The chosen rows are one call: more than five of them is a bulk change and asks.
    result = tools.execute(name, args, ctx)
    held, waiting = _hold(None, name, args, result)
    outcome = _settled([] if waiting or not result.get("reply") else [result["reply"]], held, [name])
    if rest:
        outcome["rest"] = _rest_note(f"اختار، والنتيجة: {outcome['text']}")
    return outcome


def _resolve_pending(pending: Dict[str, Any], message: str,
                     ctx: TurnCtx, answer: str = "") -> Optional[Dict[str, Any]]:
    """The turn's outcome when the message answers a held action, else None. When a new
    request follows the answer («اه وضيفي خبز»), `rest` tells the model what the answer
    already settled, and the model does the rest."""
    if pending.get("action") == confirm.CHOOSE and not answer:
        return _resolve_choice(pending, message, ctx)
    said, rest = (answer, False) if answer in ("yes", "no") else confirm.read(message, pending)
    if said == "other":
        return None
    summary = pending.get("summary", "")
    used = [s.get("tool", "") for s in pending.get("steps") or []]
    if said == "no":
        confirm.refused(pending, message)
    if said in ("no", "drop"):
        confirm.let_go(pending)
    if said == "no":
        outcome = {"text": lang.say("cancelled"), "pending": None, "tools": []}
        settled = f"قال لأ على «{summary}»، فما انعمل"
    elif said == "drop":
        # A new request instead of an answer: the hold goes, and the user is told so.
        outcome = {"text": confirm.dropped(summary), "pending": None, "tools": [],
                   "dropped": True}
        settled = f"ما جاوب على «{summary}» وطلب إشي تاني، فانلغى وما انعمل"
    elif not _taken(pending, ctx):
        # His yes sent twice, or pressed on the hub too: the first one runs it.
        outcome = {"text": lang.say("already_answered"), "pending": None, "tools": []}
        settled = f"جوابه على «{summary}» وصل قبل، وعم يتنفّذ"
    else:
        result = confirm.run_held(pending, ctx)
        opened = result.get("opened")
        text = result.get("reply") or ("" if opened else lang.say("done") if result.get("ok")
                                       else lang.say("gave_up"))
        outcome = {"text": text, "pending": None, "tools": used}
        settled = f"قال اه على «{summary}»" + (f"، والنتيجة: {text}" if text else "")
        if opened:
            # A skill opened on his yes: its steps go back to the model, and the turn goes on.
            outcome["rest"] = _opened_note(opened) + ("\n\n" + _rest_note(settled) if rest else "")
            return outcome
        request = str(pending.get("request") or "")
        if quick_answer.more_asked(request) and not rest and not any(t in _ENDS_ON_YES for t in used):
            # The request it was asked in goes on: what waited on this step is done now.
            ctx.artifacts["carried"] = True
            outcome["rest"] = _carry_note(settled, request)
            return outcome
    if rest:
        outcome["rest"] = _rest_note(settled)
    return outcome


# Held steps whose yes ends what was asked: a form sent (its own job goes on) and an offer.
_ENDS_ON_YES = ("page_fill", "suggestion_accept")


def _carry_note(settled: str, request: str) -> str:
    """His yes to a step his request waited on: the model goes on with the rest of that request
    (8 Dec 2026: «add the option, and add today's row» lost the row after «اه»)."""
    return (f"[{settled}. طلبه لما انسأل كان: «{request}». إذا ضل منه إشي ما انعمل لأنه كان ناطر "
            "هالخطوة، اعمليه هلّق. ما تعيدي هالخطوة ولا اللي انعمل قبل، وما تحكي عنها. إذا ما ضل "
            "إشي، ردّك فاضي.]")


def _opened_note(opened: List[Dict[str, Any]]) -> str:
    return ("[قال اه، فانفتحت المهارة بلا الخطوات الممنوعة. هي مفتوحة هون، ما تفتحيها كمان مرة: "
            "كمّلي هلّق طلبه اللي قبل السؤال فيها، وما تعملي أي خطوة معلّمة skipped.]\n"
            + "\n".join(json.dumps(o, ensure_ascii=False, default=str) for o in opened))


def _fast(message: str, ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    fc = try_fast_route(message)
    if fc is None:
        return None
    result = tools.execute(fc["name"], fc.get("args") or {}, ctx)
    return {"text": result.get("reply") or lang.say("gave_up"), "pending": None,
            "tools": [fc["name"]], "fast": True}


def run_turn(message: str, user_id: str, chat_id: str, *,
             pending_state: Optional[Dict[str, Any]] = None,
             conversation_id: Optional[str] = None,
             attachments: Optional[List[Dict[str, Any]]] = None,
             complete: Optional[Callable] = None, client_msg_id: str = "",
             answer: str = "", history: Optional[List[Dict[str, Any]]] = None,
             deferred: bool = False, claim: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """One turn. ``answer`` (yes | no) is his answer to the held question given from the hub's
    button, taken as it is, never read from the words (`features/hub.answer`). ``history`` is
    what the prompt sees of the conversation (`stm.history`'s second part) when the caller
    read it already, side by side with the held confirmation. ``claim`` takes the held question
    by its nonce before a yes runs it, False when another turn already did (`pending.claim`); the
    hub claims it itself.

    With ``deferred`` the turn's last writes are not made here but handed back as
    ``state["writes"]`` (`Writes`), for a caller that answers between them."""
    trace = trace_store.Trace(user_id, "chat",
                              thread_id=str(conversation_id or chat_id))
    state = None
    turn_timing.label(trace.id)
    with turn_scope(), trace_store.using(trace), lang.using(lang.of(message)), \
            lang.naming(), events.using_source("chat"):
        try:
            state = _run_turn(message, user_id, chat_id, pending_state=pending_state,
                              conversation_id=conversation_id, attachments=attachments or [],
                              complete=complete or router.for_user(user_id, "" if attachments else message),
                              client_msg_id=client_msg_id, history=history,
                              turn_id=trace.id, answer=answer, claim=claim)
        finally:
            if state is None:
                # The turn raised: it is kept as one that broke, and the error goes on up.
                trace.finish(request=message, routed_by="brain", error="turn raised")
    kept = _in_this_context(lambda: trace.finish(
        request=message, reply=state["final_response"], routed_by=state["routed_by"],
        error=state["error"]))
    if deferred:
        state["writes"] = state["writes"]._replace(trace=kept)
    else:
        writes = state.pop("writes")
        writes.memory()
        writes.after()
        kept()
    return state


class Writes(NamedTuple):
    """A turn's last writes, once its reply is whole (`run_turn(deferred=True)`): its memory
    (`stm.save`) and what the answer settled (`_after_answer`), which the next turn reads, and
    its trace, which nothing reads. The chat stream answers before all three and holds the next
    turn until the first two are written (`conversations_api.wait_for_saves`)."""
    memory: Callable[[], None] = lambda: None
    trace: Callable[[], None] = lambda: None
    after: Callable[[], None] = lambda: None


def _in_this_context(write: Callable[[], None]) -> Callable[[], None]:
    """``write`` to run later in the turn's context as it is now (its tenant)."""
    here = contextvars.copy_context()
    return lambda: here.run(write)


def _without(question: str, text: str) -> str:
    """``text`` with the held ``question`` it ends with taken off."""
    return text[: -len(question)].rstrip() if question and text.endswith(question) else text


def _joined(body: str, question: str) -> str:
    return "\n".join(t for t in (body, question) if t)


def _last_user_line(history: List[Dict[str, Any]]) -> str:
    return next((str(m.get("content") or "") for m in reversed(history or [])
                 if m.get("role") == "user"), "")


def _user_content(message: str, attachments: List[Dict[str, Any]]) -> Any:
    """The user's turn for the model: plain text, or text with the photos to look at and
    the documents' words to read."""
    if not attachments:
        return message
    text = message or "شوفي المرفق."
    for a in attachments:
        if a.get("kind") == "file":
            text += f"\n\n[مرفق «{a.get('name', '')}»]:\n{a.get('text', '')}"
        elif a.get("kind") == "image" and a.get("_id"):
            # Its id, for `photo_keep` and `photo_group_save` to put it in his album.
            text += f"\n[صورة «{a.get('name', '')}» id={a['_id']}]"
    parts: List[Dict[str, Any]] = [{"type": "text", "text": text}]
    for a in attachments:
        if a.get("kind") == "image":
            data = base64.b64encode(bytes(a.get("data") or b"")).decode()
            parts.append({"type": "image_url",
                          "image_url": {"url": f"data:{a.get('mime') or 'image/jpeg'};base64,{data}"}})
    return parts if len(parts) > 1 else text


def _remembered_line(message: str, attachments: List[Dict[str, Any]]) -> str:
    """The user's line as memory keeps it: the words, and which attachments came with them (a
    photo with its id, so a later turn can still keep it in his album)."""
    marks = " ".join(f"[{'صورة' if a.get('kind') == 'image' else 'ملف'}: {a.get('name', '')}]"
                     + (f" (id={a['_id']})" if a.get("kind") == "image" and a.get("_id") else "")
                     for a in attachments)
    return (message + " " + marks).strip()


def _run_turn(message, user_id, chat_id, *, pending_state,
              conversation_id, attachments, complete, client_msg_id, history,
              turn_id, answer="", claim=None) -> Dict[str, Any]:
    t0 = time.perf_counter()
    began = datetime.now(timezone.utc)
    thread_id = str(conversation_id or chat_id)
    ctx = TurnCtx(user_id=str(user_id), message=message, thread_id=thread_id,
                  source="chat",
                  with_image=any(a.get("kind") == "image" for a in attachments), turn_id=turn_id, claim=claim)
    if attachments:
        ctx.artifacts["outside"] = True   # words that are not his (`tools_browser.read_outside`)
    with turn_timing.step("before_turn"):
        held = confirm.live(pending_state)
        if history is None:
            _, history = stm.history(thread_id, user_id)
        # A message with no letters («2», «👍») answers in the language the conversation is in.
        lang.settle(lang.of(message, fallback=lang.of(_last_user_line(history))))
        # A draft's trial in this conversation is counted by this message (`tools_skills`).
        tools_skills.before_turn(ctx)
    # Everything the turn writes is journaled, a confirmed «yes» included, so a rewritten
    # or edited reply can take it all back.
    with blocks_base.journal() as effects, changes.recording(ctx.turn_id):
        try:
            settled = _settle(held, message, ctx, user_id, thread_id,
                              history, complete, attachments, began, answer)
            with turn_timing.step("suggestion"):
                outcome = _with_suggestion(settled, ctx, message, history)
        except Exception:
            # Once something was written the turn has happened: it is answered, never raised,
            # or the app's resend of the same message would run its tools again.
            if not effects:
                raise
            logger.exception("[brain] turn failed after it wrote %d row(s)", len(effects))
            outcome = {"text": lang.say("after_writes"), "pending": None, "tools": [], "error": True}

    if not (outcome.get("error") or outcome.get("stopped")):
        # Nothing is said to be done that no tool of the turn did (`honesty`).
        with turn_timing.step("honesty"):
            question = confirm.ask(outcome["pending"]) if outcome.get("pending") and not outcome.get("quiet") else ""
            text = _stood(honesty.correct(outcome["text"], ctx.worked, ctx.results, question), ctx, question)
        # In the message's language (`language_guard`); the held question is ours, already in it.
        body = _without(question, text)
        with turn_timing.step("lang_guard"):
            rewritten = language_guard.ensure(body, complete,
                                              language_guard.names_of(message, ctx.results,
                                                                      lang.named()))
        if rewritten != body:
            # The rewrite is the model's words too: what it says was done is checked again.
            body = _without(question, _stood(honesty.correct(_joined(rewritten, question), ctx.worked,
                                                             ctx.results, question), ctx, question))
        outcome = {**outcome, "text": _joined(body, question)}
        # What a tool must tell him whatever the model wrote (a page that gives orders, where
        # a page's words came from, `tools_browser`), before the held question, which stays last.
        # Where what she read came from first, unless the reply already names it; a warning last.
        sources = [s for s in ctx.artifacts.get("sources") or [] if s not in outcome["text"]]
        notices = ([lang.say("sources_line", sites=lang.say("sep").join(sources))] if sources else []) + [
            n for n in ctx.artifacts.get("notices") or [] if n not in outcome["text"]]
        if notices:
            body = "\n\n".join(t for t in (_without(question, outcome["text"]), *notices) if t)
            outcome = {**outcome, "text": _joined(body, question)}
    # The fill he can watch is the app's own button (`live`): a link the model wrote is taken out.
    outcome = {**outcome, "text": _unlinked(outcome.get("text") or "")}
    shown = None
    # Three reads that need nothing of one another, side by side as `context.build_system`'s:
    # the stream's `done` waits for one round trip after the last word, not three.
    whole = not (outcome.get("error") or outcome.get("stopped") or outcome.get("alone"))
    with turn_timing.step("after_reads"):
        taken, due_read, undo_read = at_once(
            lambda: stops.take(user_id, thread_id, since=began),
            future.due if whole else (lambda: None),
            lambda: _undo_offer(ctx.turn_id))
        try:
            # Stopped from the app: memory keeps what was shown, marked as cut.
            shown = taken.result()
            if whole and shown is None:
                # Due messages to your future self ride on a reply that went out whole.
                due = due_read.result()
                if due:
                    outcome = {**outcome, "text": f"{outcome['text']}\n\n{due[0]}"}
                    future.mark_delivered(due[1])
        except Exception:  # noqa: BLE001 — the turn is done: what rides on it never undoes it
            logger.exception("[brain] after the turn: the stop or the future-self check failed")
        try:
            undo = undo_read.result()
        except Exception:  # noqa: BLE001 — no undo button is no reason to run his request again
            logger.exception("[brain] after the turn: what it can undo was not read")
            undo = None
    text = outcome["text"]
    remembered = stops.cut(shown) if shown is not None else text
    logger.info("[turn] %.0fms total — brain%s tools=%s",
                (time.perf_counter() - t0) * 1000, " (fast)" if outcome.get("fast") else "",
                outcome["tools"])
    with turn_timing.step("parts"):
        made_parts = _parts(ctx, outcome, text, undo, shown is not None)
    memory = _in_this_context(lambda: stm.save(
        thread_id, user_id, _remembered_line(message, attachments), remembered,
        via="شات التطبيق", source=ctx.source,
        effects=effects, msg_id=client_msg_id))
    return {
        "writes": Writes(memory, after=_in_this_context(lambda: _each(ctx.artifacts.get("after") or []))),
        "message": message, "user_id": user_id, "chat_id": chat_id,
        "final_response": text,
        # What he had seen of it when he stopped it, else None.
        "shown": shown,
        "undo": undo,
        "pending_state": outcome["pending"],
        # Charts, warnings, links and buttons under the reply, from what the tools read.
        "parts": made_parts,
        "routed_by": "fast_path" if outcome.get("fast") else "brain",
        "tools_used": outcome["tools"],
        "live": ctx.artifacts.get("live"),
        # A file she made for him this turn (a table's CSV): the app shows it under the reply.
        "files": ctx.artifacts.get("files") or [],
        # A page she made or changed: the app's «open the page» under the reply.
        "boards": ctx.artifacts.get("boards") or [],
        # Background work it started (`work_later`): the app's job line under the reply.
        "job": ctx.artifacts.get("job"),
        # The radio's change: the app's player plays, stops or turns it (`tools_radio.payload`).
        "radio": ctx.artifacts.get("radio"),
        "error": "brain turn failed" if outcome.get("error") else None,
        "execution_result": {"handled": True, "reply": text,
                             "image_bytes": ctx.artifacts.get("image_bytes"),
                             "caption": ctx.artifacts.get("caption", "")},
    }


def _parts(ctx: TurnCtx, outcome: Dict[str, Any], text: str, undo: Optional[Dict[str, Any]],
           cut: bool) -> List[Dict[str, Any]]:
    """The reply's parts (`parts.py`), for a chat account with the switch on; none for a
    failed, stopped or cut reply, whose words were not all his to see."""
    if outcome.get("error") or outcome.get("stopped") or cut or not parts.on(ctx.user_id):
        return []
    held = outcome.get("pending") if not outcome.get("quiet") else None
    try:
        return parts.build(ctx, text, pending=held, undo=undo)
    except (TypeError, ValueError, KeyError, AttributeError):
        # The reply is whole without them: a result of an unexpected shape gives no part.
        logger.exception("[brain] the reply's parts could not be made")
        return []


def _stood(text: str, ctx: TurnCtx, question: str) -> str:
    """What the reply says of a fill's state stands on a tool that read it (`honesty.fill_state`),
    for an account with the browser on."""
    if not tools_browser.offered(ctx.user_id):
        return text
    return honesty.fill_state(text, ctx.results, question, lambda: tools_browser.fill_lines(ctx.user_id),
                              tools_browser.FILL_STATE_TOOLS)


# A link to watch a fill, as the model may write it («[هون](sandy://browser/live?job=…)», or bare).
_LIVE_LINK = re.compile(r"\[([^\]\n]*)\]\(\s*sandy://browser/live[^)\s]*\s*\)|<?sandy://browser/live\S*?>?(?=[\s.,،)]|$)")


def _unlinked(text: str) -> str:
    """The reply without a link to watch a fill: its words kept, the link left to the button."""
    cut = _LIVE_LINK.sub(lambda m: m.group(1) or "", text)
    return re.sub(r"[ \t]+([.,،:])", r"\1", re.sub(r"[ \t]{2,}", " ", cut)).strip() if cut != text else text


def _undo_offer(turn: str) -> Optional[Dict[str, Any]]:
    """What the app's «تراجع» under the reply takes back: the turn's deletes and edits (an
    add alone offers none, but a page made: owner, 8 Dec 2026). None when the turn deleted and
    changed nothing."""
    made = [c for c in changes.of_turn(turn) if c["op"] in ("deleted", "updated")
            or c.get("coll") == blocks_base.BOARDS]
    if not made:
        return None
    names = list(dict.fromkeys(decrypt_field(c.get("label") or "") for c in made))
    return {"turn": turn, "label": "، ".join(f"«{n}»" for n in names[:3] if n)}


def _settle(held, message, ctx, user_id, thread_id, history, complete,
            attachments, began, answer="") -> Dict[str, Any]:
    """The turn's outcome: the held question's answer first, then the rest of the message.
    The emergency stop typed is done by the code at once, whatever was held (`stop_all.asks`)."""
    from app.brain import tools_browser
    from app.features import stop_all
    if stop_all.asks(message) and tools_browser.offered(user_id):
        if held:
            confirm.let_go(held)
        result = tools.execute("stop_everything", {}, ctx)
        return {"text": result.get("reply") or lang.say("stop_failed"), "pending": None,
                "tools": ["stop_everything"]}
    with turn_timing.step("pending"):
        resolved = _resolve_pending(held, message, ctx, answer) if held else None
    settled = resolved if resolved is not None and resolved.get("rest") else None
    outcome = _answer(None if settled else resolved, message, ctx, user_id,
                      thread_id, history, complete, attachments, began,
                      note=settled["rest"] if settled else "")
    if settled:
        # A «no» says nothing of its own here: the model's reply is the answer. A pick
        # that still waits for a yes asks it last, after the rest was answered; what
        # waited behind the answered question comes next, and the rest's own hold after.
        first = _done(settled) if settled["tools"] or settled.get("dropped") else ""
        waiting = confirm.then(settled["pending"], confirm.following(held))
        outcome = {**_asked_first(waiting, first, outcome),
                   "tools": settled["tools"] + outcome["tools"]}
    elif resolved is not None:
        # Answered: what it still waits for, then what waited behind it.
        waiting = confirm.then(resolved["pending"], confirm.following(held))
        outcome = _asked_first(waiting, "", {**resolved, "text": _done(resolved),
                                             "pending": None})
    elif held and confirm.asked_once(held) and not outcome.get("pending"):
        # A fill's question was said once and still waits: not asked again, not let go.
        outcome = {**outcome, "pending": held, "quiet": True}
    elif held and not outcome.get("error") and not outcome.get("stopped"):
        # Neither yes nor no: the message was answered, and the question is asked once
        # more; a second unclear answer lets it go, and what waited behind it is asked.
        again = confirm.asked_again(held)
        if again is None:
            confirm.let_go(held)
        waiting = again or confirm.following(held)
        outcome = _asked_first(waiting, "", outcome)
    return outcome


# A greeting (`day_brief.greets`) opens a conversation, as a pause of `stm.SESSION_GAP` does.


def _opens(message: str, history: List[Dict[str, Any]]) -> bool:
    """Whether this message opens a conversation: a greeting, or the first after a pause."""
    if day_brief.greets(message):
        return True
    stamps = [str(m.get("timestamp") or "") for m in history or [] if m.get("timestamp")]
    if not stamps:
        return True
    try:
        last = datetime.fromisoformat(max(stamps))
    except ValueError:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - last >= stm.SESSION_GAP


def _with_suggestion(outcome: Dict[str, Any], ctx: TurnCtx, message: str,
                     history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """At most one suggestion (`suggestions_store`) after the reply that opens a conversation in
    the chat, in the code's own words, when nothing else waits, nothing broke and it may be offered
    now (the day's cap, quiet hours, Focus, «تنبيهات ساندي»). Never on the call, nor on his weekly
    summary's day, which carries them. With his day's brief on (`features/day_brief`), only on
    the greeting that gave it, on the ``summary`` channel."""
    from app.features import suggestions_store, weekly_summary
    if ctx.source != "chat" or any(outcome.get(k) for k in ("pending", "error", "stopped", "quiet", "alone")):
        return outcome
    # With his day's brief on, a suggestion is its last line: on the greeting that gave one only.
    briefed = day_brief.offered(ctx.user_id)
    opens = bool(ctx.artifacts.get("brief")) if briefed else _opens(message, history)
    if not suggestions_store.offered_to(ctx.user_id) or not opens \
            or not suggestions_store.may_offer(ctx.user_id) or weekly_summary.its_day():
        return outcome
    for row in suggestions_store.ready(1):
        pending = suggestions_store.offer(row, "summary" if briefed else "chat")
        if pending:
            return {**outcome, "text": _joined(outcome.get("text") or "", confirm.ask(pending)),
                    "pending": pending}
    return outcome


def _brief(message: str, ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    """His day's brief, when this chat message greets her and the switch is on (`day_brief`);
    None when there is nothing new to tell, and she only answers the greeting."""
    if ctx.source != "chat" or not day_brief.greets(message) or not day_brief.offered(ctx.user_id):
        return None
    t0 = time.perf_counter()
    try:
        brief = day_brief.compose(ctx.user_id)
    except (PyMongoError, ValueError):  # a greeting is answered without it
        logger.exception("[brief] the day's brief could not be read")
        return None
    trace_store.note_brief((time.perf_counter() - t0) * 1000)
    if day_brief.empty(brief):
        return None
    ctx.artifacts["brief"] = True
    return brief


def _after_answer(ctx: TurnCtx, outcome: Dict[str, Any], told: List[Dict[str, Any]],
                  brief: Optional[Dict[str, Any]]) -> None:
    """What the answer settles for the next turn: a draft put on trial, the results it told him
    marked seen, his day's brief marked told. The next turn reads them, as it reads the memory."""
    tools_skills.after_turn(ctx, outcome)
    if outcome.get("error") or outcome.get("stopped"):
        return
    if told and not outcome.get("quick"):  # a tool's own sentence told him none of them
        notify.mark_seen([r["id"] for r in told if r.get("kind") != "job"])
        jobs.seen([r["id"] for r in told if r.get("kind") == "job"])
    if brief and not outcome.get("quick"):
        day_brief.seen(brief)
        day_brief.told(ctx.user_id)


def _stop_asked(watch: stops.Watch) -> bool:
    """Whether the app stopped this reply: asked before every step and every tool, so timed
    (no round trip since 20 Dec 2026, `stops.Watch`)."""
    with turn_timing.step("stop_check"):
        return watch()


def _each(writes: List[Callable[[], None]]) -> None:
    """Every write, one failing never stopping the others: the reply may be out already."""
    for write in writes:
        try:
            write()
        except Exception:  # noqa: BLE001 — after the reply: logged, never a broken turn
            logger.exception("[brain] a write after the answer failed")


def _answer(outcome, message, ctx, user_id, thread_id, history, complete,
            attachments=(), began=None, note=""):
    """The held confirmation's outcome, else the fast path's, else the model loop's.
    A line with attachments, or with `note` (what an answer already settled), always goes
    to the model."""
    if outcome is None and not attachments and not note:
        with turn_timing.step("fast_path"):
            outcome = _fast(message, ctx)
    if outcome is None:
        try:
            with turn_timing.step("brief"):
                brief = _brief(message, ctx)
            told: List[Dict[str, Any]] = []
            memory: List[str] = []
            with turn_timing.step("prompt"):
                steady, changing = context.build_system(user_id, message, history,
                                                        thread_id=thread_id,
                                                        told=told, memory=memory,
                                                        brief=day_brief.brief_block(brief))
                tools_browser.remembered(ctx, [*memory, *(m["content"] for m in context.history_messages(history))])
                if note:
                    changing += "\n\n" + note
                # The steady part first and the changing one after the conversation: the provider
                # caches everything before the first message that changed (`context.build_system`).
                messages = [{"role": "system", "content": steady},
                            *context.history_messages(history),
                            {"role": "system", "content": changing},
                            {"role": "user", "content": _user_content(message, list(attachments))}]
            watch = stops.Watch(user_id, thread_id, began)
            try:
                with model.turn_budget(TURN_S):
                    outcome = _run_loop(messages, ctx, complete, lambda: _stop_asked(watch), single=not (
                        attachments or note or told or brief) and quick_answer.one_request(message))
            finally:
                watch.close()
            if outcome.get("pending") and outcome["pending"].get("action") != confirm.CHOOSE:
                # The request it is asked in, for his yes to go on with (`_carry_note`).
                outcome["pending"] = {**outcome["pending"], "request": message}
            # Written with the turn's memory (`Writes.after`): nothing later in this turn reads them.
            ctx.artifacts.setdefault("after", []).append(
                lambda settled=outcome: _after_answer(ctx, settled, told, brief))
        except Exception:  # noqa: BLE001 — the request boundary: answer, never 500
            logger.exception("[brain] turn failed")
            outcome = {"text": lang.say("error"), "pending": None, "tools": [], "error": True}
    return outcome
