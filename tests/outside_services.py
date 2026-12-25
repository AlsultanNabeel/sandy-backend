"""A pretend internet for the outside services: a service of the protocol of 2026-07-28 or the one
before it, and the server that signs people in, answering what `http_read.open_at` would open."""
from __future__ import annotations

import base64
import hashlib
import io
import json
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

import requests
import urllib3

from app.features import web_page
from app.integrations import mcp_client
from app.utils import http_read

NOTES = "https://notes.example.com/mcp"
DOOR = "https://login.example.com"

TOOLS = [
    {"name": "find_notes", "description": "Find notes.", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}},
    {"name": "add_note", "description": "Add a note.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}}},
]


class Internet:
    """Every request sent is kept in ``sent``; ``broken`` addresses break after they were asked."""

    def __init__(self, monkeypatch):
        self.sent: List[Dict[str, Any]] = []
        self.pages: Dict[str, Any] = {}
        self.services: Dict[str, "Service"] = {}
        self.broken: set = set()
        self.tokens: Dict[str, Any] = {"n": 0, "live": set(), "refresh": set(), "codes": {}}
        self.lasts = 3600
        monkeypatch.setattr(http_read, "open_at", self.open_at)
        monkeypatch.setattr(web_page, "_public", lambda host: ["203.0.113.7"])

    def open_at(self, url, addresses, *, method="GET", headers=None, json=None, data=None, auth=None, **_):
        asked = {"method": method, "url": url, "headers": dict(headers or {}), "json": json, "data": data, "auth": auth}
        self.sent.append(asked)
        if url in self.broken:
            raise requests.ConnectionError("the line broke")
        if url in self.services:
            return self.services[url].answer(asked)
        if url == f"{DOOR}/token":
            return self._token(data)
        found = self.pages.get(url)
        return reply(found() if callable(found) else found) if found is not None else reply({}, 404)

    def asked(self, url: str) -> List[Dict[str, Any]]:
        return [s for s in self.sent if s["url"] == url]

    # ── the server that signs people in ──

    def with_door(self, **more: Any) -> None:
        self.pages[f"{NOTES.replace('/mcp', '')}/.well-known/oauth-protected-resource/mcp"] = {
            "resource": NOTES, "authorization_servers": [DOOR], "scopes_supported": ["notes"]}
        self.pages[f"{DOOR}/.well-known/oauth-authorization-server"] = {
            "issuer": DOOR, "authorization_endpoint": f"{DOOR}/authorize", "token_endpoint": f"{DOOR}/token",
            "revocation_endpoint": f"{DOOR}/revoke", "code_challenge_methods_supported": ["S256"],
            "client_id_metadata_document_supported": True, **more}

    def signs_in(self, page: str) -> Dict[str, str]:
        """He signed in on ``page``: what his browser comes back with."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(page).query).items()}
        self.tokens["codes"]["code-1"] = q["code_challenge"]
        return {"state": q["state"], "code": "code-1"}

    def _token(self, form):
        if form["grant_type"] == "authorization_code":
            hashed = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=")
            if self.tokens["codes"].pop(form["code"], None) != hashed.decode():
                return reply({"error": "invalid_grant"}, 400)
        elif form["refresh_token"] not in self.tokens["refresh"]:
            return reply({"error": "invalid_grant"}, 400)
        self.tokens["n"] += 1
        n = self.tokens["n"]
        self.tokens["live"], self.tokens["refresh"] = {f"access-{n}"}, {f"refresh-{n}"}
        return reply({"access_token": f"access-{n}", "refresh_token": f"refresh-{n}", "token_type": "Bearer",
                      "expires_in": self.lasts})


class Service:
    """One service. ``says`` is a tool's answer by its name, or a function of its arguments."""

    def __init__(self, net: Internet, url: str = NOTES, *, tools: Optional[list] = None, old: bool = False,
                 signed: bool = False, stream: bool = False, open_to: Any = None):
        self.net, self.tools, self.old, self.signed, self.stream = net, tools or TOOLS, old, signed, stream
        self.open_to = open_to          # tokens it takes when the net's own door did not give them
        self.says: Dict[str, Any] = {}
        self.calls: List[Dict[str, Any]] = []
        net.services[url] = self

    def answer(self, asked):
        body, headers = asked["json"], asked["headers"]
        token = headers.get("Authorization", "").removeprefix("Bearer ")
        if self.signed and token not in (self.open_to or self.net.tokens["live"]):
            return reply({}, 401, {"WWW-Authenticate": 'Bearer realm="x"'})
        method, params = body["method"], body["params"]
        if self.old:
            return self._old(body, headers, method, params)
        assert params["_meta"]["io.modelcontextprotocol/protocolVersion"] == mcp_client.NEW
        assert headers["MCP-Protocol-Version"] == mcp_client.NEW and headers["Mcp-Method"] == method
        if method == "server/discover":
            return self._said(body, {"supportedVersions": [mcp_client.NEW]})
        return self._work(body, method, params)

    def _old(self, body, headers, method, params):
        if method == "initialize":
            return reply({"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2025-06-18"}},
                         200, {"Mcp-Session-Id": "s-1"})
        if headers.get("Mcp-Session-Id") != "s-1":
            return reply({"jsonrpc": "2.0", "error": {"code": -32000, "message": "no session"}, "id": None}, 400)
        assert headers["MCP-Protocol-Version"] == "2025-06-18" and "_meta" not in params
        return reply(None, 202) if "id" not in body else self._work(body, method, params)

    def _work(self, body, method, params):
        if method == "tools/list":
            return self._said(body, {"tools": self.tools})
        self.calls.append(params)
        said = self.says.get(params["name"], "done")
        said = said(params) if callable(said) else said
        return self._said(body, said if isinstance(said, dict) else {"content": [{"type": "text", "text": said}]})

    def _said(self, body, result):
        message = {"jsonrpc": "2.0", "id": body["id"], "result": result}
        if not self.stream:
            return reply(message)
        progress = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {}}
        text = "".join(f"event: message\ndata: {json.dumps(m)}\n\n" for m in (progress, message))
        return reply(text.encode(), 200, {"Content-Type": "text/event-stream"})


def reply(body: Any, status: int = 200, headers: Optional[Dict[str, str]] = None) -> requests.Response:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    out = requests.Response()
    out.status_code = status
    out.headers.update({"Content-Type": "application/json", **(headers or {})})
    out.raw = urllib3.HTTPResponse(body=io.BytesIO(raw), preload_content=False)
    return out
