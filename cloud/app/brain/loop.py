"""One chat turn: model -> tool calls -> results -> model, until text.

A held action is resolved first, then the fast path, then at most MAX_STEPS
model calls. `run_turn` returns what the chat routes read: the reply, the pending
to store for the next turn, and any image a tool made.
"""

from __future__ import annotations

import contextvars
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from pymongo.errors import PyMongoError

from app import notify
from app.blocks import _base as blocks_base
from app.blocks import changes, events
from app.utils.ltm_crypto import decrypt_field
from app.brain import (confirm, context, future, hard_talk, honesty, lang, language_guard, model, parts, past_turns, quick_answer,
                       router, said_with, self_answer, sources, stm, stops, tools, tools_browser,
                       tools_skills)
from app.brain.fast_path import try_fast_route
from app.brain.ctx import TurnCtx
from app.brain.loop_held import asked_first, done_part, resolve_pending
from app.brain.loop_steps import run_loop
from app.features import day_brief, jobs, rules_store, trace_store, users_store
from app.utils.tenant_version import turn_scope
from app.utils import turn_timing
from app.utils.thread_pool import at_once

logger = logging.getLogger(__name__)


# A turn's model steps share this long. With a slow tool after the last of them it stays under the
# send ledger's own limit (`conversations_api._TURN_STALE_S`), past which a resend runs it again.
TURN_S = 90


def _fast(message: str, ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    fc = try_fast_route(message)
    if fc is None:
        return None
    result = tools.execute(fc["name"], fc.get("args") or {}, ctx)
    return {"text": result.get("reply") or lang.say("gave_up"), "pending": None,
            "tools": [fc["name"]], "fast": True}


def first_reads(message: str, user_id: str, thread_id: str, attachments=None) -> Tuple[Callable, Callable]:
    """What a turn waits on before anything else, to be read at once: the drafts on trial here
    (`run_turn`'s ``trials``) and its model step (``complete``)."""
    return (lambda: tools_skills.trials(user_id, thread_id),
            lambda: router.for_user(user_id, "" if attachments else message))


def run_turn(message: str, user_id: str, chat_id: str, *,
             pending_state: Optional[Dict[str, Any]] = None,
             conversation_id: Optional[str] = None,
             attachments: Optional[List[Dict[str, Any]]] = None,
             complete: Optional[Callable] = None, client_msg_id: str = "",
             answer: str = "", history: Optional[List[Dict[str, Any]]] = None,
             trials: Optional[List[Dict[str, Any]]] = None,
             deferred: bool = False, claim: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """One turn. ``answer`` (yes | no) is his answer to the held question given from the hub's
    button, taken as it is, never read from the words (`features/hub.answer`). ``history`` is
    what the prompt sees of the conversation (`stm.history`'s second part) when the caller
    read it already, side by side with the held confirmation and `first_reads`. ``claim`` takes the held question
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
            if trials is None or complete is None:
                mine, step = first_reads(message, user_id, str(conversation_id or chat_id), attachments)
                trials, complete = (f.result() for f in at_once(mine, (lambda: complete) if complete else step))
            state = _run_turn(message, user_id, chat_id, pending_state=pending_state,
                              conversation_id=conversation_id, attachments=attachments or [],
                              complete=complete, trials=trials,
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


def _run_turn(message, user_id, chat_id, *, pending_state,
              conversation_id, attachments, complete, client_msg_id, history,
              turn_id, answer="", claim=None, trials=()) -> Dict[str, Any]:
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
        lang.settle(lang.of(message, fallback=lang.of(said_with.last_user_line(history))))
        # A draft's trial in this conversation is counted by this message (`tools_skills`).
        tools_skills.before_turn(ctx, trials)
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
            rewritten = body if language_guard.asked_other(message, history) else language_guard.ensure(
                body, complete, language_guard.names_of(message, ctx.results, lang.named()))
        if rewritten != body:
            # The rewrite is the model's words too: what it says was done is checked again.
            body = _without(question, _stood(honesty.correct(_joined(rewritten, question), ctx.worked,
                                                             ctx.results, question), ctx, question))
        outcome = {**outcome, "text": _joined(body, question)}
        # What a tool must tell him whatever the model wrote (a page that gives orders, where
        # a page's words came from, `tools_browser`), before the held question, which stays last.
        # Where what she read came from first, unless the reply already names it; a warning last.
        sites = [s for s in ctx.artifacts.get("sources") or [] if s not in outcome["text"]]
        notices = ([lang.say("sources_line", sites=lang.say("sep").join(sites))] if sites else []) + [
            n for n in ctx.artifacts.get("notices") or [] if n not in outcome["text"]]
        if notices:
            body = "\n\n".join(t for t in (_without(question, outcome["text"]), *notices) if t)
            outcome = {**outcome, "text": _joined(body, question)}
    # The fill he can watch is the app's own button (`live`): a link the model wrote is taken out.
    outcome = {**outcome, "text": self_answer.greeting(sources.only_read(
        _unlinked(outcome.get("text") or ""), ctx.results, [message, *(m.get("content") or "" for m in history)]), message)}
    outcome = {**outcome, "text": rules_store.without_emoji(outcome["text"], user_id)}
    if outcome.get("hard"):
        outcome = {**outcome, "text": hard_talk.complete(outcome["text"])}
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
    # Read when memory is written: a picture that could not be kept is taken out before (`agent_api`).
    sent = said_with.sent_with(ctx.artifacts) if shown is None else []
    memory = _in_this_context(lambda: stm.save(
        thread_id, user_id, said_with.remembered_line(message, attachments), remembered,
        via="شات التطبيق", source=ctx.source,
        effects=effects, msg_id=client_msg_id, sent=sent))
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
        # What memory keeps as having gone out with the reply.
        "sent": sent,
        # A page she made or changed: the app's «open the page» under the reply.
        "boards": ctx.artifacts.get("boards") or [],
        # Background work it started (`work_later`), each its own card under the reply.
        "jobs": ctx.artifacts.get("jobs") or [],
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
    for an account with the browser on, and what it says of her parts on her state (`self_answer`)."""
    text = self_answer.stood(text, ctx, question)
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
    if hard_talk.said(message):
        # Nothing of his is asked about or done now: what waited for a yes is let go, so the
        # answer to «إنت بأمان؟» can never be taken for it.
        if held:
            confirm.let_go(held)
        outcome = _answer(None, message, ctx, user_id, thread_id, history, complete, attachments, began, note=hard_talk.NOTE)
        return outcome if outcome.get("stopped") else {**outcome, "text": "" if outcome.get("error") else done_part(outcome),
                                                       "pending": None, "error": False, "alone": True, "hard": True}
    with turn_timing.step("pending"):
        resolved = resolve_pending(held, message, ctx, answer) if held else None
    settled = resolved if resolved is not None and resolved.get("rest") else None
    outcome = _answer(None if settled else resolved, message, ctx, user_id,
                      thread_id, history, complete, attachments, began,
                      note=settled["rest"] if settled else "")
    if settled:
        # A «no» says nothing of its own here: the model's reply is the answer. A pick
        # that still waits for a yes asks it last, after the rest was answered; what
        # waited behind the answered question comes next, and the rest's own hold after.
        first = done_part(settled) if settled["tools"] or settled.get("dropped") else ""
        waiting = confirm.then(settled["pending"], confirm.following(held))
        outcome = {**asked_first(waiting, first, outcome),
                   "tools": settled["tools"] + outcome["tools"]}
    elif resolved is not None:
        # Answered: what it still waits for, then what waited behind it.
        waiting = confirm.then(resolved["pending"], confirm.following(held))
        outcome = asked_first(waiting, "", {**resolved, "text": done_part(resolved),
                                             "pending": None})
    elif held and confirm.asked_once(held) and not outcome.get("pending"):
        # A fill's question was said once and still waits: not asked again, not let go.
        outcome = {**outcome, "pending": held, "quiet": True}
    elif held and confirm.instead(held, outcome.get("pending")):
        confirm.let_go(held)
        outcome = asked_first(confirm.then(outcome["pending"], confirm.following(held)),
                              confirm.gone_line(held, outcome["pending"]), {**outcome, "text": done_part(outcome), "pending": None})
    elif held and not outcome.get("error") and not outcome.get("stopped"):
        # Neither yes nor no: the message was answered, and the question is asked once
        # more; a second unclear answer lets it go, and what waited behind it is asked.
        again = confirm.asked_again(held)
        if again is None:
            confirm.let_go(held)
        waiting = again or confirm.following(held)
        outcome = asked_first(waiting, "", outcome)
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


def _brief(ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    """His day's brief, for a message that greets her (`day_brief`); None when there is nothing
    new to tell, and she only answers the greeting."""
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


def _content(message: str, attachments, history, ctx: TurnCtx) -> Any:
    """His message for the model, with what he sent now, else the earlier picture he asks about."""
    before = [] if attachments else said_with.earlier(message, history)
    if before:
        ctx.artifacts["outside"] = True   # as when it came: words that are not his
    return said_with.user_content(message, before or list(attachments), bool(before),
                                  ctx.artifacts.setdefault("notices", []))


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
            # On a greeting, his day's brief is read beside the prompt's own reads.
            with turn_timing.step("brief"):
                greeted = day_brief.greets(message) and day_brief.offered(ctx.user_id)
                briefing = at_once(lambda: _brief(ctx))[0] if greeted else None
            told: List[Dict[str, Any]] = []
            memory: List[str] = []
            with turn_timing.step("prompt"):
                steady, changing = context.build_system(user_id, message, history,
                                                        thread_id=thread_id,
                                                        told=told, memory=memory,
                                                        brief=(lambda: day_brief.brief_block(briefing.result())) if greeted else None)
                brief = briefing.result() if greeted else None
                past = past_turns.messages(history, users_store.dialect_changed_at(user_id))
                tools_browser.remembered(ctx, [*memory, *(m["content"] for m in past)])
                live = "" if attachments else self_answer.reading(message, ctx)
                changing = "\n\n".join(t for t in (changing, live, note) if t)
                # The changing part goes last: the provider caches all before it (`context.build_system`).
                messages = [{"role": "system", "content": steady}, *past,
                            {"role": "system", "content": changing},
                            {"role": "user", "content": _content(message, attachments, history, ctx)}]
            complete = router.with_news(complete) if told or brief else complete
            watch = stops.Watch(user_id, thread_id, began)
            try:
                with model.turn_budget(TURN_S):
                    outcome = run_loop(messages, ctx, complete, lambda: _stop_asked(watch), single=not (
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
