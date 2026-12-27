"""Control-tab API: device registry, node pairing, direct control.

  GET/POST /api/devices · PATCH/DELETE /api/devices/<name>
  POST /api/devices/<name>/control {action,value?} · /image {image_base64} · /ir-learn {button,code}
  POST /api/devices/<node_id>/rekey   the owner opens his robot's key window again
  GET /api/nodes · POST /api/nodes/pair {code,label?} · POST /api/nodes/pair/confirm {code,presence,label?}
  PATCH/DELETE /api/nodes/<node_id> · POST /api/nodes/<node_id>/wifi {ssid,password}
  POST /api/nodes/<node_id>/ir/learn · GET /api/nodes/<node_id>/ir/last
  POST /api/nodes/<node_id>/ota {force?}  his robot checks for a firmware update now
  POST /api/robot/news/seen {version}  he read what is new after his robot's update
  GET /api/diagnose
"""

from __future__ import annotations

import logging

from flask import jsonify, request

from app.api.auth_handlers import require_auth, require_tenant
from app.utils.user_profiles import (
    active_user_profile_context,
    build_user_profile,
)

logger = logging.getLogger(__name__)


# A free robot is claimed only with the code shown on its own screen; turning
# this off means a photo of the box is enough to take someone's robot.
PAIR_NEEDS_PRESENCE = True


# The newest events the app is sent at once.
_EVENTS_PAGE = 200

# What a «check for updates» that did not go out answers (`features/ota_check.check_now`).
_OTA_CODES = {"off": 404, "not_found": 404, "offline": 409, "already_asked": 429,
              "not_sent": 503, "turned_down": 409, "weak_signal": 409}


def _bad(error: str, extra: dict | None = None, code: int = 400):
    body = {"error": error}
    if extra:
        body.update(extra)
    return jsonify(body), code


def _texts(body: dict, *keys: str) -> bool:
    """Whether each of ``keys`` that ``body`` gives is a text."""
    return all(isinstance(body.get(k) or "", str) for k in keys)


def register_devices_api(app):
    # ── Devices ─────────────────────────────────────────────────────────────
    @app.route("/api/devices", methods=["GET"])
    @require_auth
    def api_devices_list(claims):
        from app.features.device_store import list_devices

        with active_user_profile_context(build_user_profile(claims)):
            return jsonify({"items": list_devices(), "demo": False}), 200

    @app.route("/api/devices", methods=["POST"])
    @require_tenant
    def api_devices_add(claims):
        from app.features.device_store import add_device

        body = request.get_json(silent=True) or {}
        if not _texts(body, "name", "label", "control_type"):
            return _bad("invalid_request")
        r = add_device(
            name=body.get("name", ""),
            label=body.get("label", ""),
            control_type=body.get("control_type", ""),
            transport=body.get("transport", {}),
            room=body.get("room", ""),
            meta=body.get("meta") or {},
        )
        if not r.get("ok"):
            return _bad(r.get("error", "add_failed"),
                        {"allowed": r.get("allowed")} if r.get("allowed") else None)
        return jsonify(r), 200

    @app.route("/api/devices/<name>", methods=["PATCH"])
    @require_tenant
    def api_devices_update(claims, name):
        from app.features.device_store import update_device

        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _bad("invalid_request")
        # Only patchable fields: a `name` key would collide with the positional arg.
        fields = {k: body[k] for k in ("label", "room", "control_type", "transport", "meta")
                  if k in body}
        r = update_device(name, **fields)
        if not r.get("ok"):
            return _bad(r.get("error", "update_failed"),
                        {"allowed": r.get("allowed")} if r.get("allowed") else None)
        return jsonify(r), 200

    @app.route("/api/devices/<name>", methods=["DELETE"])
    @require_tenant
    def api_devices_delete(claims, name):
        from app.features.device_store import delete_device

        r = delete_device(name)
        if not r.get("ok"):
            return _bad(r.get("error", "delete_failed"), code=404)
        return jsonify(r), 200

    @app.route("/api/devices/<name>/control", methods=["POST"])
    @require_tenant
    def api_devices_control(claims, name):
        from app.features.device_store import (
            command_payload,
            device_address,
            get_device,
            set_state,
        )
        from app.brain.tools_world import offline_line
        from app.integrations.robot_link import get_robot_link

        body = request.get_json(silent=True) or {}
        device = get_device(name)
        if device is None:
            return _bad("not_found", code=404)
        res = command_payload(device, body.get("action", ""), body.get("value", ""))
        if not res.get("ok"):
            return _bad(res.get("error", "bad_command"),
                        {"allowed": res.get("allowed")})
        address = device_address(device)
        if not address:
            return _bad("bad_transport")
        if device.get("board_gone"):
            # Its board is not there: nothing to send it to.
            return jsonify({"error": "device_offline",
                            "message": offline_line(device.get("label") or name)}), 409
        payload = res["payload"]
        sent = get_robot_link().send_to_device(address, payload)
        if sent.why == "offline":
            # Its link went since the board was last heard.
            return jsonify({"error": "device_offline",
                            "message": offline_line(device.get("label") or name)}), 409
        if sent:
            set_state(name, payload)
        # `why`: "no_answer" (sent, the board never said it took it) or "refused".
        return jsonify({"ok": True, "sent": bool(sent), "why": sent.why,
                        "payload": payload}), 200

    @app.route("/api/devices/<node_id>/rekey", methods=["POST"])
    @require_tenant
    def api_node_rekey(claims, node_id):
        """The owner re-keys his robot: its key is dropped and the enrolment window opens again
        (`device_keys.reopen_enrolment`). Rate limited like pairing: the window lets the
        shared key in. Another account's robot is not found."""
        from app.api.auth_handlers import check_rate_limit
        from app.features import device_keys

        who = str(claims.get("user_id") or "")
        allowed, _ = check_rate_limit(who or request.remote_addr or "unknown", scope="node_rekey")
        if not allowed:
            return _bad("too_many_attempts", code=429)
        if not device_keys.reopen_enrolment(who, node_id):
            return _bad("not_found", code=404)
        # Its open link was signed with the key just dropped: it opens again and enrols now.
        from app.integrations.robot_link import get_robot_link
        get_robot_link().renew(node_id)
        return jsonify({"ok": True, "window_min": device_keys.ENROL_WINDOW_MIN}), 200

    @app.route("/api/nodes/<node_id>/wifi", methods=["POST"])
    @require_tenant
    def api_node_wifi(claims, node_id):
        """Ask one board to switch networks; returns once sent (the next heartbeat's `ssid` shows the result)."""
        from app.features.wifi_switch import switch_network

        body = request.get_json(silent=True) or {}
        res = switch_network(node_id,
                             str(body.get("ssid", "")),
                             str(body.get("password", "")),
                             board=str(body.get("board", "brain")))
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/nodes/<node_id>/ota", methods=["POST"])
    @require_tenant
    def api_node_ota(claims, node_id):
        """Ask his robot to check for a firmware update now (`features/ota_check.py`);
        `{"force": true}` installs it even on a weak signal («update now»).
        Another account's robot, or the switch off, is not found; offline is 409; a second
        press within the minute is 429 and sends nothing."""
        from app.features.ota_check import check_now

        body = request.get_json(silent=True) or {}
        res = check_now(node_id, str(claims.get("user_id") or ""),
                        force=body.get("force") is True)
        if res.get("ok"):
            return jsonify(res), 200
        code = _OTA_CODES.get(res.get("error", ""), 400)
        return _bad(res.get("error", "not_sent"),
                    {k: v for k, v in res.items() if k not in ("ok", "error")}, code=code)

    @app.route("/api/robot/events", methods=["GET"])
    @require_auth
    def api_robot_events(claims):
        """What happened on his robot (`features/robot_events`): `?days=` (1..30, 7), `?kind=`
        (one or more, comma separated), newest first; `more` when these days hold older ones."""
        from app.features import robot_events

        try:
            days = int(request.args.get("days") or 7)
        except ValueError:
            days = 7
        with active_user_profile_context(build_user_profile(claims)):
            events = robot_events.recent(days=days, kind=request.args.get("kind") or "",
                                         limit=_EVENTS_PAGE + 1)
        return jsonify({"events": events[:_EVENTS_PAGE], "more": len(events) > _EVENTS_PAGE,
                        "keep_days": robot_events.KEEP_DAYS}), 200

    @app.route("/api/robot/news/seen", methods=["POST"])
    @require_tenant
    def api_robot_news_seen(claims):
        """He read what is new on his robot, `{version}` (`features/robot_news`): its card goes."""
        from app.features import robot_news

        body = request.get_json(silent=True) or {}
        if not robot_news.seen(str(body.get("version") or "")):
            return _bad("not_found", code=404)
        return jsonify({"ok": True}), 200

    @app.route("/api/diagnose", methods=["GET"])
    @require_tenant
    def api_diagnose(claims):
        """Why isn't a part showing up? Reports board declarations, catalogue and devices, in that order."""
        from app.config import RELEASE_ID
        from app.features.device_store import list_devices
        from app.features.node_provision import PART_CATALOGUE
        from app.features.node_store import list_nodes
        from app.integrations.robot_link import get_robot_link

        nodes = list_nodes()
        devices = list_devices()

        report = {
            "server_release": RELEASE_ID,
            # The robots' control links: how many are open, and what went over them.
            "robot_links": get_robot_link().report(),
            "catalogue_knows": sorted(PART_CATALOGUE),
            "nodes": [
                {
                    "node_id": n.get("node_id"),
                    "online": n.get("online"),
                    "firmware": n.get("firmware_version"),
                    "last_seen": n.get("last_seen"),
                    "declared_outputs": [o.get("id") for o in (n.get("outputs") or [])],
                    "telemetry_keys": sorted((n.get("telemetry") or {}).keys()),
                    "ip": (n.get("telemetry") or {}).get("ip"),
                    "board": (n.get("telemetry") or {}).get("board"),
                }
                for n in nodes
            ],
            "devices": [
                {"name": d.get("name"), "type": d.get("control_type")}
                for d in devices
            ],
        }

        declared = {o for n in nodes for o in
                    [x.get("id") for x in (n.get("outputs") or [])]}
        provisioned = {d.get("name") for d in devices}
        report["checks"] = {
            "declared_but_no_catalogue_entry":
                sorted(declared - set(PART_CATALOGUE)),
            "catalogue_has_but_board_never_declared":
                sorted(set(PART_CATALOGUE) - declared),
            "screen_device_exists": "sandy_screen" in provisioned,
        }
        return jsonify(report), 200

    @app.route("/api/devices/<name>/image", methods=["POST"])
    @require_tenant
    def api_devices_image(claims, name):
        """Send a base64 picture to a node display device (resized and chunked by screen_sender)."""
        import base64 as _b64

        from app.features.device_store import get_device
        from app.features.screen_sender import send_image

        device = get_device(name)
        if device is None:
            return _bad("not_found", code=404)

        node_id = str((device.get("transport") or {}).get("node_id", "")).strip()
        if not node_id:
            return _bad("bad_transport")

        body = request.get_json(silent=True) or {}
        if not _texts(body, "image_base64"):
            return _bad("bad_base64")
        raw_b64 = body.get("image_base64") or ""
        if not raw_b64:
            return _bad("no_image")
        # Bound the allocation before decoding.
        if len(raw_b64) > 8 * 1024 * 1024:
            return _bad("too_large")
        try:
            image_bytes = _b64.b64decode(raw_b64, validate=True)
        except Exception:  # noqa: BLE001
            return _bad("bad_base64")

        res = send_image(node_id, image_bytes)
        if not res.get("ok"):
            return _bad(res.get("error", "send_failed"), res)
        return jsonify(res), 200

    @app.route("/api/devices/<name>/ir-learn", methods=["POST"])
    @require_tenant
    def api_devices_ir_learn(claims, name):
        from app.features.device_store import learn_ir_button

        body = request.get_json(silent=True) or {}
        if not _texts(body, "button", "code"):
            return _bad("invalid_request")
        r = learn_ir_button(name, body.get("button", ""), body.get("code", ""))
        if not r.get("ok"):
            return _bad(r.get("error", "learn_failed"))
        return jsonify(r), 200

    # ── Nodes ───────────────────────────────────────────────────────────────
    @app.route("/api/nodes", methods=["GET"])
    @require_auth
    def api_nodes_list(claims):
        from app.features.node_store import list_nodes

        with active_user_profile_context(build_user_profile(claims)):
            return jsonify({"items": list_nodes(), "demo": False}), 200

    @app.route("/api/nodes/pair", methods=["POST"])
    @require_tenant
    def api_nodes_pair(claims):
        """Claim a robot; rate limited because the code is only four characters.

        A free robot needs proof of presence (202 + code on its screen, then /pair/confirm).
        """
        from app.api.auth_handlers import check_rate_limit
        from app.features.node_store import pair_node

        who = str(claims.get("user_id") or "") or request.remote_addr or "unknown"
        allowed, _ = check_rate_limit(who, scope="node_pair")
        if not allowed:
            return _bad("too_many_attempts", code=429)

        body = request.get_json(silent=True) or {}
        code = str(body.get("code", ""))
        from app.features.node_store import pair_precheck

        pre = pair_precheck(code)
        state = pre.get("state")
        if state == "claimed":
            # "Belongs to another account" is actionable (factory reset it).
            return _bad("already_claimed")
        if state == "one_robot":
            # Before any code goes to its face: nothing to type for a robot that cannot pair.
            return _bad("one_robot", code=409)
        if state in ("bad_code", "no_store"):
            return _bad(state)
        if state == "free" and PAIR_NEEDS_PRESENCE:
            from app.features import pair_presence

            tenant = str(claims.get("user_id") or "")
            ch = pair_presence.start(pre["node_id"], tenant)
            if not ch.get("ok"):
                error = ch.get("error", "pair_failed")
                return _bad(error, code=409 if error == "not_connected" else 400)
            return jsonify({"ok": True, "needs_presence": True, "node_id": pre["node_id"],
                            "sent": ch.get("sent", False),
                            "expires_in": ch.get("expires_in")}), 202
        r = pair_node(code, body.get("label", ""))
        if not r.get("ok"):
            return _bad(r.get("error", "pair_failed"))
        return jsonify(r), 200

    @app.route("/api/nodes/pair/confirm", methods=["POST"])
    @require_tenant
    def api_nodes_pair_confirm(claims):
        """Finish pairing with the six digits shown on the robot's screen."""
        from app.api.auth_handlers import check_rate_limit
        from app.features import pair_presence, robot_hands
        from app.features.node_store import pair_node, pair_precheck

        who = str(claims.get("user_id") or "") or request.remote_addr or "unknown"
        allowed, _ = check_rate_limit(who, scope="node_pair_confirm")
        if not allowed:
            return _bad("too_many_attempts", code=429)

        body = request.get_json(silent=True) or {}
        code = str(body.get("code", ""))
        pre = pair_precheck(code)
        if pre.get("state") == "claimed":
            return _bad("already_claimed")
        if pre.get("state") == "one_robot":
            return _bad("one_robot", code=409)
        if pre.get("state") not in ("free", "ours"):
            return _bad(pre.get("state") or "bad_code")
        if pre.get("state") == "free":
            # The code and the claim in one turn: nothing else about the board in between.
            with robot_hands.turn(pre["node_id"]):
                ok = pair_presence.confirm(pre["node_id"], str(claims.get("user_id") or ""),
                                           str(body.get("presence", "")))
                if not ok.get("ok"):
                    return jsonify({"ok": False, "error": ok.get("error"),
                                    "tries_left": ok.get("tries_left")}), 400
                r = pair_node(code, body.get("label", ""))
        else:
            r = pair_node(code, body.get("label", ""))
        if not r.get("ok"):
            return _bad(r.get("error", "pair_failed"))
        return jsonify(r), 200

    @app.route("/api/nodes/<node_id>", methods=["PATCH"])
    @require_tenant
    def api_nodes_rename(claims, node_id):
        from app.features.node_store import rename_node

        body = request.get_json(silent=True) or {}
        if not _texts(body, "label"):
            return _bad("invalid_request")
        r = rename_node(node_id, body.get("label", ""))
        if not r.get("ok"):
            return _bad(r.get("error", "rename_failed"), code=404)
        return jsonify(r), 200

    @app.route("/api/nodes/<node_id>/ir/learn", methods=["POST"])
    @require_tenant
    def api_nodes_ir_learn_start(claims, node_id):
        """Arm IR learn mode; the code the board catches is kept for /ir/last."""
        from app.features.node_store import get_node
        from app.integrations.robot_link import get_robot_link

        # Ownership: only a node this tenant paired.
        if get_node(node_id.strip()) is None:
            return _bad("not_found", code=404)
        sent = get_robot_link().send_to_device(f"{node_id.strip()}/ir", "learn")
        return jsonify({"ok": True, "sent": bool(sent), "why": sent.why}), 200

    @app.route("/api/nodes/<node_id>/ir/last", methods=["GET"])
    @require_tenant
    def api_nodes_ir_last(claims, node_id):
        from app.features.node_store import get_last_ir

        r = get_last_ir(node_id)
        if not r.get("ok"):
            return _bad(r.get("error", "not_found"), code=404)
        return jsonify(r), 200

    @app.route("/api/nodes/<node_id>", methods=["DELETE"])
    @require_tenant
    def api_nodes_unpair(claims, node_id):
        """Release a robot (unpair_node wipes the board first); the reply says whether the wipe reached it."""
        from app.features.node_store import unpair_node

        r = unpair_node(node_id)
        if not r.get("ok"):
            # A release that stopped halfway is the server's, and asking again finishes it.
            return _bad(r.get("error", "unpair_failed"),
                        code=503 if r.get("error") == "release_failed" else 404)
        return jsonify(r), 200
