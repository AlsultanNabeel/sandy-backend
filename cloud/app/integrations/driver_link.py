"""The browser's own machine: browser-use run away from every key, one machine for one fill.

Behind `SANDY_BROWSER_DRIVER_APP`; without it `of` is None and the agent runs in this process as
before. With it, `begin` starts a machine as a fill begins (`heroku_dynos`), so it is up by the time
the agent is needed, and `end` lets it go. The machine calls back (`api/driver_ws`):

    /driver        its orders, and its questions to the fill's desk (`features/browser_agent.Desk`)
        machine -> server   {"type": "hello", "proto", "libraries", "keys"}
                            {"type": "act"|"told"|"stops"|"step"|"ask", "run", "id", ...}
                            {"type": "ran", "run", "said"} or {"type": "failed", "run", "error"}
        server -> machine   {"type": "run", "run", "job", "page"}, {"type": "stop"}, {"type": "end"}
                            {"type": "answer", "id", "ok", "value"|"error"}
    /driver/page   the page itself, through us, while a run is on (`driver_page`)

Each is let in by a ticket: a random value known only to this process and that machine, kept here as
its hash, good for one connection of the first and for one run of the second. The machine never
has a key: Steel's stays in `driver_page`'s own connection, the model's in `Desk.ask`. The gate,
his yes, the cost and the session's closing never leave this process, so a machine gone wrong is
one more thing on the page they already stand against. A machine that cannot be had ends the
fill, told as a fault: it never falls back to running beside the keys.

The links live in this process's memory, as the robots' do (`robot_link`): one web process.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from typing import Any, Dict, Optional, Set

from driver import PROTO, SERVER_VAR, TICKET_VAR

from app import config
from app.features import trace_store
from app.integrations import heroku_dynos, steel_client
from app.utils import timed

logger = logging.getLogger(__name__)

COMMAND = "cd cloud && exec python -m driver"
# From a fill's beginning until its machine has said hello, at most.
START_S = 60
# Heroku ends the machine after this long whatever happens to us: a session's life and a minute.
LIFE_S = steel_client.SESSION_MS // 1000 + 60
# What a run may answer with at the end, at most (`browser_agent._found` cuts it to what is told).
SAID_CHARS = 100_000
# Questions of a machine's put to the desk at once, at most: browser-use asks one or two.
ASKED_AT_ONCE = 16
# What a step chose to do that is logged for him: `browser_agent.AGENT_LIMITS` lets it five.
ACTS_LOGGED = 10
# Messages of a machine's not read yet, at most: with no run on (his question waits) no one reads.
UNREAD = 64
# What a machine names (an error, a setting) is told to him or logged: a name and nothing else.
_NAME = re.compile(r"[^A-Za-z0-9_]")


class DriverError(RuntimeError):
    """The browser's machine could not do its part: the fill ends, nothing sent."""


_machines: Dict[str, "Machine"] = {}
# Tickets not used yet, and the runs whose page is open, each by its ticket's hash.
_waiting: Dict[str, "Machine"] = {}
_pages: Dict[str, "Page"] = {}


def wanted() -> bool:
    return bool(config.SANDY_BROWSER_DRIVER_APP)


def _hash(ticket: str) -> str:
    return hashlib.sha256(str(ticket or "").encode()).hexdigest()


def _named(said: Any) -> str:
    return _NAME.sub("", str(said))[:40]


def claim(ticket: str) -> Optional["Machine"]:
    """The machine a ticket is for, once; None for any other value."""
    return _waiting.pop(_hash(ticket), None)


def page(ticket: str) -> Optional["Page"]:
    """The page a run's ticket opens, while that run is on."""
    return _pages.get(_hash(ticket))


def begin(job_id: str, steel_id: str) -> None:
    """A machine started for a fill, when they are wanted: called on the fill's own loop."""
    if wanted():
        _machines[job_id] = Machine(steel_id)


def of(job_id: str) -> Optional["Machine"]:
    """A fill's machine; None when the agent runs here."""
    machine = _machines.get(job_id)
    if machine is None and wanted():
        raise DriverError("this fill has no machine")
    return machine


def end(job_id: str) -> None:
    """A fill's machine let go: at once, nothing waited for."""
    machine = _machines.pop(job_id, None)
    if machine is not None:
        machine.end()


class Page:
    """A run's way to its page: open until the run ends."""

    def __init__(self, steel_id: str):
        self.steel_id = steel_id
        self.over = threading.Event()
        # One connection at a time: a second machine showing the same ticket is refused.
        self.taken = threading.Lock()


class Machine:
    """One fill's machine. Its fill's loop runs `run`; the socket's thread calls `opened`, `heard`
    and `lost`."""

    def __init__(self, steel_id: str):
        self.steel_id = steel_id
        self.over = threading.Event()
        self._began = time.monotonic()
        self._loop = asyncio.get_running_loop()
        self._ready: asyncio.Future = self._loop.create_future()
        # An error no one came for (a fill the fast path took whole) is no error.
        self._ready.add_done_callback(lambda done: done.cancelled() or done.exception())
        self._inbox: asyncio.Queue = asyncio.Queue()
        self._ws: Any = None
        self._write = threading.Lock()
        self._runs = 0
        ticket = secrets.token_urlsafe(32)
        self._ticket = _hash(ticket)
        _waiting[self._ticket] = self
        self._starting = asyncio.ensure_future(self._start(ticket))

    async def _start(self, ticket: str) -> None:
        server = config.SANDY_PUBLIC_URL.rstrip("/")
        if not server.startswith("https://") or not config.SANDY_BROWSER_DRIVER_KEY:
            self._failed("the browser's machine is not set up")
            return
        env = {SERVER_VAR: "wss://" + server.removeprefix("https://"), TICKET_VAR: ticket}
        try:
            await asyncio.to_thread(heroku_dynos.start, COMMAND, env, LIFE_S)
        except heroku_dynos.DynoError as exc:
            self._failed(f"the browser's machine did not start: {exc}")

    def _failed(self, why: str) -> None:
        logger.warning("[driver] %s", why)
        if not self._ready.done():
            self._ready.set_exception(DriverError(why))

    # ── On the socket's thread ──

    def opened(self, ws: Any) -> None:
        self._ws = ws

    def heard(self, message: Dict[str, Any]) -> None:
        self._on_loop(self._take, message)

    def lost(self) -> None:
        self.over.set()
        self._on_loop(self._take, None)

    def _on_loop(self, call, *args) -> None:
        with contextlib.suppress(RuntimeError):      # the fill's loop is closed: no one is listening
            self._loop.call_soon_threadsafe(call, *args)

    # ── On the fill's loop ──

    def _take(self, message: Optional[Dict[str, Any]]) -> None:
        if self._ready.done():
            if message is not None and self._inbox.qsize() >= UNREAD:
                self.over.set()          # it talks to no one: let go, before it fills our memory
                return
            self._inbox.put_nowait(message)
        elif message is None:
            self._failed("the browser's machine left before it began")
        elif message.get("type") == "hello":
            self._hello(message)

    def _hello(self, message: Dict[str, Any]) -> None:
        from app.features.browser_job import PROVEN
        if message.get("keys"):
            # By name alone: whoever set them is told which to take off.
            self._failed(f"the browser's machine holds keys: {', '.join(_named(k) for k in message['keys'][:5])}")
        elif message.get("proto") != PROTO or message.get("libraries") != PROVEN:
            self._failed("the browser's machine runs another version")
        else:
            logger.info("[driver] a machine is up after %.1fs", time.monotonic() - self._began)
            self._ready.set_result(None)
            return
        self.over.set()

    async def ready(self) -> None:
        """Until the machine is up, `START_S` from its start at most."""
        left = max(0.0, START_S - (time.monotonic() - self._began))
        try:
            await timed.wait_for(asyncio.shield(self._ready), left)
        except asyncio.TimeoutError:
            raise DriverError("the browser's machine did not start in time") from None

    async def run(self, job: Dict[str, Any], desk: Any) -> str:
        """The agent run there, ``desk`` answering what it asks; its last words. Its way to the page
        opens with the run and is shut before this returns, however it ends."""
        await self.ready()
        self._runs += 1
        number, ticket, way = self._runs, secrets.token_urlsafe(32), Page(self.steel_id)
        _pages[_hash(ticket)] = way
        answering: Set[asyncio.Task] = set()
        ended = False
        try:
            await asyncio.to_thread(self._send, {"type": "run", "run": number, "job": job, "page": ticket})
            while True:
                message = await self._inbox.get()
                if message is None:
                    ended = True
                    self._inbox.put_nowait(None)         # for a run after this one too
                    raise DriverError("the browser's machine went away")
                if message.get("run") != number:
                    continue
                if message.get("type") == "ran":
                    ended = True
                    return str(message.get("said") or "")[:SAID_CHARS]
                if message.get("type") == "failed":
                    ended = True
                    raise DriverError(f"the browser's machine failed: {_named(message.get('error'))}")
                if len(answering) >= ASKED_AT_ONCE:
                    raise DriverError("the browser's machine asks too much")
                task = asyncio.ensure_future(self._answer(message, desk))
                answering.add(task)
                task.add_done_callback(answering.discard)
        finally:
            way.over.set()
            _pages.pop(_hash(ticket), None)
            for task in answering:
                task.cancel()
            if not ended:
                self._later({"type": "stop"})

    async def _answer(self, message: Dict[str, Any], desk: Any) -> None:
        """One question of the machine's put to the desk, its answer sent back."""
        kind, reply = message.get("type"), {"type": "answer", "id": message.get("id")}
        try:
            if kind == "act":
                value = await desk.act(str(message["name"]), dict(message["params"]), dict(message["seen"]))
            elif kind == "told":
                value = desk.told(str(message["act"]), dict(message["what"]))
            elif kind == "stops":
                value = await desk.stops()
            elif kind == "step":
                value = desk.step(int(message["n"]), str(message["url"]),
                                  [(_named(a), str(w)) for a, w in message["acts"][:ACTS_LOGGED]])
            elif kind == "ask":
                value = await desk.ask(list(message["messages"]), message.get("response_format"))
            else:
                raise ValueError("no such question")
            reply.update(ok=True, value=value)
        except Exception as exc:  # noqa: BLE001 - said to the machine, whose step fails as it would here
            logger.info("[driver] «%s» was not answered: %s", _named(kind), type(exc).__name__)
            reply.update(ok=False, error=type(exc).__name__)
        await asyncio.to_thread(self._send, reply)

    def end(self) -> None:
        self.over.set()                  # its socket's thread tells the machine to end, and closes it
        _waiting.pop(self._ticket, None)
        trace_store.note_fee("driver_hour", (time.monotonic() - self._began) / 3600)

    def _later(self, message: Dict[str, Any]) -> None:
        with contextlib.suppress(RuntimeError):          # the process is ending, and the machine with it
            self._loop.run_in_executor(None, self._send, message)

    def _send(self, message: Dict[str, Any]) -> None:
        """One frame out, one writer at a time; a socket gone is told by its own thread (`lost`)."""
        try:
            with self._write:
                self._ws.send(json.dumps(message, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001 - the socket boundary: any failure is a dead link
            logger.info("[driver] a frame was not sent: %s", type(exc).__name__)
            self.over.set()
