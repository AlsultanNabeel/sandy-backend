"""OpenAI / Azure OpenAI chat completion (Azure first) behind a circuit breaker.

`chat_fn()` is the process's one chat client (built on first use, C4);
`openai_direct_client()` is the fallback when Azure fails.
"""

import functools
import logging
import os
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional

import httpx

from app.utils import http_read
from app.utils.circuit_breaker import CircuitBreaker, CircuitOpenError

logger = logging.getLogger(__name__)

_cb = CircuitBreaker(name="openai", failure_threshold=5, recovery_timeout=60.0)
# The fallback deployment's own: the first one's failures must not shut its way out.
_cb_fallback = CircuitBreaker(name="openai-fallback", failure_threshold=5, recovery_timeout=60.0)
# The Responses API's own: its failures fall to chat completions, never shut them.
_cb_responses = CircuitBreaker(name="openai-responses", failure_threshold=5, recovery_timeout=60.0)

# Hang ceiling when the caller passes no timeout.
DEFAULT_CHAT_TIMEOUT_S = float(os.getenv("OPENAI_CHAT_TIMEOUT_S", "15"))


def _chat_client_and_model(
    openai_client: Any,
    azure_openai_client: Optional[Any] = None,
    openai_model: Optional[str] = None,
    azure_chat_deployment: Optional[str] = None,
    model_hint: Optional[str] = None,
) -> tuple:
    if azure_openai_client is not None:
        model_name = model_hint or azure_chat_deployment or openai_model
        return azure_openai_client, model_name

    model_name = model_hint or openai_model
    return openai_client, model_name


def create_chat_completion(
    messages: List[Dict[str, Any]],
    openai_client: Any,
    azure_openai_client: Optional[Any] = None,
    openai_model: Optional[str] = None,
    azure_chat_deployment: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: int = 500,
    response_format: Optional[Dict[str, Any]] = None,
    model_hint: Optional[str] = None,
    timeout: Optional[float] = None,
    stream: bool = False,
    tools: Optional[List[Dict[str, Any]]] = None,
    breaker: Optional[CircuitBreaker] = None,
) -> Any:
    """Unified chat completion with Azure-first routing and circuit breaker."""
    client, model_name = _chat_client_and_model(
        openai_client=openai_client,
        azure_openai_client=azure_openai_client,
        openai_model=openai_model,
        azure_chat_deployment=azure_chat_deployment,
        model_hint=model_hint,
    )

    kwargs: Dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format is not None:
        kwargs["response_format"] = response_format
    kwargs["timeout"] = timeout if timeout is not None else DEFAULT_CHAT_TIMEOUT_S
    if stream:
        kwargs["stream"] = True
        # The last chunk then carries the tokens of the whole answer.
        kwargs["stream_options"] = {"include_usage": True}
    if tools:
        kwargs["tools"] = tools

    provider = "azure" if client is azure_openai_client and client is not None else "openai"
    t0 = time.perf_counter()
    breaker = breaker or _cb
    try:
        resp = (breaker.open if stream else breaker.call)(_create_chat_adapting, client, kwargs)
    except CircuitOpenError:
        raise RuntimeError("[OpenAI] Circuit OPEN — AI service temporarily unavailable")
    if stream:
        return _CountingStream(resp, breaker, provider, str(model_name or ""), t0)
    # Priced by the model that answered: an Azure deployment has a name of its own.
    _note_usage(provider, str(getattr(resp, "model", None) or model_name or ""),
                getattr(resp, "usage", None), t0)
    return resp


def _note_usage(provider: str, model: str, usage: Any, t0: float) -> None:
    """The call's tokens into the turn's trace, if one is being kept."""
    from app.features import trace_store

    trace_store.note_usage(provider, model, usage, ms=(time.perf_counter() - t0) * 1000)


def _as_sdk_errors(stream: Any) -> Iterator[Any]:
    """The items of an SDK stream. A line that hangs or breaks in the middle of one comes out of
    the SDK as httpx's own error, not as the `OpenAIError` it makes of the same thing before the
    first piece: made one here, so whoever goes to the next model on that error does on this."""
    from openai import APIConnectionError, APITimeoutError
    try:
        for item in stream:
            yield item
    except httpx.HTTPError as exc:
        request = getattr(exc, "_request", None) or httpx.Request("POST", "https://model.invalid")
        if isinstance(exc, httpx.TimeoutException):
            raise APITimeoutError(request=request) from exc
        raise APIConnectionError(message="the line broke during the answer", request=request) from exc


class _CountingStream:
    """The chunks of ``stream``, each answer's tokens noted from its last chunk. ``close`` is for a
    reader that stops early (the light step at its first tool call): the little that is left is
    read off its thread, for the tokens in the last chunk, then the HTTP stream is closed."""

    def __init__(self, stream: Any, breaker: CircuitBreaker, provider: str, model: str, t0: float) -> None:
        self._stream, self._breaker = stream, breaker
        self._provider, self._model, self._t0 = provider, model, t0
        self._counted = False

    def __iter__(self) -> Iterator[Any]:
        for chunk in self._breaker.watched(_as_sdk_errors(self._stream)):
            self._count(chunk)
            yield chunk

    def _count(self, chunk: Any) -> None:
        usage = getattr(chunk, "usage", None)
        if usage is not None:
            self._counted = True
            _note_usage(self._provider, str(getattr(chunk, "model", None) or self._model),
                        usage, self._t0)

    def close(self) -> None:
        if self._counted:
            self._shut()
            return
        from app.utils.thread_pool import submit_background
        submit_background(self._rest, _label="stream_rest")

    def _rest(self) -> None:
        try:
            for chunk in self._stream:
                self._count(chunk)
        finally:
            self._shut()

    def _shut(self) -> None:
        close = getattr(self._stream, "close", None)
        if close is not None:
            close()


# Scanned by name so 'error' in the error repr is never mistaken for a param.
_TUNABLE_PARAMS = (
    "max_tokens", "max_completion_tokens", "temperature", "top_p",
    "frequency_penalty", "presence_penalty", "logprobs", "tool_choice",
    "reasoning_effort", "stream_options",
)


def _rejected_param(exc: Exception) -> Optional[str]:
    param = getattr(exc, "param", None)
    if param:
        return str(param)
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error")
        param = (err.get("param") if isinstance(err, dict) else None) or body.get("param")
        if param:
            return str(param)
    msg = str(exc)
    for name in _TUNABLE_PARAMS:
        if f"'{name}'" in msg:
            return name
    return None


# Params each model refused, learned once per process to avoid a 400 round trip per call.
_ADAPTED: Dict[str, Dict[str, Optional[str]]] = {}


def _apply_known_quirks(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    for param, renamed in _ADAPTED.get(str(kwargs.get("model", "")), {}).items():
        if param in kwargs:
            value = kwargs.pop(param)
            if renamed:
                kwargs[renamed] = value
    return kwargs


def _create_chat_adapting(client: Any, kwargs: Dict[str, Any]) -> Any:
    kwargs = _apply_known_quirks(dict(kwargs))
    quirks = _ADAPTED.setdefault(str(kwargs.get("model", "")), {})
    _protected = {"model", "messages", "tools"}
    for _ in range(4):
        try:
            return client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001
            param = _rejected_param(exc)
            if param == "max_tokens" and "max_tokens" in kwargs:
                kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
                quirks["max_tokens"] = "max_completion_tokens"
                continue
            if param and param in kwargs and param not in _protected:
                kwargs.pop(param)
                # Only a knob the model does not have is remembered. Another (`response_format`) may
                # be one bad value of this call: remembered, it turned JSON off for everyone.
                if param in _TUNABLE_PARAMS:
                    quirks[param] = None
                logger.info("[openai] %s rejects %s — dropped%s", kwargs.get("model"), param,
                            " from now on" if param in quirks else " for this call")
                continue
            raise
    return client.chat.completions.create(**kwargs)


def make_chat_completion_fn(
    openai_client: Any,
    azure_openai_client: Optional[Any] = None,
    openai_model: Optional[str] = None,
    azure_chat_deployment: Optional[str] = None,
    breaker: Optional[CircuitBreaker] = None,
) -> Callable[..., Any]:
    """`create_chat_completion` with whom it asks already settled."""
    return functools.partial(create_chat_completion, openai_client=openai_client,
                             azure_openai_client=azure_openai_client, openai_model=openai_model,
                             azure_chat_deployment=azure_chat_deployment, breaker=breaker)


_chat_fn: Optional[Callable[..., Any]] = None
_fallback_fn: Optional[Callable[..., Any]] = None
_responses_client: Any = None
_direct_client: Any = None
_clients_lock = threading.Lock()


def chat_fn() -> Callable[..., Any]:
    """The shared chat-completion callable (Azure first, OpenAI direct second).

    Raises ConfigError with neither configured; the app refuses to boot without
    one (`config.validate_config`), so this only happens in a bare test.
    """
    global _chat_fn
    if _chat_fn is not None:
        return _chat_fn
    from openai import AzureOpenAI, OpenAI

    from app.config import (
        AZURE_OPENAI_API_KEY, AZURE_OPENAI_API_VERSION, AZURE_OPENAI_CHAT_DEPLOYMENT,
        AZURE_OPENAI_ENDPOINT, OPENAI_API_KEY, OPENAI_MODEL,
    )
    from app.errors import ConfigError

    with _clients_lock:
        if _chat_fn is not None:
            return _chat_fn
        azure = None
        if AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY and AZURE_OPENAI_CHAT_DEPLOYMENT:
            # max_retries=0: the SDK's retry-on-timeout would multiply every deadline.
            azure = AzureOpenAI(azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY,
                                api_version=AZURE_OPENAI_API_VERSION, max_retries=0,
                                http_client=http_read.sdk_http())
        direct = (OpenAI(api_key=OPENAI_API_KEY, max_retries=0, http_client=http_read.sdk_http())
                  if OPENAI_API_KEY else None)
        if azure is None and direct is None:
            raise ConfigError("[openai] no OpenAI/Azure credentials configured")
        _chat_fn = make_chat_completion_fn(
            openai_client=direct or azure, azure_openai_client=azure,
            openai_model=OPENAI_MODEL, azure_chat_deployment=AZURE_OPENAI_CHAT_DEPLOYMENT)
        return _chat_fn


def fallback_fn() -> Optional[Callable[..., Any]]:
    """The larger Azure deployment (`AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT`), behind a breaker
    of its own; None when it is not set or Azure is not configured."""
    global _fallback_fn
    if _fallback_fn is not None:
        return _fallback_fn
    from openai import AzureOpenAI

    from app import config

    if not (config.AZURE_OPENAI_ENDPOINT and config.AZURE_OPENAI_API_KEY
            and config.AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT):
        return None
    if config.AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT == config.AZURE_OPENAI_CHAT_DEPLOYMENT:
        # The same deployment again is the same failure twice, billed twice.
        return None
    with _clients_lock:
        if _fallback_fn is None:
            azure = AzureOpenAI(azure_endpoint=config.AZURE_OPENAI_ENDPOINT,
                                api_key=config.AZURE_OPENAI_API_KEY,
                                api_version=config.AZURE_OPENAI_API_VERSION, max_retries=0,
                                http_client=http_read.sdk_http())
            _fallback_fn = make_chat_completion_fn(
                openai_client=azure, azure_openai_client=azure,
                azure_chat_deployment=config.AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT,
                breaker=_cb_fallback)
        return _fallback_fn


def responses_client() -> Any:
    """Azure's Responses API (its v1 path, `brain/responses.py`), or None when Azure or
    `SANDY_RESPONSES_DEPLOYMENT` is not set."""
    global _responses_client
    from app import config

    if not (config.AZURE_OPENAI_ENDPOINT and config.AZURE_OPENAI_API_KEY
            and config.SANDY_RESPONSES_DEPLOYMENT):
        return None
    if _responses_client is None:
        from openai import OpenAI
        with _clients_lock:
            if _responses_client is None:
                # max_retries=0, as for chat: a retry would multiply every deadline.
                _responses_client = OpenAI(
                    base_url=config.AZURE_OPENAI_ENDPOINT.rstrip("/") + "/openai/v1/",
                    api_key=config.AZURE_OPENAI_API_KEY, max_retries=0,
                    timeout=DEFAULT_CHAT_TIMEOUT_S * 2, http_client=http_read.sdk_http())
    return _responses_client


def create_response(**kwargs: Any) -> Any:
    """One Responses API call behind its own breaker (twice the chat deadline: it thinks)."""
    if kwargs.get("stream"):
        return _cb_responses.watched(
            _as_sdk_errors(_cb_responses.open(responses_client().responses.create, **kwargs)))
    return _cb_responses.call(responses_client().responses.create, **kwargs)


def azure_is_primary() -> bool:
    """Whether `chat_fn` goes to Azure. Without it the primary already is OpenAI direct, so
    `openai_direct_client` is no fallback, only the same call again."""
    from app.config import (
        AZURE_OPENAI_API_KEY, AZURE_OPENAI_CHAT_DEPLOYMENT, AZURE_OPENAI_ENDPOINT,
    )

    return bool(AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY and AZURE_OPENAI_CHAT_DEPLOYMENT)


def openai_direct_client() -> Any:
    """OpenAI with its own key and a deadline, or None without a key."""
    global _direct_client
    if _direct_client is None:
        from app.config import OPENAI_API_KEY
        if not OPENAI_API_KEY:
            return None
        from openai import OpenAI
        _direct_client = OpenAI(api_key=OPENAI_API_KEY, max_retries=0,
                                timeout=DEFAULT_CHAT_TIMEOUT_S, http_client=http_read.sdk_http())
    return _direct_client
