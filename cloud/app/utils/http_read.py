"""A plain HTTP call to an outside service that ends in its whole time, the one place for it.

`requests`' own `timeout` is for each piece: a service that sends a byte now and then holds the
thread for hours, and a trickle of an answer is what a weak line looks like. Here the whole call,
the wait for the answer and every piece of its body, ends by ``within`` seconds, or raises
`requests.Timeout`; a line cut half way raises `requests.ConnectionError`. Both are
`requests.RequestException`, which the callers already handle.
"""

from __future__ import annotations

import time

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
