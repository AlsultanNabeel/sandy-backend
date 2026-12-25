"""Firmware update endpoints for the robot (features/firmware_store).

  GET  /api/firmware/manifest?device_id=&v=   what the robot should run (204 = nothing, or
                                              not now: `features/ota_night`)
  GET  /api/firmware/image/<version>          the signed image, streamed
  POST /api/firmware/publish | /api/firmware/rollout   Bearer SANDY_FIRMWARE_TOKEN
  POST /api/firmware/board-key                the same: a board being prepared, and its first key

The GETs are public: robots have no account, and boards verify the signature. A publish is
checked here too, against the same public key the boards carry (`fw_pubkey.pem`): a release
no board would accept is refused before it is stored and offered. A
``board`` other than ``brain`` is a retired camera or room board asking: 400, nothing
offered.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import logging
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from flask import Response, jsonify, request

from app.features import device_keys, firmware_store, node_store, ota_night

logger = logging.getLogger(__name__)

# The key compiled into the robot's firmware (`sandy_ota.c` verifies with it).
PUBKEY_PATH = Path(__file__).resolve().parents[3] / "firmware" / "brain-core" / "main" / "fw_pubkey.pem"


@functools.lru_cache(maxsize=1)
def _public_key():
    """The boards' public key, or None when it cannot be read (every publish is then refused)."""
    try:
        key = serialization.load_pem_public_key(PUBKEY_PATH.read_bytes())
    except (OSError, ValueError) as exc:
        logger.error("[firmware] the public key at %s cannot be read: %s", PUBKEY_PATH, exc)
        return None
    return key if isinstance(key, ec.EllipticCurvePublicKey) else None


def signature_ok(version: str, image: bytes, signature_hex: str) -> bool:
    """Whether ``signature_hex`` signs ``sandy-fw|<version>|<size>|<sha256>`` (ECDSA P-256,
    DER, as `scripts/publish_firmware.py` signs it and the boards check it)."""
    key = _public_key()
    try:
        signature = bytes.fromhex(signature_hex or "")
    except ValueError:
        return False
    if key is None or not signature:
        return False
    message = f"sandy-fw|{version}|{len(image)}|{hashlib.sha256(image).hexdigest()}".encode()
    try:
        key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        return True
    except InvalidSignature:
        return False


def _publisher_ok() -> bool:
    from app.config import SANDY_FIRMWARE_TOKEN
    if not SANDY_FIRMWARE_TOKEN:
        return False
    got = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    return bool(got) and hmac.compare_digest(got.encode(), SANDY_FIRMWARE_TOKEN.encode())


def register_firmware_api(app):
    @app.route("/api/firmware/manifest", methods=["GET"])
    def firmware_manifest():
        device_id = (request.args.get("device_id") or "").strip()[:64]
        current = (request.args.get("v") or "").strip()[:32]
        if not firmware_store.is_brain(request.args.get("board")):
            return jsonify({"error": "bad_board"}), 400
        m = firmware_store.manifest_for(device_id, current)
        if not m or not ota_night.may_offer(device_id):   # held for the night: «nothing now»
            return "", 204
        m["url"] = f"/api/firmware/image/{m['version']}"
        return jsonify(m), 200

    @app.route("/api/firmware/image/<version>", methods=["GET"])
    def firmware_image(version):
        if not firmware_store.is_brain(request.args.get("board")):
            return jsonify({"error": "bad_board"}), 400
        chunks = firmware_store.image_chunks(version)
        if chunks is None:
            return jsonify({"error": "not_found"}), 404
        rel = firmware_store.release(version)
        size = rel.get("size") if rel else None
        headers = {"Content-Length": str(size)} if size else {}
        return Response(chunks, mimetype="application/octet-stream", headers=headers)

    @app.route("/api/firmware/publish", methods=["POST"])
    def firmware_publish():
        if not _publisher_ok():
            return jsonify({"error": "unauthorized"}), 401
        f = request.files.get("image")
        if f is None:
            return jsonify({"error": "image_required"}), 400
        image = f.read(firmware_store.MAX_IMAGE_BYTES + 1)
        form = request.form
        try:
            rollout = int(form.get("rollout") or 0)
        except ValueError:
            return jsonify({"error": "bad_rollout"}), 400
        if not firmware_store.is_brain(form.get("board")):
            return jsonify({"error": "bad_board"}), 400
        version, signature = (form.get("version") or "").strip(), form.get("signature") or ""
        if not signature_ok(version, image, signature):
            logger.warning("[firmware] a publish of %s with a signature the boards would refuse",
                           version[:32])
            return jsonify({"error": "bad_signature"}), 400
        canary = [c for c in (form.get("canary") or "").split(",") if c.strip()]
        r = firmware_store.publish(
            version, image, signature,
            rollout=rollout, canary=canary, notes=form.get("notes") or "",
            news={"ar": form.get("news_ar") or "", "en": form.get("news_en") or ""})
        return jsonify(r), (200 if r.get("ok") else 400)

    @app.route("/api/firmware/rollout", methods=["POST"])
    def firmware_rollout():
        if not _publisher_ok():
            return jsonify({"error": "unauthorized"}), 401
        body = request.get_json(silent=True) or {}
        try:
            rollout = int(body.get("rollout"))
        except (TypeError, ValueError):
            return jsonify({"error": "bad_rollout"}), 400
        if not firmware_store.is_brain(body.get("board")):
            return jsonify({"error": "bad_board"}), 400
        canary = body.get("canary")
        r = firmware_store.set_rollout(str(body.get("version") or ""), rollout,
                                       canary if isinstance(canary, list) else None)
        return jsonify(r), (200 if r.get("ok") else 400)

    @app.route("/api/firmware/board-key", methods=["POST"])
    def firmware_board_key():
        if not _publisher_ok():
            return jsonify({"error": "unauthorized"}), 401
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        code = str(body.get("pair") or "").strip()
        node_id = node_store.code_to_node_id(code)
        if len(code) < 4 or not node_id:
            return jsonify({"error": "bad_code"}), 400
        why = device_keys.register_factory_key(node_id, str(body.get("key") or ""),
                                               replace=body.get("replace") is True)
        if why:
            return jsonify({"error": why}), 409 if why in ("paired", "exists") else 400
        return jsonify({"ok": True, "node_id": node_id}), 200
