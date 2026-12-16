"""A card on her face (phase nine, `ARCHITECTURE_MAP.md` §2.4e): a big number, a small table, a
list, or one of his pictures, shown beside what she says on the robot's call.

`check` is strict: a field it does not know is refused, and every part has its size (`TITLE`,
`VALUE`, `UNIT`, `CELL`, `TABLE_ROWS`, `LIST_ROWS`); a picture is one of his own attachments.
`send` puts it on his online robots' screens as ``card:<json>`` (at most `CARD_BYTES`, counted in
bytes), drawn by the board (`sandy_screen.c::screen_show_card`); a board that does not report
`screen_card` gets one ``text:`` line instead; a picture goes the screen's image path. Never a
sound. Behind the ``face_show`` switch.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

from pymongo.errors import PyMongoError

from app.utils import flags

logger = logging.getLogger(__name__)

SWITCH = "face_show"
CAPABILITY = "screen_card"
CARD_BYTES = 900
TITLE, VALUE, UNIT, CELL = 24, 12, 8, 16
TABLE_ROWS, LIST_ROWS = 4, 5
KINDS = ("number", "table", "list", "image")
_FIELDS = {"kind", "title", "value", "unit", "rows", "image_id"}


class Refused(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def _text(value: Any, cap: int, *, required: bool = False) -> str:
    if value is not None and not isinstance(value, (str, int, float)):
        raise Refused("bad_field")
    text = " ".join(str(value if value is not None else "").split())
    if required and not text:
        raise Refused("missing")
    if len(text) > cap:
        raise Refused("too_long")
    return text


def _rows(kind: str, rows: Any) -> List[Any]:
    if not isinstance(rows, list) or not rows:
        raise Refused("missing")
    if kind == "list":
        if len(rows) > LIST_ROWS:
            raise Refused("too_long")
        return [_text(r, CELL * 2, required=True) for r in rows]
    if len(rows) > TABLE_ROWS:
        raise Refused("too_long")
    out = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 2:
            raise Refused("bad_field")
        out.append([_text(c, CELL) for c in row])
    return out


def check(args: Dict[str, Any]) -> Dict[str, Any]:
    """The card as it will be sent, or Refused (bad_kind, bad_field, missing, too_long,
    not_yours, too_big)."""
    if not isinstance(args, dict) or set(args) - _FIELDS:
        raise Refused("bad_field")
    kind = args.get("kind")
    if kind not in KINDS:
        raise Refused("bad_kind")
    card: Dict[str, Any] = {"kind": kind, "title": _text(args.get("title"), TITLE)}
    if kind == "number":
        card["value"] = _text(args.get("value"), VALUE, required=True)
        card["unit"] = _text(args.get("unit"), UNIT)
    elif kind in ("table", "list"):
        card["rows"] = _rows(kind, args.get("rows"))
    else:
        image_id = _text(args.get("image_id"), 64, required=True)
        if _picture(image_id) is None:
            raise Refused("not_yours")
        card["image_id"] = image_id
    if kind != "image" and len(payload(card).encode("utf-8")) > CARD_BYTES:
        raise Refused("too_big")
    return card


def _picture(image_id: str) -> Any:
    """His own picture's bytes (an attachment of his), or None."""
    from app.features import attachments
    doc = attachments.get(image_id)
    if not doc or doc.get("kind") != "image":
        return None
    return bytes(doc.get("data") or b"") or None


def payload(card: Dict[str, Any]) -> str:
    """``card:<json>`` for the board, empty parts left out."""
    body = {k: v for k, v in card.items() if v not in ("", None, [])}
    return "card:" + json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def line(card: Dict[str, Any]) -> str:
    """The card as one ``text:`` line, for a board that draws no card."""
    if card["kind"] == "number":
        shown = " ".join(t for t in (card.get("value"), card.get("unit")) if t)
    elif card["kind"] == "table":
        shown = "، ".join(f"{a} {b}".strip() for a, b in card["rows"])
    else:
        shown = "، ".join(card.get("rows") or [])
    text = ": ".join(t for t in (card.get("title"), shown) if t)
    while len(text.encode("utf-8")) > 250:
        text = text[:-1]
    return "text:" + text


def send(card: Dict[str, Any]) -> int:
    """On every online robot of his: how many got it."""
    from app.features import device_store, node_store, screen_sender
    from app.integrations import device_publisher
    sent = 0
    try:
        robots = [d for d in device_store.devices_on_output("screen") if d.get("online")]
        for d in robots:
            node_id = str((d.get("transport") or {}).get("node_id") or "")
            if card["kind"] == "image":
                sent += bool(screen_sender.send_image(node_id, _picture(card["image_id"]) or b"").get("ok"))
                continue
            topic = device_store.device_topic(d)
            caps = (node_store.get_node(node_id) or {}).get("capabilities") or []
            body = payload(card) if CAPABILITY in caps else line(card)
            if topic and device_publisher.get_device_publisher().send_to_topic(topic, body):
                # Recorded as a command's line is, so a reminder's timed dismiss leaves it.
                device_store.set_state(d["name"], body)
                sent += 1
    except (PyMongoError, OSError, RuntimeError) as exc:  # her face never breaks the call
        logger.warning("[face] the card was not shown: %s", exc)
    return sent
