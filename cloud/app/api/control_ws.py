"""The robot's control socket, `/robot`: always open, one per robot (`integrations/robot_link`).

It opens with the same signed hello as a call (`voice_ws.handshake._authenticate`), so a link is
bound to the robot's own id and key, and `auth_ok` says ``"limited": true`` to a robot nobody
paired. After that, JSON text frames both ways:

    robot -> server   {"type": "info", ...}       once as it opens: what it is and can do
                      {"type": "beat", ...}       every 15 s: what changes; answered in kind
                      {"type": "ack", "id": n, "ok": true}
                      {"type": "ir", "code": "..."}   a remote's code it caught
                      {"type": "event", "e": {...}}   what happened on it (`robot_events`)
    server -> robot   {"type": "cmd", "id": n, "ch": "...", "v": "..."}
                      {"type": "renew"}           open again now: paired, released or re-keyed
                      {"type": "restart"}         the server is going down: open again now

This thread only reads and routes. What a message means for the database runs on one worker, in
order: a robot coming up is sent what its face shows, and that waits for acks this thread reads.
"""

from __future__ import annotations

import atexit
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict

from app.integrations.robot_link import Link, get_robot_link
from app.utils import stopping

logger = logging.getLogger(__name__)

# Links this process may hold; each keeps one server thread.
LINKS_MAX = 8
slots = threading.BoundedSemaphore(LINKS_MAX)
# A robot nobody paired signs with the key every robot has: these have places of their own, so
# however many come, his robots keep theirs, and each opens again after this long.
LIMITED_MAX = 2
LIMITED_S = 600.0
limited_slots = threading.BoundedSemaphore(LIMITED_MAX)
# The robot beats every 15 s: three missed is a dead link.
DEAD_S = 45.0
POLL_S = 1.0

_INGEST = ThreadPoolExecutor(max_workers=1, thread_name_prefix="robot-ingest")
# Beats repeat, so dropping one costs less than a queue growing behind a stalled database.
_INGEST_MAX_PENDING = 200


@atexit.register
def _drop_pending_ingest() -> None:
    """Queued work is dropped at exit, or a restart would run past Heroku's limit."""
    _INGEST.shutdown(wait=False, cancel_futures=True)


def register_control_ws(app) -> None:
    from flask_sock import Sock

    Sock(app).route("/robot")(_control_stream)


def _control_stream(ws) -> None:
    from app.api.voice_ws import handshake
    from app.api.voice_ws.memory import get_voice_identity

    remote = handshake._client_addr(ws)
    if not handshake._authenticate(ws, remote):
        return
    node_id = handshake._device_var.get()
    if not node_id:
        # An account's token opens a call, never a robot's link.
        _refuse(ws, "auth_fail")
        return
    owner = get_voice_identity()
    places = slots if owner else limited_slots
    if not places.acquire(blocking=False):
        logger.warning("[control_ws] %s refused: every link is taken", node_id)
        _refuse(ws, "server_busy")
        return
    try:
        serve(ws, node_id, owner)
    finally:
        places.release()


def _refuse(ws, code: str) -> None:
    try:
        ws.send(json.dumps({"type": "error", "msg": code}))
    except Exception:  # noqa: BLE001 - it left before it was told
        logger.debug("[control_ws] %s not told", code, exc_info=True)


def serve(ws, node_id: str, owner: str) -> None:
    """Holds one robot's link until it goes, is replaced or renewed, or the server stops."""
    links = get_robot_link()
    link = Link(ws, node_id, owner)
    limited = link.limited
    links.open(link)
    # Whose it is was read at its hello: it may have changed hands before the link was here
    # to be renewed.
    if not _still_whose(link):
        links.renew(node_id)
    logger.info("[control_ws] %s connected%s", node_id, " (not paired)" if limited else "")
    _later(_opened, link)
    why = "left"
    ends = time.monotonic() + LIMITED_S
    try:
        while not link.closing.is_set():
            if limited and time.monotonic() >= ends:
                link.send({"type": "renew"})   # its turn is over; it opens again if a place is free
                why = "turn over"
                break
            if stopping.STOPPING.is_set():
                link.send({"type": "restart"})
                why = "restart"
                break
            raw = ws.receive(timeout=POLL_S)
            if raw is None:
                if time.monotonic() - link.heard_at > DEAD_S:
                    why = "silent"
                    break
                continue
            link.heard_at = time.monotonic()
            _handle(link, raw)
        else:
            why = "renewed"
    except Exception as exc:  # noqa: BLE001 - a closed socket raises here; the link is over
        logger.debug("[control_ws] %s: %s", node_id, exc)
    finally:
        was_current = links.close(link)
        logger.info("[control_ws] %s disconnected (%s)", node_id, why)
        # On a restart the robot is still there, opening its next link: not «gone».
        if was_current and why != "restart":
            _later(_gone, link)


def _handle(link: Link, raw: Any) -> None:
    links = get_robot_link()
    try:
        message = json.loads(raw)
    except (TypeError, ValueError):
        message = None
    if not isinstance(message, dict):
        links.count("errors")
        return
    kind = message.get("type")
    if kind == "ack":
        link.answered(message.get("id"), message.get("ok") is True)
    elif kind == "beat":
        links.count("beats")
        link.send({"type": "beat"})
        _later(_beat, link, message)
    elif kind == "info":
        _later(_info, link, message)
    elif link.limited:
        return   # nobody's robot: nothing else it says is kept
    elif kind == "ir":
        links.count("ir")
        _later(_ir, link, str(message.get("code") or "").strip())
    elif kind == "event":
        links.count("events")
        _later(_event, link, message.get("e"))


def _later(work, link: Link, *args: Any) -> None:
    links = get_robot_link()
    if _INGEST._work_queue.qsize() >= _INGEST_MAX_PENDING:
        links.count("dropped")
        return
    try:
        _INGEST.submit(_run, work, link, *args)
    except RuntimeError:   # the pool is shut down at exit
        logger.debug("[control_ws] a message came after the end")


def _run(work, link: Link, *args: Any) -> None:
    try:
        work(link, *args)
    except Exception as exc:  # noqa: BLE001 - one bad message never stops the next
        get_robot_link().count("errors")
        logger.warning("[control_ws] %s: %s failed: %s", link.node_id, work.__name__, exc)


def _still_whose(link: Link) -> bool:
    """The robot is still that account's (or still nobody's); True when it cannot be read."""
    from pymongo.errors import PyMongoError

    from app.features.node_store import owner_of
    try:
        return owner_of(link.node_id) == link.owner
    except PyMongoError as exc:
        logger.warning("[control_ws] whose %s is was not read: %s", link.node_id, exc)
        return True


# ── What a message means (on the ingest worker, in no account's scope) ──────────

def _opened(link: Link) -> None:
    from app.features.node_store import ingest_status
    ingest_status(link.node_id, online=True, owner=link.owner)


def _gone(link: Link) -> None:
    from app.features.node_store import ingest_status
    if get_robot_link().get(link.node_id) is None:   # not back already on a new link
        ingest_status(link.node_id, online=False, owner=link.owner)


def _beat(link: Link, message: Dict[str, Any]) -> None:
    from app.features.node_store import ingest_status
    ingest_status(link.node_id, online=True, telemetry=message, owner=link.owner)


def _info(link: Link, message: Dict[str, Any]) -> None:
    from app.features.node_store import ingest_status
    ingest_status(link.node_id, online=True, capabilities=message.get("capabilities"),
                  outputs=message.get("outputs"),
                  firmware_version=str(message.get("firmware_version") or ""),
                  telemetry=message, owner=link.owner, came_up=True)
    # Off the one ingest worker: each command waits for its ack.
    from app.api import compat
    from app.utils.thread_pool import submit_background
    submit_background(compat.told_robot_to_update, link,
                      str(message.get("firmware_version") or ""), _label="robot-too-old")


def _ir(link: Link, code: str) -> None:
    from app.features import ir_learn
    from app.features.node_store import set_last_ir
    if code and _still_whose(link):
        set_last_ir(link.node_id, code)
        # Inside a learn he started from talk: saved under the button he named.
        ir_learn.captured(link.node_id, code)


def _event(link: Link, event: Any) -> None:
    from app.features import robot_events
    if _still_whose(link):
        robot_events.ingest(link.node_id, event)
