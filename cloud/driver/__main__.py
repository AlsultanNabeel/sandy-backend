"""The browser's own machine: `python -m driver`, started by the server for one fill and gone with it.

It is given two things, the server's address and a ticket good for one connection. It opens a
socket to the server, says what it is, runs the agent for each run it is told of with the server's
desk and model at the other end, and reaches the page only through the server, with a ticket of
that run's own. Told to end, or its socket closed, it ends. A machine that finds a key among its settings
says so, by name, and is let go.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import itertools
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from driver import CONTROL_PATH, PAGE_PATH, PROTO, SERVER_VAR, TICKET, TICKET_VAR, agent
from driver.llm import AskedLLM

logger = logging.getLogger("driver")

_A_KEY = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD|CREDENTIALS|_URI|MONGO|DATABASE_URL|DSN)", re.I)
# A step's messages carry a picture of the page.
MAX_BYTES = 16 * 1024 * 1024


def keys_held() -> List[str]:
    """The settings of this machine that look like a key, by name: it should have none."""
    return sorted(name for name, value in os.environ.items() if value and name != TICKET_VAR and _A_KEY.search(name))


class Desk:
    """The server's desk (`features/browser_agent.Desk`) at the other end of the socket, for one run."""

    def __init__(self, link: "Link", run: int):
        self._link, self._run = link, run

    async def act(self, name: str, params: Dict[str, Any], seen: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return await self._link.asked(self._run, "act", name=name, params=params, seen=seen)

    async def told(self, kind: str, what: Dict[str, Any]) -> None:
        try:
            await self._link.asked(self._run, "told", act=kind, what=what)
        except Exception as exc:  # noqa: BLE001 - whatever it was, the gate does not know
            # browser-use only logs a handler that failed and acts all the same: an action the gate
            # was not told of is never made, so this one waits here while the run is ended.
            logger.warning("the gate was not told of an action: %s", type(exc).__name__)
            self._link.give_up()
            await asyncio.get_running_loop().create_future()

    async def stops(self) -> bool:
        return bool(await self._link.asked(self._run, "stops"))

    async def step(self, n: int, url: str, acts: List[Any]) -> None:
        await self._link.asked(self._run, "step", n=n, url=url, acts=acts)

    async def ask(self, messages: List[Dict[str, Any]], response_format: Optional[Dict[str, Any]]) -> str:
        return str(await self._link.asked(self._run, "ask", messages=messages, response_format=response_format) or "")


class Link:
    """The socket to the server: its orders in, this machine's questions out and their answers."""

    def __init__(self, ws: Any, server: str):
        self._ws, self._server = ws, server
        self._ids = itertools.count(1)
        self._waiting: Dict[int, asyncio.Future] = {}
        self._running: Optional[asyncio.Task] = None

    async def send(self, message: Dict[str, Any]) -> None:
        await self._ws.send(json.dumps(message, ensure_ascii=False))

    async def asked(self, run: int, question: str, /, **what: Any) -> Any:
        """A question to the desk and its answer; RuntimeError when it could not answer."""
        number = next(self._ids)
        waiting = self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            await self.send({**what, "type": question, "run": run, "id": number})
            return await waiting
        finally:
            self._waiting.pop(number, None)

    async def serve(self) -> None:
        try:
            async for raw in self._ws:
                message = json.loads(raw)
                if message.get("type") == "end":
                    break               # let go: ours to close, so no wait on how its server closes
                self._heard(message)
        finally:
            for waiting in self._waiting.values():
                if not waiting.done():
                    waiting.set_exception(RuntimeError("the server is gone"))
            await self._stop()

    def _heard(self, message: Dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "answer":
            waiting = self._waiting.get(message.get("id"))
            if waiting is not None and not waiting.done():
                if message.get("ok"):
                    waiting.set_result(message.get("value"))
                else:
                    waiting.set_exception(RuntimeError(str(message.get("error") or "refused")))
        elif kind == "run":
            before, self._running = self._running, None
            if before is not None:
                before.cancel()
            self._running = asyncio.ensure_future(self._drive(message))
        elif kind == "stop":
            self.give_up()

    def give_up(self) -> None:
        """The run now on is ended; its page closes with it."""
        if self._running is not None:
            self._running.cancel()

    async def _stop(self) -> None:
        if self._running is not None:
            self.give_up()
            await asyncio.wait({self._running}, timeout=5)

    async def _drive(self, message: Dict[str, Any]) -> None:
        run, desk = message["run"], Desk(self, message["run"])
        job = {**message["job"], "cdp_url": self._server + PAGE_PATH, "headers": {TICKET: message["page"]}}
        try:
            said = await agent.run(job, desk, AskedLLM(desk.ask))
            await self.send({"type": "ran", "run": run, "said": said})
        except asyncio.CancelledError:
            # Ended by the server, which no longer listens, or by us (`give_up`), which it must hear.
            await self.send({"type": "failed", "run": run, "error": "stopped"})
            raise
        except Exception as exc:  # noqa: BLE001 - whatever ends a run is said, never left silent
            logger.warning("a run failed: %s", type(exc).__name__)
            await self.send({"type": "failed", "run": run, "error": type(exc).__name__})


async def main() -> None:
    from websockets.asyncio.client import connect
    server, ticket = os.environ[SERVER_VAR].rstrip("/"), os.environ.pop(TICKET_VAR)
    libraries = {name: importlib.metadata.version(name) for name in ("browser-use", "cdp-use")}
    async with connect(server + CONTROL_PATH, additional_headers={TICKET: ticket}, max_size=MAX_BYTES,
                       close_timeout=2) as ws:
        link = Link(ws, server)
        await link.send({"type": "hello", "proto": PROTO, "libraries": libraries, "keys": keys_held()})
        await link.serve()


if __name__ == "__main__":
    # What browser-use logs of a run is the task, his details in it: none of it is written here.
    os.environ["BROWSER_USE_SETUP_LOGGING"] = "false"
    logging.basicConfig(level=logging.WARNING, format="%(name)s %(levelname)s %(message)s")
    for name in ("browser_use", "bubus", "cdp_use", "websockets"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    asyncio.run(main())
