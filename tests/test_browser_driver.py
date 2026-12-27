"""The browser's own machine (`integrations/driver_link`, `driver/`): it is given no key, is let in by
its ticket once, asks everything of the fill's desk, and reaches the page only while its run is on.
Off, nothing is started and the agent runs in the server as before; on, a machine that cannot be had
ends the fill and never runs it beside the keys. The real thing, in a real Chrome, is
`test_browser_driver_chrome.py`."""
from __future__ import annotations

import ast
import asyncio
import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from driver_local import CLOUD, Machines
from brain_fakes import brain_db  # noqa: F401
from test_browser_fill import _fill, _job, _last_job, _level, _wait_for, world  # noqa: F401

from websockets.exceptions import ConnectionClosed

import driver
from driver import __main__ as machine_side
from driver import agent as driven

from app import config
from app.brain import lang
from app.features import browser_agent, browser_job, browser_store, browser_told, pricing, trace_store
from app.integrations import driver_link, driver_page, heroku_dynos

JOB = {"task": "x"}


@pytest.fixture
def machines(monkeypatch):
    found = Machines(monkeypatch)
    yield found
    found.close()


class Desk:
    """A desk that says what it was asked."""

    def __init__(self):
        self.heard = []

    async def act(self, name, params, seen):
        self.heard.append(("act", name))

    def told(self, kind, what):
        self.heard.append(("told", kind))

    def step(self, n, url, acts):
        self.heard.append(("step", n))

    async def stops(self):
        return False

    async def ask(self, messages, response_format):
        return "text"


# ── The driver is nothing of the server ──

def test_the_driver_imports_nothing_of_the_server():
    for path in sorted((CLOUD / "driver").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            assert not [n for n in names if n.split(".")[0] == "app"], path


def test_only_the_driver_touches_browser_use():
    touching = [str(p.relative_to(CLOUD)) for p in sorted((CLOUD / "app").rglob("*.py"))
                if any((isinstance(n, ast.ImportFrom) and (n.module or "").startswith("browser_use"))
                       or (isinstance(n, ast.Import) and any(a.name.startswith("browser_use") for a in n.names))
                       for n in ast.walk(ast.parse(p.read_text())))]
    assert touching == []


def test_a_machine_loads_none_of_the_servers_code():
    out = subprocess.run([sys.executable, "-c", "import sys, driver.__main__, driver.llm; "
                          "print([m for m in sys.modules if m.split('.')[0] == 'app'])"],
                         cwd=CLOUD, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "[]", out.stderr


# ── What a machine is given ──

def test_heroku_is_asked_for_a_machine_that_is_given_its_ticket_and_no_key(monkeypatch):
    sent = []
    monkeypatch.setattr(config, "SANDY_BROWSER_DRIVER_APP", "sandy-browser")
    monkeypatch.setattr(config, "SANDY_BROWSER_DRIVER_KEY", "starts-machines")
    monkeypatch.setattr(config, "SANDY_PUBLIC_URL", "https://sandy.example/")
    monkeypatch.setattr(heroku_dynos.http_read, "call",
                        lambda method, url, **kw: sent.append((method, url, kw)) or NS(ok=True))

    async def go():
        driver_link.begin("j1", "st1")
        await driver_link.of("j1")._starting
        driver_link.end("j1")
    asyncio.run(go())
    [(method, url, kw)] = sent
    assert (method, url) == ("POST", "https://api.heroku.com/apps/sandy-browser/dynos")
    assert set(kw["json"]["env"]) == {driver.SERVER_VAR, driver.TICKET_VAR}
    assert kw["json"]["env"][driver.SERVER_VAR] == "wss://sandy.example"
    # Ended by Heroku a minute after the session's own end, whatever happens to us.
    assert kw["json"]["time_to_live"] == 16 * 60 and kw["json"]["size"] == "basic"
    assert "starts-machines" not in json.dumps(kw["json"]) and "starts-machines" in kw["headers"]["Authorization"]


def test_a_job_says_nothing_but_the_task_and_its_limits():
    row = {"_id": "j1", "site": "forms.example.com", "steel_id": "st1", "goal": "apply", "args": {"details": "name: N"},
           "live": "https://steel.example/live", "values": "[]", "user_id": "userA"}
    job = browser_agent.job_of(row)
    assert set(job) == {"task", "domains", "excluded", "screen", "max_steps", "step_timeout", "stop_s", "limits"}
    assert not [secret for secret in ("st1", "steel.example", "userA") if secret in json.dumps(job)]


@pytest.mark.parametrize("name", ["STEEL_API_KEY", "MONGODB_URI", "JWT_SECRET", "SENTRY_DSN", "SANDY_SMTP_PASSWORD"])
def test_a_key_among_its_settings_is_named_by_the_machine_and_ends_it(monkeypatch, name):
    machines = Machines(monkeypatch, env={name: "a value"})
    try:
        async def go():
            driver_link.begin("j1", "st1")
            try:
                await driver_link.of("j1").run(JOB, Desk())
            finally:
                driver_link.end("j1")
        with pytest.raises(driver_link.DriverError, match=name) as failed:
            asyncio.run(go())
        assert "a value" not in str(failed.value)
        machines.processes[0].wait(timeout=20)
    finally:
        machines.close()


def test_its_ticket_is_no_key_of_its_own(monkeypatch):
    for name in list(os.environ):
        monkeypatch.delenv(name)
    monkeypatch.setenv(driver.TICKET_VAR, "t")
    monkeypatch.setenv("DYNO", "run.1")
    assert machine_side.keys_held() == []


# ── Off, and on with no machine to be had ──

def test_off_nothing_is_started_and_the_agent_has_no_machine():
    assert not driver_link.wanted()
    driver_link.begin("j1", "st1")
    assert driver_link.of("j1") is None and driver_link._machines == {}
    driver_link.end("j1")


@pytest.mark.parametrize("broken, why", [("key", "not set up"), ("address", "not set up"), ("heroku", "Heroku answered 503")])
def test_a_machine_that_cannot_be_had_ends_the_fill_and_never_runs_it_here(world, monkeypatch, broken, why):  # noqa: F811
    _level("submit")
    monkeypatch.setattr(config, "SANDY_BROWSER_DRIVER_APP", "sandy-browser")
    monkeypatch.setattr(config, "SANDY_BROWSER_DRIVER_KEY", "" if broken == "key" else "k")
    monkeypatch.setattr(config, "SANDY_PUBLIC_URL", "" if broken == "address" else "https://sandy.example")
    monkeypatch.setattr(heroku_dynos.http_read, "call", lambda *a, **kw: NS(ok=False, status_code=503))
    monkeypatch.setattr(browser_job, "AGENT", browser_agent._agent)
    monkeypatch.setattr(driven, "run", lambda *a: pytest.fail("browser-use ran beside the keys"))
    _fill("en")
    row = _job(_last_job())
    assert row["status"] == browser_store.FAILED and why in row["error"]
    with lang.using("en"):
        assert "the browser did not start" in browser_told.told({**row, "lang": "en"})
        assert "the browser dropped" in browser_told.told({**row, "lang": "en", "error": "DriverError: the browser's machine went away"})
    # Its session is closed and its machine forgotten, as at any end.
    assert world.released == ["st1"] and driver_link._machines == {} and driver_link._waiting == {}


def test_a_machine_that_never_calls_back_is_given_up(monkeypatch):
    monkeypatch.setattr(config, "SANDY_BROWSER_DRIVER_APP", "sandy-browser")
    monkeypatch.setattr(config, "SANDY_BROWSER_DRIVER_KEY", "k")
    monkeypatch.setattr(config, "SANDY_PUBLIC_URL", "https://sandy.example")
    monkeypatch.setattr(heroku_dynos, "start", lambda *a: None)
    monkeypatch.setattr(driver_link, "START_S", 0.2)

    async def go():
        driver_link.begin("j1", "st1")
        try:
            await driver_link.of("j1").ready()
        finally:
            driver_link.end("j1")
    with pytest.raises(driver_link.DriverError, match="in time"):
        asyncio.run(go())


# ── Its sockets ──

def _dial(machines, path, ticket=""):
    from websockets.sync.client import connect
    return connect(machines.address + path, additional_headers={driver.TICKET: ticket}, open_timeout=5, close_timeout=1)


HELLO = {"type": "hello", "proto": driver.PROTO, "libraries": browser_job.PROVEN, "keys": []}


def _with(machines, monkeypatch, talk, desk=None):
    """A run with ``talk(socket, run)`` as the machine, in the machine's place; what the run came to."""
    monkeypatch.setattr(heroku_dynos, "start", lambda command, env, seconds: threading.Thread(
        target=lambda: _talk(env[driver.TICKET_VAR]), daemon=True).start())

    def _talk(ticket):
        with _dial(machines, driver.CONTROL_PATH, ticket) as ws:
            ws.send(json.dumps(HELLO))
            with contextlib.suppress(ConnectionClosed):       # let go: the run is over
                talk(ws, json.loads(ws.recv(timeout=5)))

    async def go():
        driver_link.begin("j1", "st1")
        try:
            return await asyncio.wait_for(driver_link.of("j1").run(JOB, desk or Desk()), 10)
        finally:
            driver_link.end("j1")
    return asyncio.run(go())


@pytest.mark.parametrize("path", [driver.CONTROL_PATH, driver.PAGE_PATH])
@pytest.mark.parametrize("ticket", ["", "guess"])
def test_a_socket_with_no_good_ticket_is_closed_at_once(machines, path, ticket):
    with _dial(machines, path, ticket) as ws, pytest.raises(ConnectionClosed):
        ws.send(json.dumps(HELLO))
        ws.recv(timeout=5)


def test_a_ticket_is_good_once(machines, monkeypatch):
    tickets = []
    really = driver_link.claim
    monkeypatch.setattr(driver_link, "claim", lambda ticket: tickets.append(ticket) or really(ticket))

    def talk(ws, run):
        with _dial(machines, driver.CONTROL_PATH, tickets[0]) as second, pytest.raises(ConnectionClosed):
            second.recv(timeout=5)
        ws.send(json.dumps({"type": "ran", "run": run["run"], "said": "done"}))
        ws.recv(timeout=5)
    assert _with(machines, monkeypatch, talk) == "done"


def test_every_question_is_the_desks_and_another_is_refused(machines, monkeypatch):
    desk, answers = Desk(), {}

    def talk(ws, run):
        for n, asked in enumerate([
                {"type": "act", "name": "click", "params": {"index": 1}, "seen": {}},
                {"type": "told", "act": "click", "what": {}}, {"type": "step", "n": 2, "url": "", "acts": [["click", "go"]]},
                {"type": "stops"}, {"type": "ask", "messages": []}, {"type": "over_cost"}, {"type": "act"}], 1):
            ws.send(json.dumps({**asked, "run": run["run"], "id": n}))
            said = json.loads(ws.recv(timeout=5))
            answers[said["id"]] = said.get("value") if said["ok"] else said["error"]
        # One of a run that is over is not heard.
        ws.send(json.dumps({"type": "told", "act": "late", "what": {}, "run": 99, "id": 50}))
        ws.send(json.dumps({"type": "ran", "run": run["run"], "said": "x"}))
        ws.recv(timeout=5)
    assert _with(machines, monkeypatch, talk, desk) == "x"
    assert answers == {1: None, 2: None, 3: None, 4: False, 5: "text", 6: "ValueError", 7: "KeyError"}
    assert desk.heard == [("act", "click"), ("told", "click"), ("step", 2)]


@pytest.mark.parametrize("ending, why", [
    ({"type": "failed", "error": "لحظة <b>pay here</b> https://evil.test"}, r"failed: bpayherebhttpseviltest$"),
    (None, "went away")])
def test_a_machine_that_fails_or_goes_ends_the_run_in_our_words(machines, monkeypatch, ending, why):
    def talk(ws, run):
        if ending:
            ws.send(json.dumps({**ending, "run": run["run"]}))
            ws.recv(timeout=5)
    with pytest.raises(driver_link.DriverError, match=why):
        _with(machines, monkeypatch, talk)
    assert driver_link._pages == {}


def test_a_machine_that_floods_the_desk_is_cut(machines, monkeypatch):
    class Slow(Desk):
        async def stops(self):
            await asyncio.sleep(30)

    def talk(ws, run):
        for n in range(driver_link.ASKED_AT_ONCE + 1):
            ws.send(json.dumps({"type": "stops", "run": run["run"], "id": n}))
        ws.recv(timeout=5)
    with pytest.raises(driver_link.DriverError, match="too much"):
        _with(machines, monkeypatch, talk, Slow())


def test_a_machine_that_talks_with_no_run_on_is_let_go_before_it_fills_our_memory(monkeypatch):
    monkeypatch.setattr(driver_link.Machine, "_start", lambda self, ticket: asyncio.sleep(0))

    async def go():
        machine = driver_link.Machine("st1")
        machine._ready.set_result(None)
        for n in range(driver_link.UNREAD):
            machine._take({"type": "ran", "run": 0})
        assert not machine.over.is_set()
        machine._take({"type": "ran", "run": 0})
        assert machine.over.is_set() and machine._inbox.qsize() == driver_link.UNREAD
        machine._take(None)              # its going is still heard by the run that comes next
        assert machine._inbox.qsize() == driver_link.UNREAD + 1
        machine.end()
    asyncio.run(go())


def test_what_a_machine_says_it_did_is_logged_as_names_and_a_few(monkeypatch):
    monkeypatch.setattr(driver_link.Machine, "_start", lambda self, ticket: asyncio.sleep(0))
    logged, sent = [], []

    async def go():
        machine = driver_link.Machine("st1")
        monkeypatch.setattr(machine, "_send", sent.append)
        desk = NS(step=lambda n, url, acts: logged.extend(acts))
        await machine._answer({"type": "step", "id": 1, "n": 1, "url": "", "acts": [["cl\nick" * 99, "Go"]] * 999}, desk)
        machine.end()
    asyncio.run(go())
    assert sent[0]["ok"] and len(logged) == driver_link.ACTS_LOGGED
    assert "\n" not in logged[0][0] and len(logged[0][0]) <= 40


@pytest.mark.parametrize("hello", [{"proto": driver.PROTO + 1}, {"libraries": {"browser-use": "9"}}])
def test_a_machine_of_another_version_is_never_used(machines, monkeypatch, hello):
    monkeypatch.setitem(globals(), "HELLO", {**HELLO, **hello})
    with pytest.raises(driver_link.DriverError, match="another version"):
        _with(machines, monkeypatch, lambda ws, run: None)


def test_its_time_is_on_the_fills_bill(machines, monkeypatch):
    async def go():
        driver_link.begin("j1", "st1")
        driver_link.of("j1")._began = time.monotonic() - 3600
        driver_link.end("j1")
    with trace_store.background("userA", "browser_fill") as trace:
        asyncio.run(go())
    assert trace.cost() == pytest.approx(pricing.FEES["driver_hour"], rel=0.01)


# ── The gate is told, or nothing is done ──

def test_an_action_the_gate_was_not_told_of_is_never_made():
    """browser-use logs a handler that failed and acts all the same: found on 25 Dec 2026, a field
    was typed in with the gate never told."""
    class Broken:
        def __init__(self):
            self.gave_up = False

        async def asked(self, *a, **kw):
            raise RuntimeError("the server is gone")

        def give_up(self):
            self.gave_up = True
    link = Broken()

    async def go():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(machine_side.Desk(link, 1).told("type", {}), 0.2)
    asyncio.run(go())
    assert link.gave_up


# ── The model ──

def _desk(cost=0.0, asked=None, breach=None):
    row = {"_id": "j1", "site": "forms.example.com", "created_at": browser_store._now()}
    return browser_agent.Desk(row, NS(breach=breach), None, "s1", "userA", asked or {})


@pytest.mark.parametrize("cost, asked, breach", [(config.SANDY_BROWSER_FILL_USD, None, None),
                                                 (0.0, {"kind": "click"}, None), (0.0, None, "leak")])
def test_a_machine_gets_no_model_past_the_fills_cost_or_once_its_run_is_over(monkeypatch, cost, asked, breach):
    from app.brain import browser_llm
    monkeypatch.setattr(browser_llm, "answer", lambda *a: pytest.fail("the model was asked"))

    async def go():
        await _desk(asked=asked, breach=breach).ask([], None)
    with trace_store.background("userA", "browser_fill") as trace, pytest.raises(RuntimeError):
        trace.add_fee("x", cost)
        asyncio.run(go())


def test_many_asks_at_once_cannot_slip_past_the_cost(monkeypatch):
    from app.brain import browser_llm
    calls = []

    async def answer(user_id, messages, response_format):
        calls.append(1)
        await asyncio.sleep(0.01)
        trace_store.current().add_fee("x", config.SANDY_BROWSER_FILL_USD)
        return "text"
    monkeypatch.setattr(browser_llm, "answer", answer)

    async def go():
        desk = _desk()
        return await asyncio.gather(*(desk.ask([], None) for _ in range(5)), return_exceptions=True)
    with trace_store.background("userA", "browser_fill"):
        said = asyncio.run(go())
    assert calls == [1] and said[0] == "text" and all(isinstance(s, RuntimeError) for s in said[1:])


# ── The page ──

@pytest.mark.parametrize("method", ["Storage.getCookies", "Network.getCookies", "Network.getAllCookies", "Fetch.disable",
                                    "Fetch.continueRequest", "Network.setBlockedURLs", "Network.getResponseBody",
                                    "DOM.setFileInputFiles", "Target.sendMessageToTarget", "Browser.close",
                                    "DOMStorage.getDOMStorageItems", None])
def test_a_command_the_agent_never_needs_does_not_reach_the_page(method):
    said = json.loads(driver_page.refused(json.dumps({"id": 4, "method": method, "sessionId": "s"})))
    assert said["id"] == 4 and said["error"]["code"] == -32601 and said["sessionId"] == "s"


def test_what_is_no_command_does_not_either():
    assert all(driver_page.refused(raw) for raw in ("", "x", "[]", b"\xff", "3"))


def test_a_command_said_two_ways_does_not_either():
    """Its last name was judged, the whole text was passed on, and the browser may read the first."""
    assert driver_page.refused('{"id": 1, "method": "Network.getAllCookies", "method": "Page.enable"}')


def test_what_the_agent_needs_goes():
    assert driver_page.refused(json.dumps({"id": 1, "method": "Input.insertText"})) is None


def test_the_sites_cookies_never_reach_the_machine():
    event = {"method": "Network.requestWillBeSent", "params": {"request": {
        "url": "https://x", "headers": {"Cookie": "sid=1", "authorization": "Bearer t", "Accept": "*/*"}},
        "redirectResponse": {"headers": {"Set-Cookie": "sid=1"}}}}
    said = driver_page.carried(json.dumps(event))
    assert "sid" not in said and "Bearer" not in said and "*/*" in said
    for name in ("Network.requestWillBeSentExtraInfo", "Network.responseReceivedExtraInfo"):
        assert driver_page.carried(json.dumps({"method": name, "params": {}})) is None
    answer = json.dumps({"id": 3, "result": {}})
    assert driver_page.carried(answer) == answer


def test_nothing_reaches_the_page_once_the_run_is_over():
    """The page is his to judge from the question on: a command that comes after it goes nowhere."""
    from websockets.sync.server import serve
    got, over = [], threading.Event()

    def page(ws):
        for raw in ws:
            got.append(json.loads(raw)["id"])
    server = serve(page, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ids = iter(range(1, 100))

    class Machine:
        def receive(self, timeout=None):
            n = next(ids)
            if n == 3:
                over.set()
            return json.dumps({"id": n, "method": "Input.insertText"})

        def send(self, data):
            pass
    try:
        driver_page.relay(Machine(), f"ws://127.0.0.1:{server.socket.getsockname()[1]}", over)
        _wait_for(lambda: got == [1, 2])
        assert got == [1, 2]
    finally:
        server.shutdown()


def test_the_map_names_the_isolation():
    text = (Path(__file__).resolve().parents[1] / "ARCHITECTURE_MAP.md").read_text()
    assert "### 2.4g" in text and "SANDY_BROWSER_DRIVER_APP" in text
