"""What she is, read as it stands now: her channels, her robot's parts, what she can do on this
account, and whether what she did worked and why (`brain/tools_self.py`).

Nothing here is written down about her: each answer comes from what already holds it, so it
cannot go stale. The robot's parts are the outputs it declared (`node_store`), named by the owner's
own labels or `node_provision.PART_CATALOGUE`, and judged by the faults in its heartbeat; her
abilities are the tools offered to the account; the channels are the breakers, the monitor's
counts and the settings; what she did is the turn trace. A new part or tool appears by itself.

What cannot be known is said so, never guessed: `unknown` when nothing tells (not read, or not
tried since the server started), `unchecked` for a part the board has no way to test,
`unreachable` for every part of a robot that is not connected. Read only, his own scope only.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from pymongo.errors import PyMongoError

from app import config
from app.features import allowance, monitor, node_store, trace_store
from app.features.node_provision import PART_CATALOGUE, board_states
from app.utils import circuit_breaker

logger = logging.getLogger(__name__)

OK, FAILING, UNKNOWN, NOT_SET_UP = "ok", "failing", "unknown", "not_set_up"
FAULT, SWITCHED_OFF, UNCHECKED, UNREACHABLE = "fault", "switched_off", "unchecked", "unreachable"

# Her own name in the trace: asking how she is is not something she did.
TOOL = "self_state"
# A reason or a result's sentence, cut here: enough to say it, never a page.
WHY_MAX = 160


def _read(what: str, read: Callable[[], Any]) -> Any:
    """``read()``, or UNKNOWN when the database did not answer: one part not read leaves the
    rest of the answer standing."""
    try:
        return read()
    except PyMongoError as exc:
        logger.warning("[self] %s not read: %s", what, type(exc).__name__)
        return UNKNOWN


# ── Channels ─────────────────────────────────────────────────────────────────

def _breaker(name: str) -> str:
    """A provider by its breaker: one that is half open is not back until a call goes through, and
    one nobody called since the server started is not known."""
    if circuit_breaker.states().get(name, "CLOSED") != "CLOSED":
        return FAILING
    return OK if circuit_breaker.answered(name) else UNKNOWN


def _by_last_try(breaker: str, tool: str, runs: Any) -> str:
    """A service by its breaker and by his last try of its tool: one that answers and refuses (a
    search whose credit is spent) trips no breaker."""
    if _breaker(breaker) == FAILING:
        return FAILING
    last = next((r for r in runs if r["name"] == tool), None) if runs != UNKNOWN else None
    return UNKNOWN if last is None else OK if last["ok"] else "last_try_failed"


def _counted(what: str) -> str:
    """`voice` or `browser` by the monitor's count since the server started."""
    if not monitor.tried(what):
        return UNKNOWN
    return FAILING if monitor.fails_in_row(what) else OK


def _push(user_id: str) -> str:
    from app.features import push_tokens_store
    from app.services import apns

    if not apns.is_configured():
        return NOT_SET_UP
    return OK if push_tokens_store.tokens_for_user(user_id) else "no_phone"


def _robot_channel(node: Optional[Dict[str, Any]]) -> str:
    if node is None:
        return "not_paired"
    if not node.get("online"):
        return "offline"
    return "safe_mode" if node["telemetry"].get("safe") else OK


def channels(user_id: str, node: Any) -> Dict[str, str]:
    """Each way she reaches him and whether it works now. ``node``: `robot`."""
    return {
        "chat": _breaker(monitor.MODEL_BREAKER),
        "voice_call": _counted("voice") if config.GEMINI_API_KEY else NOT_SET_UP,
        "robot": UNKNOWN if node == UNKNOWN else _robot_channel(node),
        "phone_push": _push(user_id),
    }


def services(runs: Any) -> Dict[str, str]:
    """The outside services her abilities stand on. ``runs``: `did`."""
    from app.integrations import steel_client

    return {
        "web_search": _by_last_try("exa", "web_search", runs) if config.EXA_API_KEY else NOT_SET_UP,
        "weather": _by_last_try("weather", "weather", runs),
        "browser": _counted("browser") if steel_client.configured() else NOT_SET_UP,
        "read_aloud": _breaker("gemini_tts") if config.GEMINI_API_KEY else NOT_SET_UP,
    }


# ── The robot and its parts ──────────────────────────────────────────────────

def robot() -> Any:
    """His robot as `node_store.list_nodes` gives it, None with none paired, or UNKNOWN."""
    def read() -> Optional[Dict[str, Any]]:
        nodes = node_store.list_nodes()
        return nodes[0] if nodes else None
    return _read("the robot", read)


def _labels(node_id: str) -> Dict[str, str]:
    """What he calls each output of the robot."""
    from app.features.device_store import list_devices

    out = {}
    for d in list_devices():
        at = d.get("transport") or {}
        if at.get("node_id") == node_id and d.get("label"):
            out[str(at.get("output"))] = d["label"]
    return out


def _part_state(oid: str, node: Dict[str, Any], states: Dict[str, str]) -> Dict[str, str]:
    """One part as the board reports it. A board that is not there says nothing of its parts, and
    what it said last may have changed since."""
    if not node_store.part_present(node, oid):
        return {"state": UNREACHABLE}
    faults = node["telemetry"].get("faults")
    watch = PART_CATALOGUE.get(oid, {}).get("watch")
    why = (faults or {}).get(watch or oid)
    if why:
        return {"state": FAULT, "why": str(why)}
    if states.get(oid) == "off":
        return {"state": SWITCHED_OFF}
    if not watch:
        return {"state": UNCHECKED}
    # A firmware too old to report faults has not said it is fine.
    return {"state": OK if faults is not None else UNKNOWN}


def parts(node: Dict[str, Any]) -> List[Dict[str, str]]:
    """The robot's parts, from the outputs it declared; a control of another part is not one."""
    from app.brain import lang

    found = _read("the parts' names", lambda: _labels(node["node_id"]))
    labels = found if isinstance(found, dict) else {}
    states = board_states(node["telemetry"])
    rows = []
    for output in node["outputs"]:
        oid = output["id"]
        spec = PART_CATALOGUE.get(oid, {})
        if spec.get("part_of"):
            continue
        named = spec.get("label_en" if lang.current() == lang.EN else "label")
        row = {"part": oid, "name": labels.get(oid) or named or oid, **_part_state(oid, node, states)}
        if states.get(oid, "").isdigit():
            row["level"] = states[oid]
        rows.append(row)
    return rows


def robot_state(node: Dict[str, Any]) -> Dict[str, Any]:
    """The robot itself: its link, firmware, signal, and every fault it reports, a part's or not."""
    from app.brain.when import local_text
    from app.utils.time_awareness import parse_ts

    tel = node["telemetry"]
    out: Dict[str, Any] = {"state": _robot_channel(node), "firmware": node["firmware_version"] or UNKNOWN}
    if not node["online"]:
        out["last_seen"] = local_text(parse_ts(node["last_seen"])) if node["last_seen"] else "never"
        return out
    if isinstance(tel.get("rssi"), int):
        out["wifi_dbm"] = tel["rssi"]
    out["faults"] = tel["faults"] if "faults" in tel else UNKNOWN
    out["can"] = [c for c in node["capabilities"] if c not in node_store.OUTPUT_KINDS]
    return out


# ── What she can do ──────────────────────────────────────────────────────────

def offered(user_id: str) -> List[str]:
    """The tools this account has, on any channel (the robot's call has every one)."""
    from app.brain import tools, voice

    return [d["name"] for d in voice.declarations(robot=True, user_id=user_id)
            if d["name"] in tools.HANDLERS]


def connected() -> List[Dict[str, str]]:
    """The outside services he connected, and whether his sign-in to each still opens."""
    from app.features import connections

    return [{"name": connections.name_of(row), "state": OK if row["status"] == connections.ON else "sign_in_ended"}
            for row in connections.rows()]


def abilities(user_id: str) -> Dict[str, Any]:
    """Her abilities in people's words: on for him by group, those switched off for him, and those
    that wait for the new month once his allowance is used (`features/allowance`)."""
    from app.brain import tool_groups, tools
    from app.brain.tools_skills import tool_said

    have_now = offered(user_id)
    wait = [n for n in have_now if n not in allowance.ESSENTIAL] if allowance.over(user_id) else []
    on = [n for n in have_now if n not in wait]
    groups: Dict[str, List[str]] = {}
    for name in on:
        said = groups.setdefault(tool_groups.group_of(name) or "everyday", [])
        if tool_said(name) not in said:
            said.append(tool_said(name))
    have = {w for words in groups.values() for w in words}
    off = [tool_said(n) for n in tools.HANDLERS if n not in have_now and n not in tools.NEVER_OFFERED]
    out: Dict[str, Any] = {"on": groups, "off": [w for w in dict.fromkeys(off) if w not in have]}
    if wait:
        out["wait_for_new_month"] = [w for w in dict.fromkeys(map(tool_said, wait)) if w not in have]
    return out


# ── What she did ─────────────────────────────────────────────────────────────

def _outcome(run: Dict[str, Any]) -> Dict[str, str]:
    """How one tool run ended, and why when it did not happen."""
    result = run["result"]()
    r = result if isinstance(result, dict) else {}
    said = " ".join(str(r.get("reply") or "").split())[:WHY_MAX]
    if run["ok"]:
        return {"outcome": "done", **({"said": said} if said else {})}
    if r.get("needs_confirmation") or r.get("needs_choice"):
        return {"outcome": "waiting_for_him"}
    why = said or " ".join(str(r.get("error") or "").split())[:WHY_MAX] or UNKNOWN
    return {"outcome": "broke" if r.get("broke") else "unsure" if r.get("unsure") else "not_done",
            "why": why}


def _row(run: Dict[str, Any], outcome: Dict[str, str]) -> Dict[str, str]:
    from app.brain.tools_skills import tool_said
    from app.brain.when import local_text

    return {"at": local_text(run["at"]), "where": run["source"], "what": tool_said(run["name"]), **outcome}


def did(user_id: str) -> Any:
    """His newest tool runs, newest first (`trace_store.recent_tools`), or UNKNOWN."""
    from app.brain import tools

    runs = _read("what she did", lambda: trace_store.recent_tools(user_id))
    if runs == UNKNOWN:
        return UNKNOWN
    return [r for r in runs if r["name"] in tools.HANDLERS and r["name"] != TOOL]


def actions(runs: Any, limit: int) -> Any:
    """The last ``limit`` things she did and how each ended."""
    return UNKNOWN if runs == UNKNOWN else [_row(r, _outcome(r)) for r in runs[:limit]]


def worked(runs: Any, limit: int) -> List[str]:
    """The tools that worked among those ``actions`` gives: what a reply may say she did (`honesty`)."""
    return [] if runs == UNKNOWN else list(dict.fromkeys(r["name"] for r in runs[:limit] if r["ok"]))


def last_failed(runs: Any) -> Any:
    """The abilities whose newest try did not work, and why."""
    if runs == UNKNOWN:
        return UNKNOWN
    newest: Dict[str, Dict[str, Any]] = {}
    for r in runs:
        newest.setdefault(r["name"], r)
    failed = [(r, _outcome(r)) for r in newest.values() if not r["ok"]]
    return [_row(r, o) for r, o in failed if o["outcome"] != "waiting_for_him"]
