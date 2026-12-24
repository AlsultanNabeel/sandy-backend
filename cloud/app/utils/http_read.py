"""A plain HTTP call to an outside service that ends in its whole time, the one place for it.

`requests`' own `timeout` is for each piece: a service that sends a byte now and then holds the
thread for hours, and a trickle of an answer is what a weak line looks like. Here the whole call,
the wait for the answer and every piece of its body, ends by ``within`` seconds, or raises
`requests.Timeout`; a line cut half way raises `requests.ConnectionError`. Both are
`requests.RequestException`, which the callers already handle.

The model's SDK client is httpx, with the same timeout for each piece: `sdk_http` gives it one
whose answer, when it is not streamed, ends within the call's own timeout, one more piece at most.
A streamed answer is a trickle by its nature and keeps the timeout for each piece. Gemini's SDK
client (google-genai) and APNs' are httpx too: `whole_time_http` gives them the same.
"""

from __future__ import annotations

import json
import time

import httpx
import requests
import urllib3

CONNECT_S = 5.0
# Big enough for a picture in base64; a body past it is cut there (`read`) or refused (`call`).
MAX_BYTES = 20_000_000
_PIECE = 64_000


def call(method: str, url: str, *, within: float, max_bytes: int = MAX_BYTES,
         **kwargs) -> requests.Response:
    """The answer with its whole body read, all of it within ``within`` seconds; a body over
    ``max_bytes`` is a `requests.ConnectionError`, never half a JSON. ``kwargs`` go to `requests`
    (headers, json, params, allow_redirects)."""
    until = time.monotonic() + within
    resp = requests.request(method, url, stream=True,
                            timeout=(min(CONNECT_S, within), within), **kwargs)
    with resp:
        body = read(resp, until, max_bytes + 1)
    if len(body) > max_bytes:
        raise requests.ConnectionError(f"the answer is over {max_bytes} bytes")
    resp._content = body  # what `.json()`, `.text` and `.content` read
    resp._content_consumed = True
    return resp


def read(resp: requests.Response, until: float, max_bytes: int) -> bytes:
    """A streamed answer's body, at most ``max_bytes`` of it, read by ``until``
    (`time.monotonic`); `requests.Timeout` past it."""
    body = bytearray()
    sock = _socket(resp)
    try:
        while len(body) < max_bytes:
            left = until - time.monotonic()
            if left <= 0:
                raise requests.Timeout("the answer did not come in time")
            if sock is not None:
                sock.settimeout(left)
            chunk = resp.raw.read1(min(_PIECE, max_bytes - len(body)), decode_content=True)
            if not chunk:
                break
            body += chunk
    except (urllib3.exceptions.ReadTimeoutError, TimeoutError) as exc:
        raise requests.Timeout("the answer did not come in time") from exc
    except (urllib3.exceptions.HTTPError, OSError) as exc:
        raise requests.ConnectionError("the line broke during the answer") from exc
    return bytes(body)


def _socket(resp: requests.Response):
    """The answer's socket, so each read waits only for the time left; None when the response
    is not on one (a test's fake), and then the time is checked between pieces."""
    try:
        return resp.raw._fp.fp.raw._sock
    except AttributeError:
        return None


def sdk_http() -> httpx.Client:
    """The http client for an OpenAI client: the SDK's own settings, and an answer that is not
    streamed ends within the request's timeout (`httpx.ReadTimeout`, the SDK's
    `APITimeoutError`)."""
    from openai import DefaultHttpxClient
    from openai._constants import DEFAULT_CONNECTION_LIMITS
    # A transport given takes the pool's limits with it: the SDK's own, kept.
    return DefaultHttpxClient(transport=_WholeTime(limits=DEFAULT_CONNECTION_LIMITS))


def whole_time_http(*, http2: bool = False, **kwargs) -> httpx.Client:
    """An httpx client (a Gemini client's `httpx_client`, APNs' own) whose answer, when it is not
    streamed, ends within the request's timeout (`httpx.ReadTimeout`). ``kwargs`` go to the client."""
    return httpx.Client(transport=_WholeTime(http2=http2), **kwargs)


class _WholeTime(httpx.HTTPTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        within = (request.extensions.get("timeout") or {}).get("read")
        until = None if within is None else time.monotonic() + within
        resp = super().handle_request(request)
        if until is not None and not _streamed(request):
            resp.stream = _Until(resp.stream, until, request)
        return resp


def _streamed(request: httpx.Request) -> bool:
    # Gemini streams on its own address (`:streamGenerateContent?alt=sse`), not by a key.
    if ":stream" in request.url.path or request.url.params.get("alt") == "sse":
        return True
    try:
        return bool(json.loads(request.content or b"{}").get("stream"))
    except (ValueError, AttributeError, httpx.RequestNotRead):
        return False


class _Until(httpx.SyncByteStream):
    def __init__(self, inner, until: float, request: httpx.Request):
        self._inner, self._until, self._request = inner, until, request

    def __iter__(self):
        for chunk in self._inner:
            if time.monotonic() > self._until:
                raise httpx.ReadTimeout("the answer did not come in time", request=self._request)
            yield chunk

    def close(self) -> None:
        self._inner.close()
