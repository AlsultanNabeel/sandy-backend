"""The page guard (`browser_gate.page_guard`) run in a real JavaScript engine (node), to prove the
constructors are refused in a worker too, where there is no page: a fill's guard refuses an
EventSource as it does a WebSocket, a search's leaves it as the site has it."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from app.brain import browser_gate as G

NODE = shutil.which("node")

PROBE = r"""globalThis.EventSource = class { constructor() { this.made = true; } };
%s;
(function () { const out = {};
  for (const n of ["WebSocket", "EventSource"]) {
    try { new globalThis[n]("http://127.0.0.1:1/"); out[n] = "opened"; }
    catch (e) { out[n] = e.name || String(e); } }
  console.log(JSON.stringify(out)); })();
"""


@pytest.mark.skipif(NODE is None, reason="node not installed")
@pytest.mark.parametrize("browsing, source", [(False, "SecurityError"), (True, "opened")])
def test_a_fill_refuses_an_eventsource_and_a_search_does_not(browsing, source):
    gate = G.Gate("www.site.test")
    gate.browsing = browsing
    run = subprocess.run([NODE, "-e", PROBE % G.page_guard(gate)], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout.strip().splitlines()[-1]) == {"WebSocket": "SecurityError", "EventSource": source}
