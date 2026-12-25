"""The one model call: messages + tools in, text or tool calls out.

The Azure chat deployment through `openai_client.chat_fn` (breaker + param
quirks), then the larger Azure deployment (`openai_client.fallback_fn`, its own breaker)
when it fails or answers its rate limit, then OpenAI direct with ``OPENAI_MODEL``, then
give up. `complete` is a turn's step; `answer` is every other call (`background.call`: a
title, the STM summary, a category, an image's answer, a time read), through the same chain.

`/api/agent/stream` sets the stream hooks on the thread that runs the turn; the
loop streams the reply's text through them, cumulative.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from app.config import OPENAI_MODEL
from app.features import trace_store
from app.integrations.openai_client import (DEFAULT_CHAT_TIMEOUT_S, chat_fn, fallback_fn,
                                            openai_direct_client)

logger = logging.getLogger(__name__)

MAX_TOKENS = 1500
# Of a bounded call's time, what the first provider may take (`answer`).
PRIMARY_SHARE = 0.6
TEMPERATURE = 0.5

_stream_tls = threading.local()


def set_stream_hooks(on_start: Callable[[], None], on_chunk: Callable[[str], None],
                     on_step: Optional[Callable[..., None]] = None) -> None:
    _stream_tls.on_start = on_start
    _stream_tls.on_chunk = on_chunk
    _stream_tls.on_step = on_step


def clear_stream_hooks() -> None:
    _stream_tls.on_start = None
    _stream_tls.on_chunk = None
    _stream_tls.on_step = None


def step_hook() -> Optional[Callable[..., None]]:
    """Told each tool's name before it runs, so the screen can say what is happening; with the
    live lines on (`step_lines`), its line too (``on_step(name, line)``)."""
    return getattr(_stream_tls, "on_step", None)


def stream_hooks():
    """(on_start, on_chunk) when this thread is streaming, else None."""
    on_start = getattr(_stream_tls, "on_start", None)
    on_chunk = getattr(_stream_tls, "on_chunk", None)
    return (on_start, on_chunk) if on_start and on_chunk else None


@dataclass
class ToolCall:
    id: str
    name: str
    args: Dict[str, Any]


@dataclass
class Reply:
    text: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    # The Responses API's own output (sealed reasoning, its tool calls), handed back to it on
    # the next step (`brain/responses.py`); empty on chat completions.
    items: List[Dict[str, Any]] = field(default_factory=list)
    # The answer stopped at the output limit, in the middle of what she was saying.
    cut: bool = False
    # Every model refused to read the turn, and what a content filter saw in it (`refused_for`).
    refused: str = ""


SELF_HARM = "self_harm"
OTHER = "other"


def refused_for(exc: Optional[BaseException]) -> str:
    """What a provider's content filter refused the messages for: SELF_HARM, OTHER, or "" when
    the failure is no filter's."""
    if getattr(exc, "code", None) != "content_filter":
        return ""
    body = getattr(exc, "body", None)
    inner = (body.get("innererror") if isinstance(body, dict) else None) or {}
    saw = (inner.get("content_filter_result") or {}).get(SELF_HARM) or {}
    return SELF_HARM if saw.get("filtered") else OTHER


# In a call's arguments when they came broken (cut at the output limit): `tools.execute` runs
# nothing and tells the model, where empty arguments would have run the tool on nothing said.
CUT_ARGS = "_cut"


def _parse_args(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {CUT_ARGS: True}
    return parsed if isinstance(parsed, dict) else {CUT_ARGS: True}


def _from_message(msg: Any) -> Reply:
    calls = []
    for i, tc in enumerate(getattr(msg, "tool_calls", None) or []):
        fn = getattr(tc, "function", None)
        name = getattr(fn, "name", "") if fn else ""
        if name:
            calls.append(ToolCall(getattr(tc, "id", None) or f"call_{i}", name,
                                  _parse_args(getattr(fn, "arguments", None))))
    return Reply(text=(getattr(msg, "content", None) or "").strip(), tool_calls=calls)


def _whole(choice: Any) -> Reply:
    """An answer that was not streamed, and whether it stopped at the output limit."""
    reply = _from_message(choice.message)
    reply.cut = getattr(choice, "finish_reason", None) == "length"
    return reply


def _from_stream(stream: Any, on_text: Callable[[str], None], until_tool: bool = False) -> Reply:
    """Accumulate a streamed answer; text deltas go out as they arrive (cumulative).

    ``until_tool``: stop at the first tool-call delta and close the stream. The reply then
    only says that a tool was asked for (its arguments are cut short); the light step uses
    it, whose tool calls are never run (`router`)."""
    text = ""
    parts: Dict[int, Dict[str, str]] = {}
    ended = ""
    for chunk in stream:
        if not getattr(chunk, "choices", None):
            continue
        ended = getattr(chunk.choices[0], "finish_reason", None) or ended
        delta = chunk.choices[0].delta
        piece = getattr(delta, "content", None) or ""
        if piece:
            text += piece
            on_text(text)
        if until_tool and getattr(delta, "tool_calls", None):
            tc = delta.tool_calls[0]
            fn = getattr(tc, "function", None)
            close = getattr(stream, "close", None)
            if close is not None:
                close()
            return Reply(text=text.strip(), tool_calls=[ToolCall(
                getattr(tc, "id", None) or "call_0", getattr(fn, "name", None) or "", {})])
        for tc in getattr(delta, "tool_calls", None) or []:
            slot = parts.setdefault(getattr(tc, "index", 0) or 0,
                                    {"id": "", "name": "", "args": ""})
            slot["id"] = getattr(tc, "id", None) or slot["id"]
            fn = getattr(tc, "function", None)
            if fn is not None:
                slot["name"] += getattr(fn, "name", None) or ""
                slot["args"] += getattr(fn, "arguments", None) or ""
    calls = [ToolCall(p["id"] or f"call_{i}", p["name"], _parse_args(p["args"]))
             for i, p in sorted(parts.items()) if p["name"]]
    return Reply(text=text.strip(), tool_calls=calls, cut=ended == "length")


def _primary(messages, tools, stream: bool, **opts):
    return chat_fn()(messages=messages, tools=tools, stream=stream,
                     **{"max_tokens": MAX_TOKENS, "temperature": TEMPERATURE, **opts})


def _azure_fallback(messages, tools, stream: bool, **opts):
    """The larger Azure deployment's answer, or None when there is none."""
    fn = fallback_fn()
    if fn is None:
        return None
    return fn(messages=messages, tools=tools, stream=stream,
              **{"max_tokens": MAX_TOKENS, "temperature": TEMPERATURE, **opts})


def _openai_direct(messages, tools, *, max_tokens: int = MAX_TOKENS,
                   temperature: float = TEMPERATURE, response_format=None,
                   timeout: Optional[float] = None):
    client = openai_direct_client()
    if client is None:
        return None
    # The API refuses an empty tools list; a summary call sends none.
    extra = {"tools": tools} if tools else {}
    if response_format is not None:
        extra["response_format"] = response_format
    t0 = time.perf_counter()
    resp = client.chat.completions.create(
        model=OPENAI_MODEL, messages=messages, **extra, max_tokens=max_tokens,
        temperature=temperature, timeout=timeout or DEFAULT_CHAT_TIMEOUT_S)
    trace_store.note_usage("openai", OPENAI_MODEL, getattr(resp, "usage", None),
                           ms=(time.perf_counter() - t0) * 1000)
    return resp


def _parsed(resp: Any, on_text: Optional[Callable[[str], None]]) -> Optional[Reply]:
    if resp is None:
        return None
    return _from_stream(resp, on_text) if on_text is not None else _whole(resp.choices[0])


def _first(calls, where: str = "") -> Tuple[Any, Optional[BaseException]]:
    """The first answer of ``calls`` ((name, call) in order, None for one that has none) and
    the first failure, each failure logged."""
    failure: Optional[BaseException] = None
    for name, call in calls:
        try:
            out = call()
        except Exception as exc:  # noqa: BLE001 — provider boundary; the next one below
            logger.warning("[brain] %s failed%s: %s", name, where, exc)
            failure = failure or exc
            continue
        if out is not None:
            return out, failure
    return None, failure


class _OutOfTime(RuntimeError):
    """The deadline passed before this provider was asked."""


_turn_deadline: ContextVar[Optional[float]] = ContextVar("turn_deadline", default=None)


@contextmanager
def turn_budget(seconds: float) -> Iterator[None]:
    """The model steps inside share ``seconds``: a provider that hangs took its whole wait again
    at every step and every fallback. A tool is never cut; past the time no step is started."""
    token = _turn_deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _turn_deadline.reset(token)


def step_time_left() -> Optional[float]:
    """Seconds left in the turn's budget, None outside one; raises when they are over."""
    deadline = _turn_deadline.get()
    return None if deadline is None else _left(deadline)


def _left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left < 1:
        raise _OutOfTime("no time left")
    return left


def _within(deadline: Optional[float], opts: Dict[str, Any]) -> Dict[str, Any]:
    """``opts`` with the time left before ``deadline``, or before the turn's (`turn_budget`), as
    the call's timeout (neither: as given)."""
    deadline = min((d for d in (deadline, _turn_deadline.get()) if d is not None), default=None)
    if deadline is None:
        return opts
    left = _left(deadline)
    return {**opts, "timeout": min(left, opts.get("timeout") or DEFAULT_CHAT_TIMEOUT_S)}


def _sendable(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What only the Responses API reads (`_items`) is never sent to chat completions."""
    return [{k: v for k, v in m.items() if not k.startswith("_")} for m in messages]


def primary(messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
            on_text: Optional[Callable[[str], None]] = None, *, model_hint: Optional[str] = None,
            deadline: Optional[float] = None, until_tool: bool = False) -> Reply:
    """One model step on the chat deployment alone (``model_hint``: another deployment), raising
    when it fails: `complete` falls back from it, the light step (`router`) hands off instead.
    ``until_tool`` streams even with no one watching the text, to stop at the first tool call
    (`_from_stream`)."""
    messages = _sendable(messages)
    opts = _within(deadline, {"model_hint": model_hint} if model_hint else {})
    if on_text is not None or until_tool:
        return _from_stream(_primary(messages, tools, stream=True, **opts),
                            on_text or (lambda _text: None), until_tool)
    return _whole(_primary(messages, tools, stream=False, **opts).choices[0])


def complete(messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
             on_text: Optional[Callable[[str], None]] = None, *,
             deadline: Optional[float] = None) -> Optional[Reply]:
    """One model step, or None when every provider failed (an empty reply that says so when it was
    a content filter that refused the messages, `Reply.refused`). ``deadline`` (`time.monotonic`)
    bounds the whole chain: each provider waits only what is left, none starts past it."""
    try:
        return primary(messages, tools, on_text, deadline=deadline)
    except Exception as exc:  # noqa: BLE001 — provider boundary; fall back below
        from app.integrations import openai_client
        if not openai_client.azure_is_primary():
            logger.error("[brain] model failed (OpenAI direct is the primary, no fallback): %s",
                         exc)
            return _refusal(exc)
        first = exc
        logger.warning("[brain] primary model failed, trying the fallback deployment: %s", exc)
    messages = _sendable(messages)
    # The larger Azure deployment streams as the primary did; OpenAI direct answers whole.
    streamed = on_text is not None
    reply, failure = _first((
        ("fallback deployment", lambda: _parsed(
            _azure_fallback(messages, tools, streamed, **_within(deadline, {})), on_text)),
        ("OpenAI direct", lambda: _parsed(
            _openai_direct(messages, tools, **_within(deadline, {})), None))))
    if reply is None:
        reply = _refusal(first, failure)
        if reply is None:
            logger.error("[brain] every model failed")
        else:
            logger.info("[brain] a content filter refused the turn and no other model took it")
    return reply


def _refusal(*failures: Optional[BaseException]) -> Optional[Reply]:
    """The reply of a turn no model would read, None when that is not why they failed."""
    why = [w for w in map(refused_for, failures) if w]
    return Reply(refused=SELF_HARM if SELF_HARM in why else OTHER) if why else None


def answer(messages: List[Dict[str, Any]], *, max_tokens: int, temperature: float,
           response_format: Optional[Dict[str, Any]] = None,
           tools: Optional[List[Dict[str, Any]]] = None,
           model_hint: Optional[str] = None, budget: Optional[float] = None) -> Any:
    """One whole answer as chat completions gives it, for a call outside a reply's loop
    (`background.call`): the primary (``model_hint`` a deployment of its own), then the same
    providers `complete` falls back to. ``budget`` bounds them all together, the primary taking
    `PRIMARY_SHARE` of it so a hung one leaves the next its time (none: each waits its own).
    Raises the primary's failure when none answered."""
    from app.integrations import openai_client

    opts = {"max_tokens": max_tokens, "temperature": temperature, "response_format": response_format}
    others = openai_client.azure_is_primary()
    first = {} if budget is None else {"timeout": budget * PRIMARY_SHARE if others else budget}
    deadline = None if budget is None else time.monotonic() + budget

    def rest() -> Dict[str, Any]:
        return opts if deadline is None else {**opts, "timeout": _left(deadline)}

    calls = [("primary model", lambda: openai_client.chat_fn()(
        messages=messages, tools=tools, model_hint=model_hint, **opts, **first))]
    if others:
        calls += [("fallback deployment", lambda: _azure_fallback(messages, tools, False, **rest())),
                  ("OpenAI direct", lambda: _openai_direct(messages, tools, **rest()))]
    out, failure = _first(calls, " outside a turn")
    if out is None:
        raise failure
    return out
