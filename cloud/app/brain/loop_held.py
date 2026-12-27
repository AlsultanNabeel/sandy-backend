"""What a turn does with a held question: one more call joins it, his answer runs it, lets it go
or picks from it, and what is asked goes last."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from app.brain import confirm, lang, quick_answer, tools
from app.brain.ctx import TurnCtx


def hold(held: Optional[Dict[str, Any]], name: str, args: Dict[str, Any],
         result: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], bool]:
    """(the turn's pending, whether this call joined it). Every action waiting for a yes
    joins one question; a «which one?» waits behind what is already asked."""
    if result.get("needs_confirmation") or result.get("needs_choice"):
        return confirm.add(held, name, args, result), True
    return held, False


def done_part(outcome: Dict[str, Any]) -> str:
    """The outcome's text without its question."""
    return outcome["done"] if outcome.get("pending") is not None else outcome["text"]


def asked_first(waiting: Optional[Dict[str, Any]], first: str,
                outcome: Dict[str, Any]) -> Dict[str, Any]:
    """``outcome`` after ``first`` (what the answer already did), with ``waiting`` (what
    the earlier question still waits for) asked first: the reply's own hold, if any, waits
    behind it and is asked once it is answered."""
    if waiting is None:
        return {**outcome, "text": "\n".join(t for t in (first, outcome["text"]) if t)}
    text = "\n".join(t for t in (first, done_part(outcome), confirm.ask(waiting)) if t)
    return {**outcome, "text": text, "pending": confirm.then(waiting, outcome["pending"])}


def settled_outcome(replies: List[str], held: Optional[Dict[str, Any]],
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
    held, waiting = hold(None, name, args, result)
    outcome = settled_outcome([] if waiting or not result.get("reply") else [result["reply"]], held, [name])
    if rest:
        outcome["rest"] = _rest_note(f"اختار، والنتيجة: {outcome['text']}")
    return outcome


def resolve_pending(pending: Dict[str, Any], message: str,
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
        text = result.get("reply") or ("" if opened or result.get("again") else lang.say("done") if result.get("ok")
                                       else lang.say("gave_up"))
        outcome = {"text": text, "pending": result.get("again"), "tools": used, "done": text}
        settled = f"قال اه على «{summary}»" + (f"، والنتيجة: {text}" if text else "")
        if opened:
            # A skill opened on his yes: its steps go back to the model, and the turn goes on.
            outcome["rest"] = _opened_note(opened) + ("\n\n" + _rest_note(settled) if rest else "")
            return outcome
        request = str(pending.get("request") or "")
        if quick_answer.more_asked(request) and not (rest or result.get("again")) and not any(t in _ENDS_ON_YES for t in used):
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
