"""The page guard (`browser_gate.PAGE_GUARD_JS`) run in a real JavaScript engine (node), to prove
the constructor neuters actually take — not just that the names are in the source. EventSource
leaked a value on its first request on Steel (12 Nov 2026), so it is neutered like WebSocket."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from app.brain import browser_gate as G

NODE = shutil.which("node")

PROBE = G.PAGE_GUARD_JS + r"""
;(function () { const out = {};
  for (const n of ["WebSocket", "EventSource", "WebTransport"]) {
    if (typeof globalThis[n] === "undefined") { out[n] = "absent"; continue; }
    try { new globalThis[n]("http://127.0.0.1:1/"); out[n] = "opened"; }
    catch (e) { out[n] = e.name || String(e); } }
  console.log(JSON.stringify(out)); })();
"""


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_the_guard_neuters_eventsource_and_websocket():
    run = subprocess.run([NODE, "-e", PROBE], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    # EventSource is the regression this guards; WebSocket proves the mechanism was already on.
    assert out["EventSource"] == "SecurityError", out
    assert out["WebSocket"] == "SecurityError", out
