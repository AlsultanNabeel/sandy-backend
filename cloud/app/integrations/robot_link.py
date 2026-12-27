"""The robots' control links: one open socket per robot, and the commands sent down it.

Every robot keeps one control socket open to `/robot` (`api/control_ws.py`), apart from its
call and radio socket. This module holds the open ones, keyed by the robot's id, and sends
commands down them:

    server -> robot   {"type": "cmd", "id": 7, "ch": "volume", "v": "40"}
    robot -> server   {"type": "ack", "id": 7, "ok": true}

`send_to_device` is for a device of the caller's (`device_store.tenant_owns_address`);
`send_service` for a robot's service channels, whose caller checks the robot is his. A link is
bound to the account that owned the robot as it opened, and carries that account's commands
only, so one checked before the robot changed hands never reaches it after. Both take
an address, ``<node_id>/<channel>``, and answer a `Sent`: true only when the robot itself said
it took the command, else why not.

The links live in this process's memory, so the app runs as one web process: a command must be
sent from the process that holds the robot's socket.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

# How long a command waits for the robot's word before it is told as unanswered.
ACK_WAIT_S = 5.0

# A robot's service channels, in full: network, erase, pairing code, picture, radio, the lines
# on her face, and «check for updates». None is a part it declares, so no device stands for it.
SERVICE_CHANNELS = frozenset({
    "wifi", "screen_img", "factory_reset", "pair_code", "radio", "focus", "busy", "idle", "ota",
})
# A robot nobody paired takes these two only: the code on its face and the signed erase a
# release still owes it.
LIMITED_CHANNELS = frozenset({"pair_code", "factory_reset"})
_ADDRESS = re.compile(r"^([a-z0-9]{1,64})/([a-z0-9_]{1,32})$")


@dataclass(frozen=True)
class Sent:
    """Whether the robot took a command. ``why`` when not: ``offline`` (no link, nothing was
    sent), ``no_answer`` (sent, and no word came back), ``refused`` (it said no, or it was not
    the caller's to send)."""
    ok: bool
    why: str = ""

    def __bool__(self) -> bool:
        return self.ok


class _Waiting:
    def __init__(self) -> None:
        self.done = threading.Event()
        self.result = Sent(False, "no_answer")


class Link:
    """One robot's open control socket, for the account ``owner`` ("": nobody paired it)."""

    def __init__(self, ws: Any, node_id: str, owner: str) -> None:
        self.ws = ws
        self.node_id = node_id
        self.owner = owner
        self.limited = not owner
        self.closing = threading.Event()
        self.heard_at = time.monotonic()
        self._send_lock = threading.Lock()
        self._lock = threading.Lock()
        self._last_id = 0
        self._waiting: Dict[int, _Waiting] = {}

    def send(self, message: Dict[str, Any]) -> bool:
        """One frame out; False when the socket is gone. One writer at a time."""
        try:
            with self._send_lock:
                self.ws.send(json.dumps(message, ensure_ascii=False, separators=(",", ":")))
            return True
        except Exception as exc:  # noqa: BLE001 - the socket boundary: any failure is a dead link
            logger.info("[robot_link] %s: frame not sent (%s)", self.node_id, exc)
            self.closing.set()
            return False

    def command(self, channel: str, value: str) -> Sent:
        waiting = _Waiting()
        with self._lock:
            if self.closing.is_set():
                return Sent(False, "offline")
            self._last_id += 1
            number = self._last_id
            self._waiting[number] = waiting
        try:
            if not self.send({"type": "cmd", "id": number, "ch": channel, "v": value}):
                return Sent(False, "offline")
            waiting.done.wait(ACK_WAIT_S)
            return waiting.result
        finally:
            with self._lock:
                self._waiting.pop(number, None)

    def answered(self, number: Any, ok: bool) -> None:
        """The robot's word on one command; a late or unknown number is passed over."""
        with self._lock:
            waiting = self._waiting.get(number) if isinstance(number, int) else None
        if waiting is not None:
            waiting.result = Sent(True) if ok else Sent(False, "refused")
            waiting.done.set()

    def end(self) -> None:
        """No more commands; those still waiting are told now, not after their whole wait."""
        self.closing.set()
        with self._lock:
            waiting = list(self._waiting.values())
        for w in waiting:
            w.done.set()


class RobotLinks:
    """The open links of this process."""

    def __init__(self) -> None:
        self._links: Dict[str, Link] = {}
        self._lock = threading.Lock()
        self.stats: Dict[str, int] = {
            "opened": 0, "closed": 0, "commands": 0, "acked": 0, "no_answer": 0, "refused": 0,
            "offline": 0, "beats": 0, "events": 0, "ir": 0, "errors": 0, "dropped": 0}

    def open(self, link: Link) -> None:
        """A robot's newest link is the one that counts: an older one still open is a socket
        the robot already left."""
        with self._lock:
            older = self._links.get(link.node_id)
            self._links[link.node_id] = link
            self.stats["opened"] += 1
        if older is not None:
            older.end()

    def close(self, link: Link) -> bool:
        """True when it was still the robot's link, so the robot is gone now."""
        link.end()
        with self._lock:
            self.stats["closed"] += 1
            if self._links.get(link.node_id) is not link:
                return False
            del self._links[link.node_id]
            return True

    def get(self, node_id: str) -> Optional[Link]:
        with self._lock:
            return self._links.get(node_id)

    def renew(self, node_id: str) -> None:
        """The robot opens its link again at once: it was paired, released or re-keyed, and
        what it may do and the key it signs with are settled as a link opens."""
        with self._lock:
            link = self._links.get(node_id)
        if link is not None:
            link.send({"type": "renew"})
            link.end()

    def count(self, what: str) -> None:
        with self._lock:
            self.stats[what] += 1

    def report(self) -> Dict[str, Any]:
        """For `/api/diagnose`: counts only, no robot's id."""
        with self._lock:
            return {"pid": os.getpid(), "open": len(self._links), **self.stats}

    # ── Commands ────────────────────────────────────────────────────────────────

    def send_to_device(self, address: str, value: str) -> Sent:
        """A value already checked (`device_store.command_payload`), to a device of the
        calling account's."""
        from app.features.device_store import tenant_owns_address

        address = (address or "").strip()
        if not address or not tenant_owns_address(address):
            logger.warning("[robot_link] refused: the device is not the caller's")
            return Sent(False, "refused")
        return self._command(address, str(value))

    def send_service(self, address: str, value: str) -> Sent:
        """On a robot's service channel; the caller has checked the robot is his."""
        address = (address or "").strip()
        m = _ADDRESS.match(address)
        if not m or m.group(2) not in SERVICE_CHANNELS:
            logger.warning("[robot_link] refused: %s is not a service channel", address)
            return Sent(False, "refused")
        if m.group(2) not in LIMITED_CHANNELS and not current_user_id():
            logger.warning("[robot_link] refused: %s in no account's name", address)
            return Sent(False, "refused")
        return self._command(address, str(value))

    def _command(self, address: str, value: str) -> Sent:
        m = _ADDRESS.match(address)
        if not m:
            return Sent(False, "refused")
        node_id, channel = m.groups()
        link = self.get(node_id)
        if link is None:
            sent = Sent(False, "offline")
        elif (channel not in LIMITED_CHANNELS if link.limited
              else link.owner != current_user_id()):
            sent = Sent(False, "refused")
        else:
            sent = link.command(channel, value)
        self.count("commands")
        self.count("acked" if sent else sent.why)
        if not sent:
            logger.warning("[robot_link] %s: %s", address, sent.why)
        return sent


_links = RobotLinks()


def get_robot_link() -> RobotLinks:
    return _links
