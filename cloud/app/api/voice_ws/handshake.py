"""The signed hello a socket opens with, a call's, a radio's and the robot's own link's
(`control_ws`): who connected, which account it speaks for, and each hello let in once."""

from __future__ import annotations

import hashlib
import hmac as _hmac
import json
import time
from contextvars import ContextVar
from typing import Any, Dict

from simple_websocket import ConnectionClosed

from app.api.voice_ws._config import (
    _ANTI_REPLAY_MS, _APP_CHANNEL, _APP_DUPLEX, _HMAC_KEY, _ROBOT_CHANNEL, logger,
)
from app.api.voice_ws.memory import set_voice_channel, set_voice_identity


def _client_addr(ws) -> str:
    """Who connected: behind Heroku's router REMOTE_ADDR is the router, and the router
    appends the address it saw to X-Forwarded-For, so its last entry is the caller's."""
    environ = getattr(ws, "environ", None) or {}
    forwarded = str(environ.get("HTTP_X_FORWARDED_FOR") or "").split(",")[-1].strip()
    return forwarded or str(environ.get("REMOTE_ADDR") or "?")


# The board this connection authenticated as ("" for the app): its call is kept by it.
_device_var: ContextVar[str] = ContextVar("voice_device", default="")
# What the board says it can do in its hello (`"caps": ["listen"]`), outside the signature: a
# board that does not say so is never offered listening mode (its own limits would end the call).
_caps_var: ContextVar[tuple] = ContextVar("voice_caps", default=())
# What a board's socket is for (`"mode"` in its hello, outside the signature): ``radio`` is its
# radio (`radio_relay`), anything else, or none, the call as it always was.
_mode_var: ContextVar[str] = ContextVar("voice_mode", default="")


def _app_hello(ws, hello: Dict[str, Any], remote: str) -> bool:
    """The app's hello, on an account's token; an account that cannot be read now is our fault,
    never a session's end."""
    from app.features.users_store import AccountUnreadable
    try:
        return _account_let_in(ws, hello, remote)
    except AccountUnreadable as exc:
        logger.error("[voice_ws] the account could not be read for %s: %s", remote, exc)
        ws.send(json.dumps({"type": "error", "msg": "server_error"}))
        return False


def _account_let_in(ws, _m: Dict[str, Any], remote: str) -> bool:
    from app.api.auth_handlers import account_allows, consent_missing, verify_token
    claims = verify_token(str(_m.get("token")))
    # أي حساب مسجّل (مش «المالك» بس)؛ الهوية بتقيّد كل قراءة وكتابة بالجلسة.
    if claims and claims.get("role") in ("owner", "user") and account_allows(claims):
        uid = str(claims["user_id"])
        from app.api import compat
        if not compat.app_supported(_m.get(compat.APP_HELLO_FIELD)):
            ws.send(json.dumps({"type": "error", "msg": "update_app"}))
            return False
        if consent_missing(uid):   # his voice goes to Gemini: not before his yes
            ws.send(json.dumps({"type": "error", "msg": "consent_needed"}))
            return False
        set_voice_identity(uid)
        set_voice_channel(_APP_CHANNEL)
        # `duplex`: افتح المايك وهي بتحكي؛ القرار بالسيرفر عشان التراجع يكون بلا بناء.
        ws.send(json.dumps({"type": "auth_ok",
                            "duplex": _APP_DUPLEX}))
        logger.info("[voice_ws] app voice OK user=%s remote=%s", uid, remote)
        return True
    ws.send(json.dumps({"type": "error", "msg": "auth_fail"}))
    return False


def _authenticate(ws, remote: str) -> bool:
    """Whether the hello lets it in; one that left before it was answered is nobody's failure."""
    try:
        return _let_in(ws, remote)
    except ConnectionClosed:
        logger.info("[voice_ws] %s left before its hello was answered", remote)
        return False


def _let_in(ws, remote: str) -> bool:
    # This server thread served other connections before: whoever it spoke for
    # then must not carry over to a board nobody has paired yet.
    set_voice_identity("")
    set_voice_channel("")
    _device_var.set("")
    _caps_var.set(())
    _mode_var.set("")
    try:
        raw = ws.receive(timeout=5)
    except ConnectionClosed:
        raise
    except Exception:
        logger.warning("[voice_ws] handshake timeout from %s", remote)
        return False

    if raw is None:
        return False

    # Browser/app handshake via JWT: {"type":"hello","token":"<jwt>"}; guests are refused.
    if isinstance(raw, str) and raw.lstrip().startswith("{"):
        try:
            _m = json.loads(raw)
        except Exception:  # noqa: BLE001
            _m = None
        if isinstance(_m, dict) and _m.get("type") == "hello" and _m.get("token"):
            return _app_hello(ws, _m, remote)

    # HMAC handshake
    if _HMAC_KEY and isinstance(raw, str):
        try:
            msg = json.loads(raw)
            if msg.get("type") != "hello":
                raise ValueError("not hello")
            device_id = str(msg["device_id"])
            ts = int(msg["ts"])
            token = str(msg["hmac"])
            kv = int(msg.get("kv") or 1)

            now_ms = int(time.time() * 1000)
            if abs(now_ms - ts) > _ANTI_REPLAY_MS:
                logger.warning("[voice_ws] replay rejected from %s (delta=%d ms)", remote, abs(now_ms - ts))
                ws.send(json.dumps({"type": "error", "msg": "replay"}))
                return False

            # A board with its own key says so (`kv` 2) and is checked against it
            # alone; the shared key is refused once its own key is confirmed. Before that it
            # signs with the key it was prepared with, or the shared one when it has none.
            from app.features.device_keys import (
                KEY_VERSION, KeyUnreadable, confirm_key, enrolment_open, factory_key, get_key,
                issue_key,
            )
            try:
                record = get_key(device_id)
                first_key = factory_key(device_id) if kv != KEY_VERSION else None
            except KeyUnreadable:
                # Our fault (the storage key), not the board's: no lockout, key kept.
                logger.error("[voice_ws] key record of %s cannot be read — check "
                             "SANDY_LTM_KEY", device_id)
                ws.send(json.dumps({"type": "error", "msg": "server_error"}))
                return False
            if kv == KEY_VERSION:
                if not record:
                    # Revoked or never issued: the board re-enrols with the shared key.
                    logger.warning("[voice_ws] %s signed with a key we do not hold",
                                   device_id)
                    ws.send(json.dumps({"type": "error", "msg": "key_unknown"}))
                    return False
                sign_key = record["key"]
            else:
                sign_key = first_key or _HMAC_KEY

            expected = _hmac.new(
                sign_key,
                f"{device_id}{ts}".encode(),
                hashlib.sha256,
            ).hexdigest()
            if not _hmac.compare_digest(expected, token):
                logger.warning("[voice_ws] HMAC invalid from %s", remote)
                ws.send(json.dumps({"type": "error", "msg": "auth_fail"}))
                return False
            if _hello_seen_before(device_id, ts, token):
                # The same signed hello again inside its window: a recording, not the board.
                logger.warning("[voice_ws] hello from %s replayed (remote=%s)", device_id, remote)
                ws.send(json.dumps({"type": "error", "msg": "replay"}))
                return False
            if kv == KEY_VERSION and record["state"] == "issued":
                confirm_key(device_id)

            # الروبوت بيحكي باسم صاحبه المسجّل بالوحدة؛ لوح غير مربوط بيحكي بلا ذاكرة شخص.
            from app.features.node_store import get_node_any_tenant
            node = get_node_any_tenant(device_id, strict=True) or {}
            owner = str(node.get("user_id") or "")
            own_key = bool(record) and record["state"] == "confirmed"
            if kv != KEY_VERSION and owner and (own_key or not enrolment_open(device_id)):
                # Paired and on the shared key though it has its own (its memory was wiped), or
                # past its window without taking one: the shared key would speak for it for
                # ever. Its owner re-keys it, and it is told so.
                logger.warning("[voice_ws] shared key refused for %s, it needs its own "
                               "— re-key needed (remote=%s)",
                               device_id, remote)
                ws.send(json.dumps({"type": "error", "msg": "rekey_needed"}))
                return False
            if owner:
                set_voice_identity(owner)
            else:
                logger.warning("[voice_ws] device %s is not paired to anyone", device_id)
            set_voice_channel(_ROBOT_CHANNEL)
            _device_var.set(device_id)
            caps = msg.get("caps")
            _caps_var.set(tuple(str(c) for c in caps[:8]) if isinstance(caps, list) else ())
            _mode_var.set("radio" if msg.get("mode") == "radio" else "")

            reply: Dict[str, Any] = {"type": "auth_ok"}
            if not owner:
                # Nobody's yet: its control link takes the pairing code and its erase only.
                reply["limited"] = True

            # A paired board still on the shared key gets its own key in this reply.
            if kv != KEY_VERSION and owner:
                try:
                    own = issue_key(device_id)
                    if own:
                        reply["device_key"] = own
                except Exception as exc:  # noqa: BLE001 — enrolment is extra, not a gate
                    logger.warning("[voice_ws] device key issue failed for %s: %s",
                                   device_id, exc)

            ws.send(json.dumps(reply))
            logger.info("[voice_ws] auth OK device=%s owner=%s remote=%s key=%s",
                        device_id, owner or "—", remote,
                        "own" if kv == KEY_VERSION else
                        ("issued" if "device_key" in reply else "shared"))
            return True
        except (KeyError, TypeError, ValueError) as exc:
            # The hello itself is malformed: the board's doing, and it backs off.
            logger.warning("[voice_ws] handshake error from %s: %s", remote, exc)
            ws.send(json.dumps({"type": "error", "msg": "bad_handshake"}))
            return False
        except ConnectionClosed:
            raise
        except Exception as exc:  # noqa: BLE001 — anything else is ours (a database read)
            logger.error("[voice_ws] handshake failed on our side for %s: %s", remote, exc)
            ws.send(json.dumps({"type": "error", "msg": "server_error"}))
            return False

    # No device key configured: a board's hello is refused, never let in open.
    if not _HMAC_KEY:
        logger.error("[voice_ws] SANDY_WS_HMAC_KEY is not set, refusing %s", remote)
        ws.send(json.dumps({"type": "error", "msg": "auth_not_configured"}))
        return False

    ws.send(json.dumps({"type": "error", "msg": "auth_fail"}))
    return False


# Each signed hello is let in once, across workers: kept past its ±30 s window, then the
# database drops it by itself.
_HELLOS = "sandy_voice_hellos"
_HELLO_KEPT_S = 2 * _ANTI_REPLAY_MS // 1000 + 60
_hello_index_on: Any = None   # the database its TTL index was made on


def _hello_seen_before(device_id: str, ts: int, token: str) -> bool:
    """Record this hello; True when it was already used. Raises on a database failure
    (the handshake answers that as our fault)."""
    global _hello_index_on
    from datetime import datetime, timezone

    from pymongo.errors import DuplicateKeyError

    from app.db import get_db

    db = get_db()
    if db is None:
        return False
    coll = db[_HELLOS]
    if _hello_index_on is not db:
        coll.create_index("at", expireAfterSeconds=_HELLO_KEPT_S)
        _hello_index_on = db
    seen = hashlib.sha256(f"{device_id}|{ts}|{token}".encode()).hexdigest()
    try:
        coll.insert_one({"_id": seen, "at": datetime.now(timezone.utc)})
    except DuplicateKeyError:
        return True
    return False
