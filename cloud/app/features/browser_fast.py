"""The fast path of a fill (`browser_job.FAST`): the form read once by the code, the model's table of
which of his values goes to which field, checked by the code, and every field filled in one go under
the gate. A form it does not take goes to the agent (`browser_agent`)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from openai import OpenAIError

from app.errors import SandyError
from app.features.browser_page import _filled_now, _node_of
from app.features.browser_store import DONE, FAILED, _save
from app.features.browser_view import _note

logger = logging.getLogger(__name__)

# A model's one reading of a form or of the page after a send, all its providers together.
READ_S = 25


async def _off_loop(work, *args):
    """``work(*args)`` on a worker thread; None once the process is ending and its pools take no
    more work. ``work`` catches its own errors, so a RuntimeError here is the pool's."""
    try:
        return await asyncio.to_thread(work, *args)
    except RuntimeError:
        logger.warning("[browser] %s was not run: the process is ending", getattr(work, "__name__", "work"))
        return None


_READING_ERRORS = (OpenAIError, SandyError, RuntimeError, OSError, ValueError, KeyError, IndexError, AttributeError)
# How often a choice may show new fields before the form is left to the agent.
FAST_ROUNDS = 3


async def _fast(row: Dict[str, Any], gate, client, tab: str, user_id: str, asked: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The form read once and filled at once (`brain/form_map`): its fields read by the code, the
    model's table of his values checked by the code, every field filled in one go under the gate,
    the fields read again for what a choice showed, then the send button asked of him as the
    agent's click is (``asked``: `_hold` asks the required empty fields first, then the question).
    None when the form is not one it takes, or its reading fails: the agent does it."""
    from app.brain import browser_guard, fill_meaning, form_map
    from app.integrations import browser_cdp
    from app.integrations.browser_cdp import within
    site = row["site"]
    began = time.monotonic()
    form, label, mark = await _form_of(row, client, tab)
    if form["form"] is None or form["hard"]:
        _note("browser_fast_skip", {"site": site, "why": form["hard"]})
        return None
    found = await within(client.send.Runtime.evaluate(params={"expression": form_map.form_js(form["form"])},
                                                      session_id=tab))
    the_form = (found.get("result") or {}).get("objectId")
    if not the_form:
        _note("browser_fast_skip", {"site": site, "why": "gone"})
        return None
    values = json.loads(row.get("values") or "[]")
    words = json.loads(row.get("said") or "[]")
    fields, pending = form["fields"], form["fields"]
    for _ in range(FAST_ROUNDS):
        rows = await _off_loop(_mapped, pending, str(row.get("goal") or ""), words, user_id)
        if rows is None:
            _note("browser_fast_skip", {"site": site, "why": "model"})
            return None
        plan = form_map.checked(pending, rows, values)
        if plan["unsaid"]:
            # Said in another language than the form's: what his own words mean among its options.
            meant = await _off_loop(fill_meaning.meant, plan["unsaid"], words, user_id)
            plan = form_map.checked(pending, rows, values, meant) if meant else plan
        for why in plan["refused"]:
            gate.refused.append(why)
            _note("browser_refused", {"site": site, "field": why["field"], "why": why["why"]}, ok=False)
        labels = {f["key"]: f["label"] or f["key"] for f in pending}
        for op in plan["ops"]:
            await _put(client, tab, gate, the_form, op, labels[op["key"]])
            _save(row["_id"], progress={"steps": 0, "field": labels[op["key"]]})
        # A choice may have shown a card field or a payment: it stops here as the agent does.
        why = browser_guard.forbidden(json.loads(await browser_cdp.evaluate(client, tab, browser_guard.SNAPSHOT_JS) or "{}"))
        if why:
            _note("browser_forbidden", {"site": site, "why": why}, ok=False)
            return {"status": FAILED, "reason": why}
        # What a choice showed is read and filled too, before anything is asked: the page read
        # again only when its structure changed.
        now = form_map.fingerprint(str(await browser_cdp.evaluate(client, tab, form_map.PRINT_JS) or ""))
        if now and now == mark:
            break
        mark = now
        again = form_map.read(str(await browser_cdp.evaluate(client, tab, form_map.FIELDS_JS) or ""))
        if again["form"] != form["form"] or again["hard"]:
            _note("browser_fast_skip", {"site": site, "why": again["hard"] or "changed"})
            return None
        pending = form_map.new_fields(fields, again["fields"])
        fields = again["fields"]
        if not pending:
            break
    else:
        _note("browser_fast_skip", {"site": site, "why": "rounds"})
        return None
    sent = await within(client.send.Runtime.callFunctionOn(params={
        "functionDeclaration": form_map.SEND_OF_JS, "objectId": the_form}, session_id=tab))
    button = (sent.get("result") or {}).get("objectId")
    node = await _node_of(client, tab, button)
    if node is None:
        _note("browser_fast_skip", {"site": site, "why": "no_send"})
        return None
    label = label or "submit"
    # The browser tells only the gate's own session of this tab of a request: his yes clicks and
    # arms there, or the send it makes is held as another and nothing goes.
    info = await within(client.send.Target.getTargetInfo(params={}, session_id=tab))
    target = str((info.get("targetInfo") or {}).get("targetId") or "")
    asked.update(kind="click", target=target, node=node, session=gate.sessions.get(target) or tab, label=label,
                 filled=await _filled_now(client, tab))
    _note("browser_fast", {"site": site, "fields": len(fields), "ms": int((time.monotonic() - began) * 1000)})
    _note("browser_asked", {"site": site, "element": label})
    return {"status": DONE}


async def _form_of(row: Dict[str, Any], client, tab: str):
    """The page's form as the fast path takes it (`form_map.read`'s), its send button's words,
    and the page's structure mark: from the site's kept map while the page has the structure it
    was read with (`features/browser_forms`), else read now and kept."""
    from app.brain import form_map
    from app.features import browser_forms
    from app.integrations import browser_cdp
    mark = form_map.fingerprint(str(await browser_cdp.evaluate(client, tab, form_map.PRINT_JS) or ""))
    path = urlsplit(row.get("url") or "").path or "/"
    kept = browser_forms.get(row["site"], path) if mark else None
    if kept and kept.get("print") == mark:
        _note("browser_form_kept", {"site": row["site"], "fields": len(kept.get("fields") or [])})
        return ({"form": kept.get("form"), "fields": kept.get("fields") or [], "hard": kept.get("hard") or ""},
                str(kept.get("button") or ""), mark)
    markup = str(await browser_cdp.evaluate(client, tab, form_map.FIELDS_JS) or "")
    form = form_map.read(markup)
    label = form_map.button_label(markup, form["form"]) if form["form"] is not None else ""
    if mark:
        browser_forms.keep(row["site"], path, mark, form, label)
    return form, label, mark


def _mapped(fields: List[Dict[str, Any]], goal: str, words: List[str], user_id: str) -> Optional[List[Dict[str, str]]]:
    """The model's table of which of his values goes to which field; None when it cannot be read."""
    from app.brain import background, form_map
    try:
        answer = background.call("form_map", form_map.asked_of_model(fields, goal, words), priority=background.DIRECT,
                                 user_id=user_id, max_tokens=800, temperature=0, response_format=form_map.SCHEMA,
                                 budget=READ_S)
        return form_map.table(str(answer.choices[0].message.content or ""))
    except _READING_ERRORS as exc:
        logger.warning("[browser] a form's table could not be read: %s", type(exc).__name__)
        return None


async def _put(client, session: str, gate, the_form: str, op: Dict[str, Any], label: str) -> None:
    """One field filled as a person would, the gate told first what is written and where."""
    from app.brain import form_map
    from app.integrations.browser_cdp import within
    found = await within(client.send.Runtime.callFunctionOn(params={
        "functionDeclaration": form_map.FIELD_OF_JS, "objectId": the_form, "arguments": [{"value": op["key"]}]},
        session_id=session))
    node = await _node_of(client, session, (found.get("result") or {}).get("objectId"))
    kind = form_map.kinds_for_gate(op)
    gate.at = gate.last_field = label
    gate.acted(kind, form_map.said(op), target="", node=node)
    _note("browser_select" if kind == "select" else "browser_type", {"field": label})
    await within(client.send.Runtime.callFunctionOn(params={
        "functionDeclaration": form_map.SET_JS, "objectId": the_form, "arguments": [{"value": op}],
        "returnByValue": True}, session_id=session))
