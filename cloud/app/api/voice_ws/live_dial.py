"""Opening Gemini Live for a call: the first model that really takes audio, with the settings it
accepts, bounded in time, and a refusal told apart (the account's quota or key, the network, the
model)."""

from __future__ import annotations

import asyncio
import re
import threading
from typing import Any, Dict, Optional

from app.api.voice_ws._config import (
    _CHARS_PER_TOKEN, _TALK_KEPT_TOKENS, _TALK_MAX_TOKENS, discover_live_models, live_model_candidates,
    logger, pinned_live_model, refused, remember_refusal,
)
from app.utils import timed

# Opening a Live connection, and any one send to it, may take at most this long; the whole walk
# through the models, the listing too, `_CONNECT_S`.
_DIAL_TIMEOUT_S = 15.0
_SEND_TIMEOUT_S = 10.0
_CONNECT_S = 30.0


class _BoundedSession:
    """A Live session whose every send is bounded: a stalled Gemini socket ends the bridge
    with a TimeoutError instead of holding it for ever."""

    def __init__(self, session):
        self._session = session

    def __getattr__(self, name):
        attr = getattr(self._session, name)
        if not (name.startswith("send") and callable(attr)):
            return attr

        async def bounded(*args, **kwargs):
            return await timed.wait_for(attr(*args, **kwargs), _SEND_TIMEOUT_S)
        return bounded


# How long a refusal (a close frame arriving later) gets before a candidate counts as good.
_PROBE_SETTLE_S = 0.6
# Not the model's answer but the account's or the network's: the next candidate would fail
# the same way, after another wait. The walk stops, and the caller is told which.
_QUOTA_RE = re.compile(r"\b429\b|RESOURCE_EXHAUSTED|quota", re.IGNORECASE)
_KEY_RE = re.compile(r"\b40[13]\b|PERMISSION_DENIED|UNAUTHENTICATED|API key not valid|"
                     r"API_KEY_INVALID", re.IGNORECASE)
# The frame each of those ends the call with: our key refused is our fault (`server_error`).
_REFUSAL_FRAME = {"quota": "live_quota", "key": "server_error", "timeout": "live_timeout"}
# No thinking before she speaks: it held the first sound back six and a half seconds
# (3.7 without). Each line says it its own way: the 2.5 native-audio models take a zero
# budget, the 3.x line refuses a budget at the first frame («1007 Thinking budget is not
# supported for this model») and takes the lowest level instead. A model that refuses
# either is dialled again with none, and remembered on the pinned model's row
# (`_config.remember_refusal`), so a restart does not pay that dial again.
_THINKING_RE = re.compile(r"thinking", re.IGNORECASE)
# The speech language (`speech_lang.LANGUAGE_CODE`) the same way: Google documents no support
# for it on the native-audio models, so one that refuses it is dialled again without it.
_LANGUAGE_RE = re.compile(r"language", re.IGNORECASE)


def _compression(types, instruction: str, tools):
    """The sliding window for this call: its fixed part (the instruction and the tools'
    declarations, never dropped) plus `_TALK_MAX_TOKENS` of talk sets off a cut, which keeps
    the fixed part and `_TALK_KEPT_TOKENS` of the latest talk."""
    import json

    chars = len(instruction or "")
    for tool in tools or []:
        for decl in tool.function_declarations or []:
            chars += len(json.dumps(decl.model_dump(exclude_none=True, mode="json"),
                                    ensure_ascii=False))
    fixed = int(chars / _CHARS_PER_TOKEN)
    logger.info("[voice_ws] context: about %d tokens fixed, cut at %d, %d kept",
                fixed, fixed + _TALK_MAX_TOKENS, fixed + _TALK_KEPT_TOKENS)
    return types.ContextWindowCompressionConfig(
        trigger_tokens=fixed + _TALK_MAX_TOKENS,
        sliding_window=types.SlidingWindow(target_tokens=fixed + _TALK_KEPT_TOKENS))


def _thinking_for(model: str):
    """The thinking setting this Live model accepts, or None to send none."""
    from google.genai import types

    if refused("thinking", model):
        return None
    if model.startswith("gemini-3"):
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL,
                                    include_thoughts=False)
    if model.startswith("gemini-2.5"):
        return types.ThinkingConfig(thinking_budget=0, include_thoughts=False)
    return None


def _config_for(config, model: str):
    """The call's settings with this model's thinking (and no speech language for a model
    that refused it), the caller's copy left as it was."""
    if config is None:
        return None
    update: Dict[str, Any] = {"thinking_config": _thinking_for(model)}
    if refused("language", model) and config.speech_config is not None:
        update["speech_config"] = config.speech_config.model_copy(
            update={"language_code": None})
    return config.model_copy(update=update)


def _refused_setting(model: str, dialled, exc: BaseException) -> bool:
    """The model refused one of our settings, not audio: it is remembered, for the same
    model to be dialled again without it."""
    if dialled is None:
        return False
    text = str(exc)
    if dialled.thinking_config is not None and _THINKING_RE.search(text):
        remember_refusal("thinking", model)
        return True
    speech = dialled.speech_config
    if speech is not None and speech.language_code and _LANGUAGE_RE.search(text):
        remember_refusal("language", model)
        return True
    return False


def _live_refusal(exc: Optional[BaseException]) -> str:
    """`quota`, `key` or `timeout` when Gemini's refusal is not about the model, else ''."""
    if exc is None:
        return ""
    if isinstance(exc, TimeoutError):
        return "timeout"
    code = getattr(exc, "code", None)
    text = str(exc)
    if code == 429 or _QUOTA_RE.search(text):
        return "quota"
    if code in (401, 403) or _KEY_RE.search(text):
        return "key"
    return ""


async def _open_live_session(client, config, only: str = ""):
    """Open the first Live model that actually accepts audio, or with ``only`` that model alone
    (a resumed session: its handle opens on the model that made it and no other).

    connect() succeeding proves nothing (1007 arrives at the first audio frame), so
    each candidate is probed with real silence. Returns ``(cm, session,
    model_name, last_error)``; the manager is entered here once and the caller
    must ``__aexit__`` it.
    """
    from google.genai import types

    silence = types.Blob(data=b"\x00\x00" * 160, mime_type="audio/pcm;rate=16000")
    trusted = pinned_live_model()
    last_error: Exception | None = None

    # Known names first; discovery (a ~700 ms models.list()) runs only once they all refused.
    tried: set[str] = set()
    queue = [only] if only else list(live_model_candidates())
    asked = bool(only)
    loop = asyncio.get_running_loop()
    until = loop.time() + _CONNECT_S

    def within(step: float) -> float:
        if until - loop.time() <= 0:
            raise TimeoutError("the Live models did not answer in time")
        return min(step, until - loop.time())
    while True:
        if not queue:
            if asked:
                break
            asked = True
            # A blocking HTTP call: off the loop that relays the device's audio.
            try:
                found = await timed.wait_for(loop.run_in_executor(
                    None, discover_live_models, client), within(_DIAL_TIMEOUT_S))
            except TimeoutError as exc:
                return None, None, "", exc
            queue = [n for n in found if n not in tried]
            if not queue:
                break
        candidate = queue.pop(0)
        if candidate in tried:
            continue
        tried.add(candidate)
        dialled = _config_for(config, candidate)
        try:
            within(_DIAL_TIMEOUT_S)
        except TimeoutError as exc:
            return None, None, "", exc
        probe = client.aio.live.connect(model=candidate, config=dialled)
        try:
            # A dial that hangs (Google or the network) is bounded, not waited on for ever.
            session = await timed.wait_for(probe.__aenter__(), within(_DIAL_TIMEOUT_S))
            await timed.wait_for(session.send_realtime_input(audio=silence),
                                   within(_SEND_TIMEOUT_S))
            if candidate != trusted:
                # A model a real session already proved skips the wait (unpinned if it fails).
                await asyncio.sleep(_PROBE_SETTLE_S)
                await timed.wait_for(session.send_realtime_input(audio=silence),
                                       within(_SEND_TIMEOUT_S))
        except Exception as exc:  # noqa: BLE001 — any refusal means "try the next"
            last_error = exc
            refusal = _live_refusal(exc)
            logger.warning("[voice_ws] live model %s refused%s: %r", candidate,
                           f" ({refusal})" if refusal else "", exc)
            # A refused candidate may hold an open socket; close it (without
            # passing the exception, which would raise a bogus RuntimeError).
            try:
                await probe.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001 — already failing; nothing to add
                logger.debug("[voice_ws] probe close failed", exc_info=True)
            if refusal:
                break
            if _refused_setting(candidate, dialled, exc):
                # Refused for a setting, not for audio: the same model again, without it.
                tried.discard(candidate)
                queue.insert(0, candidate)
            continue
        return probe, session, candidate, None
    return None, None, "", last_error


_live_client_lock = threading.Lock()
_live_client_kept: tuple = (None, None, None)   # (factory, key, client)


def _live_client(api_key: str):
    """One genai client a worker, shared by every call. It holds only the key: each call's
    config goes to its own `live.connect`, which opens its own socket, and `models.list`
    uses the client's thread-safe sync transport. A client a call was a new pair of HTTP
    pools and TLS contexts (a few MB) for the life of the call. A changed key (or a
    test's fake `genai.Client`) builds a new one."""
    global _live_client_kept
    from google import genai

    factory = genai.Client
    with _live_client_lock:
        kept_factory, kept_key, client = _live_client_kept
        if client is None or kept_factory is not factory or kept_key != api_key:
            client = factory(api_key=api_key)
            _live_client_kept = (factory, api_key, client)
        return client
