"""A real Chrome on this machine, for what only a browser can prove of the fill's gate: headless,
its own empty profile, every name answered by one small server here, so nothing leaves the machine.

`Chrome.run` opens a page behind the gate as a fill or a search does, runs a script in it as the
page's own, and says which requests arrived at the server and what the gate saw."""
from __future__ import annotations

import asyncio
import contextlib
import http.server
import os
import shutil
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.brain import browser_gate
from app.integrations import browser_cdp

_MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
BINARY = _MAC if os.path.exists(_MAC) else shutil.which("google-chrome")
SITE = "www.site.test"
OTHER = "evil.test"
# How long a request that should not leave is given to leave.
QUIET_S = 0.6
WAIT_S = 6


class Chrome:
    def __init__(self):
        self.pages: Dict[Tuple[str, str], Tuple[str, str]] = {}
        self.hits: List[Tuple[str, str, str]] = []
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self._profile = tempfile.mkdtemp()
        self._process = subprocess.Popen(
            [BINARY, "--headless=new", "--no-sandbox", "--remote-debugging-port=0", f"--user-data-dir={self._profile}",
             f"--host-resolver-rules=MAP * 127.0.0.1:{self._server.server_port}", "--no-first-run",
             "--disable-extensions", "--disable-component-extensions-with-background-pages",
             "--disable-background-networking", "--disable-component-update", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.url = self._address()

    def _handler(self):
        chrome = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self):
                self.rfile.read(int(self.headers.get("content-length") or 0))
                host = str(self.headers.get("host") or "").split(":")[0]
                chrome.hits.append((self.command, host, self.path))
                kind, body = chrome.pages.get((host, self.path.split("?")[0]), ("text/html", "<!doctype html><p>ok</p>"))
                self.send_response(200)
                self.send_header("content-type", kind)
                self.send_header("access-control-allow-origin", "*")
                self.end_headers()
                self.wfile.write(body.encode())
            do_GET = do_POST = _answer

            def log_message(self, *args):
                pass
        return Handler

    def _address(self) -> str:
        told, deadline = os.path.join(self._profile, "DevToolsActivePort"), time.monotonic() + 30
        while time.monotonic() < deadline:
            if os.path.exists(told):
                with open(told) as f:
                    lines = f.read().split()
                if len(lines) == 2:
                    return f"ws://127.0.0.1:{lines[0]}{lines[1]}"
            time.sleep(0.1)
        self.close()
        raise RuntimeError("Chrome did not start")

    def close(self) -> None:
        self._process.kill()
        self._process.wait()
        self._server.shutdown()
        shutil.rmtree(self._profile, ignore_errors=True)

    def page(self, body: str, host: str = SITE, path: str = "/form", kind: str = "text/html") -> None:
        self.pages[(host, path)] = (kind, body)

    def run(self, script: str = "true", *, gate: Optional[browser_gate.Gate] = None, wrote: bool = True,
            until: Optional[Callable[[Any], bool]] = None, then: str = "true") -> SimpleNamespace:
        """The form's page behind ``gate``, written on by her when ``wrote``, then ``script`` run in
        it; ``until`` is what to wait for (else `QUIET_S`), ``then`` what to read from the page after."""
        return asyncio.run(asyncio.wait_for(self._run(script, gate or browser_gate.Gate(SITE), wrote, until, then), 60))

    @staticmethod
    async def _first_page(client) -> str:
        """The browser's first page, asked again when the one found was a new tab of the test
        before, closed between being listed and being attached to."""
        for _ in range(5):
            try:
                return await browser_cdp.first_page(client)
            except RuntimeError as exc:
                if "No target with given id" not in str(exc):
                    raise
                await asyncio.sleep(0.2)
        return await browser_cdp.first_page(client)

    async def _run(self, script, gate, wrote, until, then) -> SimpleNamespace:
        client = await browser_cdp.connect(self.url)
        try:
            tab = await self._first_page(client)
            mine = (await client.send.Target.getTargetInfo(params={}, session_id=tab))["targetInfo"]["targetId"]
            await self._close_others(client, mine)
            await client.send.Page.navigate(params={"url": "about:blank"}, session_id=tab)
            await browser_gate.install(client, gate)
            tab = gate.sessions[mine]
            await browser_cdp.goto(client, tab, f"http://{SITE}/form")
            assert await browser_cdp.where(client, tab) == f"http://{SITE}/form"
            if wrote:
                gate.acted("type", "Nabeel Alsultan")
                gate.last = None
            self.hits.clear()
            gate.blocked.clear()
            ran = await client.send.Runtime.evaluate(params={
                "expression": "{" + script + "}", "userGesture": True, "awaitPromise": True}, session_id=tab)
            assert "exceptionDetails" not in ran, ran["exceptionDetails"]
            seen = SimpleNamespace(gate=gate, hits=self.hits,
                                   arrived_now=lambda: [path for _, host, path in self.hits if host == OTHER])
            deadline = time.monotonic() + WAIT_S
            while until and not until(seen) and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            if not until:
                await asyncio.sleep(QUIET_S)
            seen.value = await browser_cdp.evaluate(client, tab, then)
            tabs = (await client.send.Target.getTargets())["targetInfos"]
            seen.opened = [t["url"] for t in tabs if t["type"] == "page" and t["targetId"] != mine]
            seen.arrived = seen.arrived_now()
            seen.tried = [url for _, url in gate.blocked if f"//{OTHER}" in url]
            await self._close_others(client, mine)
            return seen
        finally:
            await client.stop()

    @staticmethod
    async def _close_others(client, mine: str) -> None:
        for target in (await client.send.Target.getTargets())["targetInfos"]:
            if target["type"] == "page" and target["targetId"] != mine:
                with contextlib.suppress(RuntimeError):   # gone meanwhile, by itself or by the gate
                    await client.send.Target.closeTarget(params={"targetId": target["targetId"]})
