"""The client of the Model Context Protocol: one outside service's tools, listed and called.

One client for every service that speaks the protocol (`features/connections.py` holds whose it
is and his sign-in; `integrations/mcp_auth.py` signs him in). Two eras of it are spoken:

  2026-07-28   every request stands alone and carries its version and what we can do in `_meta`
  before it    a handshake first (`initialize`), and a session id on what follows

A server is asked in the new way first (`Client.meet`), and in the old one when it does not know
it; the caller keeps which one (`era`), so it is asked once.

An address here may be one he typed, so every request goes only over https, to a public address
looked up and checked before it is opened (`send`, as a page read is), and a redirect is never
followed: his token goes to the address he connected and nowhere else.

What a server answers is outside words: this file reads its shape, never its meaning.
"""

from __future__ import annotations

import base64
import json
import re
import time
from typing import Any, Dict, List, Mapping, NamedTuple, Optional
from urllib.parse import urlsplit

import requests

from app.features import web_page
from app.utils import http_read

NEW, OLD = "2026-07-28", "2025-11-25"
_META = "io.modelcontextprotocol/"
_CLIENT = {"name": "Sandy", "version": "1"}
# Everything a `Client` does, all its requests together: a call's tool has `TOOL_TIMEOUT_S`.
CALL_S = 16.0
MAX_BYTES = 4_000_000
# A service's tools, at most, over at most this many pages of its list.
MAX_TOOLS = 100
MAX_PAGES = 5
# The errors only a server of the new era gives: it knows the way we asked.
_NEW_ERRORS = (-32020, -32021, -32022)
_NO_SUCH_METHOD = -32601
_TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_SENTINEL = re.compile(r"=\?base64\?.*\?=", re.S)


class McpError(Exception):
    """Why a service did not do it, by ``code``:

      bad_url       not an address we open (not https, not public, a blocked site)
      unreachable   it did not answer, and nothing reached it
      unsure        the line broke or the time ran out after the call was sent: it may be done
      sign_in       it wants a sign-in, or the one we have is no longer good (`challenge`)
      forbidden     the sign-in does not cover this
      busy          too many requests, or it is down for now
      refused       it answered no; ``said`` is its own words
      protocol      what it answered is not the protocol
    """

    def __init__(self, code: str, said: str = "", challenge: str = ""):
        super().__init__(code)
        self.code, self.said, self.challenge = code, said, challenge


class Answer(NamedTuple):
    status: int
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        try:
            return json.loads(self.body or b"null")
        except ValueError:
            return None


def checked(url: str) -> str:
    """``url`` as it will be opened: https, no name or password, no blocked site."""
    try:
        url = web_page.check_url(url)
    except web_page.PageError:
        raise McpError("bad_url") from None
    if urlsplit(url).scheme != "https":
        raise McpError("bad_url")
    return url


def _never_sent(exc: requests.RequestException) -> bool:
    """Whether the request failed before anything of it left (no connection was made)."""
    reason = getattr(exc.args[0] if exc.args else None, "reason", None)
    return isinstance(exc, (requests.ConnectTimeout, requests.exceptions.SSLError)) or \
        type(reason).__name__ in ("NewConnectionError", "ConnectTimeoutError")


def send(method: str, url: str, *, within: float = CALL_S, enough=None, **kwargs) -> Answer:
    """One request to an outside address, checked and answered whole, or `McpError`. ``kwargs`` go
    to `requests` (headers, json, data, auth)."""
    url = checked(url)
    until = time.monotonic() + within
    try:
        addresses = web_page._public(urlsplit(url).hostname or "")
    except web_page.PageError as exc:
        raise McpError("bad_url" if exc.code == "private" else "unreachable") from None
    try:
        with http_read.open_at(url, addresses, method=method,
                               timeout=(min(http_read.CONNECT_S, within), within), **kwargs) as resp:
            streamed = "text/event-stream" in resp.headers.get("Content-Type", "")
            body = http_read.read(resp, until, MAX_BYTES + 1, enough if streamed else None)
            if len(body) > MAX_BYTES:
                raise McpError("protocol")
            return Answer(resp.status_code, resp.headers, body)
    except requests.RequestException as exc:
        raise McpError("unreachable" if _never_sent(exc) else "unsure") from exc


def _events(body: bytes) -> List[Dict[str, Any]]:
    """The messages of an event stream, those that came whole."""
    out = []
    for event in re.split(r"\r?\n\r?\n", body.decode("utf-8", "replace"))[:-1]:
        data = "\n".join(line[5:].removeprefix(" ") for line in event.splitlines() if line.startswith("data:"))
        try:
            message = json.loads(data) if data else None
        except ValueError:
            continue
        if isinstance(message, dict):
            out.append(message)
    return out


def _reply(messages: List[Dict[str, Any]], asked: int) -> Optional[Dict[str, Any]]:
    return next((m for m in messages if m.get("id") == asked and ("result" in m or "error" in m)), None)


def _header(value: Any) -> str:
    """A value as a header carries it: as it is when it is plain, else in base64."""
    text = str(value).lower() if isinstance(value, bool) else str(value)
    plain = text.isascii() and text.isprintable() and text == text.strip()
    if plain and not _SENTINEL.fullmatch(text):
        return text
    return f"=?base64?{base64.b64encode(text.encode()).decode()}?="


def _mirrored(schema: Any, path: tuple = ()) -> Dict[str, tuple]:
    """The arguments a tool wants in headers too (`x-mcp-header`): header name to path."""
    out: Dict[str, tuple] = {}
    props = schema.get("properties") if isinstance(schema, dict) else None
    for name, spec in (props.items() if isinstance(props, dict) else ()):
        if isinstance(spec, dict):
            if "x-mcp-header" in spec:
                out[str(spec["x-mcp-header"])] = (*path, name)
            out.update(_mirrored(spec, (*path, name)))
    return out


def _param_headers(schema: Any, arguments: Dict[str, Any]) -> Dict[str, str]:
    out = {}
    for name, path in _mirrored(schema).items():
        value: Any = arguments
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        if isinstance(value, (str, int)):
            out[f"Mcp-Param-{name}"] = _header(value)
    return out


class Client:
    """One service at ``url``, asked with ``token``. ``elicits``: it may ask him about a call
    before it does it (`call` hands the question back). ``headers`` are the service's own."""

    def __init__(self, url: str, *, token: str = "", era: str = "", elicits: bool = False,
                 headers: Optional[Dict[str, str]] = None, language: str = "en", within: float = CALL_S):
        self.url, self.era, self._token, self._elicits = checked(url), era, token, elicits
        self._own = {**(headers or {}), "Accept-Language": language}
        self._session = self._agreed = ""
        self._asked = 0
        self._until = time.monotonic() + within

    # ── one request ──

    def _ask(self, method: str, params: Dict[str, Any], *,
             extra: Optional[Dict[str, str]] = None, notice: bool = False) -> Dict[str, Any]:
        """The result of one request; `McpError` for anything else."""
        within = self._until - time.monotonic()
        if within <= 0:
            raise McpError("unreachable")
        self._asked += 1
        asked = self._asked
        headers = {**self._own, **(extra or {}), "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if self.era != OLD:
            headers.update({"MCP-Protocol-Version": NEW, "Mcp-Method": method})
            can = {"elicitation": {"form": {}}} if self._elicits else {}
            params = {**params, "_meta": {f"{_META}protocolVersion": NEW, f"{_META}clientInfo": _CLIENT,
                                          f"{_META}clientCapabilities": can}}
        elif method != "initialize":
            headers["MCP-Protocol-Version"] = self._agreed
            if self._session:
                headers["Mcp-Session-Id"] = self._session
        message = {"jsonrpc": "2.0", "method": method, "params": params, **({} if notice else {"id": asked})}
        try:
            answer = send("POST", self.url, within=within, headers=headers, json=message,
                          enough=lambda body: _reply(_events(body), asked) is not None)
        except McpError as exc:
            # Only a tool's call can have done something.
            raise McpError("unreachable") if exc.code == "unsure" and method != "tools/call" else exc
        self._session = answer.headers.get("Mcp-Session-Id", "") or self._session
        if notice and answer.status < 400:
            return {}
        return self._read(answer, asked)

    def _read(self, answer: Answer, asked: int) -> Dict[str, Any]:
        challenge = answer.headers.get("WWW-Authenticate", "")
        if answer.status == 401:
            raise McpError("sign_in", challenge=challenge)
        if answer.status == 403:
            raise McpError("forbidden", challenge=challenge)
        if answer.status == 429 or answer.status >= 500:
            raise McpError("busy")
        if "text/event-stream" in answer.headers.get("Content-Type", ""):
            reply: Any = _reply(_events(answer.body), asked)
        else:
            reply = answer.json()
        error = reply.get("error") if isinstance(reply, dict) else None
        if isinstance(error, dict):
            code = error.get("code")
            if code in _NEW_ERRORS or code == _NO_SUCH_METHOD:
                raise McpError("protocol", said=str(code))
            raise McpError("refused", said=str(error.get("message") or ""))
        result = reply.get("result") if isinstance(reply, dict) else None
        if answer.status >= 400 or not isinstance(result, dict):
            raise McpError("protocol")
        return result

    # ── meeting it ──

    def meet(self) -> str:
        """Which era it speaks, asked once and kept in ``era``; `McpError` when it is neither."""
        self.era = NEW
        try:
            if NEW in (self._ask("server/discover", {}).get("supportedVersions") or [NEW]):
                return self.era
        except McpError as exc:
            if exc.code not in ("protocol", "refused"):
                raise
        self._greet()
        return self.era

    def _greet(self) -> None:
        """The handshake of the era before."""
        self.era, self._session = OLD, ""
        said = self._ask("initialize", {"protocolVersion": OLD, "capabilities": {}, "clientInfo": _CLIENT})
        self._agreed = str(said.get("protocolVersion") or OLD)
        self._ask("notifications/initialized", {}, notice=True)

    def _ready(self) -> None:
        if not self.era:
            self.meet()
        elif self.era == OLD and not self._agreed:
            self._greet()

    # ── its tools ──

    def tools(self) -> List[Dict[str, Any]]:
        """Its tools as it lists them, those whose shape is right."""
        self._ready()
        found: List[Dict[str, Any]] = []
        cursor = None
        for _ in range(MAX_PAGES):
            page = self._ask("tools/list", {"cursor": cursor} if cursor else {})
            rows = page.get("tools")
            found += [t for t in (rows if isinstance(rows, list) else []) if _usable(t)]
            cursor = page.get("nextCursor")
            if not cursor or len(found) >= MAX_TOOLS:
                break
        return found[:MAX_TOOLS]

    def call(self, name: str, arguments: Dict[str, Any], *, schema: Any = None,
             answered: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """One tool's result as it came: ``content``, ``isError``, or, when it asks him first,
        ``resultType`` «input_required» with its question. ``answered`` is his answer to that
        question, sent with the very same arguments."""
        self._ready()
        extra = {} if self.era == OLD else {"Mcp-Name": _header(name), **_param_headers(schema, arguments)}
        return self._ask("tools/call", {"name": name, "arguments": arguments, **(answered or {})}, extra=extra)


def _usable(tool: Any) -> bool:
    if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or not tool["name"]:
        return False
    names = [n.lower() for n in _mirrored(tool.get("inputSchema"))]
    return len(names) == len(set(names)) and all(_TOKEN.fullmatch(n) for n in names)


def text_of(result: Dict[str, Any]) -> str:
    """The words of a tool's result: its text, else its structured answer."""
    rows = result.get("content")
    texts = [str(c.get("text") or "") for c in (rows if isinstance(rows, list) else [])
             if isinstance(c, dict) and c.get("type") == "text"]
    texts += [str(c["resource"].get("text") or "") for c in (rows if isinstance(rows, list) else [])
              if isinstance(c, dict) and isinstance(c.get("resource"), dict)]
    said = "\n".join(t for t in texts if t)
    if said or result.get("structuredContent") is None:
        return said
    return json.dumps(result["structuredContent"], ensure_ascii=False)
