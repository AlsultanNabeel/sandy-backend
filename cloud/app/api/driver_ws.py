"""The browser's machine calling back: its orders (`/driver`) and its page (`/driver/page`), each
let in by a ticket of this process's own making and nothing else (`integrations/driver_link`)."""

from __future__ import annotations

import json
import logging
from typing import Any

from flask import request

from driver import CONTROL_PATH, PAGE_PATH, TICKET

from app.integrations import driver_link, driver_page, steel_client

logger = logging.getLogger(__name__)

# A step's messages carry a picture of the page: the largest a machine that was let in may send.
MAX_BYTES = 16 * 1024 * 1024
POLL_S = 1.0


def register_driver_ws(app) -> None:
    from flask_sock import Sock

    sock = Sock(app)
    sock.route(CONTROL_PATH)(_orders)
    sock.route(PAGE_PATH)(_page)


def _orders(ws: Any) -> None:
    machine = driver_link.claim(request.headers.get(TICKET, ""))
    if machine is None:
        logger.warning("[driver] a socket with no good ticket was refused")
        return
    ws.max_message_size = MAX_BYTES
    machine.opened(ws)
    try:
        while not machine.over.is_set():
            raw = ws.receive(timeout=POLL_S)
            message = json.loads(raw) if raw is not None else None
            if isinstance(message, dict):
                machine.heard(message)
        ws.send(json.dumps({"type": "end"}))
    except Exception as exc:  # noqa: BLE001 - a closed socket raises here; the machine is gone
        logger.info("[driver] a machine left: %s", type(exc).__name__)
    finally:
        machine.lost()


def _page(ws: Any) -> None:
    way = driver_link.page(request.headers.get(TICKET, ""))
    if way is None or not way.taken.acquire(blocking=False):
        logger.warning("[driver] a page with no good ticket was refused")
        return
    try:
        ws.max_message_size = driver_page.IN_BYTES
        driver_page.relay(ws, steel_client.connect_url(way.steel_id), way.over)
    except Exception as exc:  # noqa: BLE001 - either end closed; the run hears of it on its own
        logger.info("[driver] a page closed: %s", type(exc).__name__)
    finally:
        way.taken.release()
