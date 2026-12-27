"""Focus (pomodoro) sessions in sandy_focus. A phase moves when the session is read and on the
minute runner's tick (`users_with_phase_over`, `services/schedule_runner.py`), so a phase ends
on time with the phone locked.

The robot shows it (`show_on_robots`): on a start, every change of phase and a stop, his online
robots get the session's state on their face's `focus` channel and its tone on their chime.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.brain import lang
from app.utils.tenant_db import scoped
from app.utils.time import USER_TZ, as_utc
from app.db import configure, get_db

logger = logging.getLogger(__name__)

_COLL = "sandy_focus"

# The end scene belongs to the moment the session ends. Nothing ends it on a
# timer, only the next read, so a session found over longer ago than this is closed without it:
# opening the app the next morning must not switch the devices.
END_SCENE_LATE = timedelta(minutes=2)


# The board's melodies for a session (`sandy_commands.c::_handle_buzzer`).
TONE_START, TONE_BREAK, TONE_END = "focus_start", "focus_break", "focus_end"


# What he is focusing on, on her screen: one short line (her screen fits about this much).
FACE_LABEL_MAX = 40


def _face_label(label: Any) -> str:
    """The session's label as one line of at most `FACE_LABEL_MAX` characters."""
    text = " ".join(str(label or "").split())
    return text[:FACE_LABEL_MAX].rstrip()


def _focus_payload(s: Optional[Dict[str, Any]]) -> str:
    """What her face draws (`sandy_commands.c::_handle_focus`, hand-parsed, so compact JSON):
    the phase, its seconds, the rounds he planned and how many of them are finished (a dot
    each under the time, filled when done) and what he is focusing on (`_face_label`, UTF-8
    as it is), or ``{"phase":"off"}`` with no session."""
    if not s or s.get("state") != "active":
        return json.dumps({"phase": "off"}, separators=(",", ":"))
    pe = as_utc(s.get("phase_ends_at"))
    remaining = max(0, int((pe - datetime.now(timezone.utc)).total_seconds())) if pe else 0
    phase = s.get("phase", "focus")
    # A break follows its round's focus, so that round is done; in a focus it is not yet.
    rounds_done = int(s.get("cycle_idx", 1)) - (0 if phase == "break" else 1)
    return json.dumps({"phase": phase, "remaining_sec": remaining,
                       "total_sec": _phase_total_sec(s), "rounds": int(s.get("cycles", 1)),
                       "rounds_done": max(0, rounds_done), "label": _face_label(s.get("label"))},
                      ensure_ascii=False, separators=(",", ":"))


def show_on_robots(tone: str = "", node_id: str = "") -> int:
    """The current tenant's session as it stands now, on each of his online robots' faces
    (``focus``), with ``tone`` on their chimes; ``node_id``: only that board. Only boards he
    has paired (`node_store.get_node`, scoped) and devices he owns (`send_to_device`) are
    sent to. Never fails the session: how many faces took it."""
    from app.features import device_store, node_store
    from app.integrations import robot_link
    shown = 0
    try:
        s = active_focus()
        body = _focus_payload(s)
        client = robot_link.get_robot_link()
        faces = {str((d.get("transport") or {}).get("node_id") or "")
                 for d in device_store.devices_on_output("screen") if d.get("online")}
        for nid in sorted(n for n in faces if n and (not node_id or n == node_id)):
            if node_store.get_node(nid) is None:
                continue
            shown += bool(client.send_service(f"{nid}/focus", body))
        if tone:
            for d in device_store.devices_on_output("buzzer"):
                nid = str((d.get("transport") or {}).get("node_id") or "")
                address = device_store.device_address(d)
                if d.get("online") and address and (not node_id or nid == node_id):
                    client.send_to_device(address, tone)
    except (PyMongoError, OSError, RuntimeError) as exc:  # the robot never fails a session
        logger.warning("[FocusStore] the robot was not told: %s", exc)
    return shown


def show_on_board(node_id: str, user_id: str) -> int:
    """A board of his that has just come up (`node_store.ingest_status`, cross-tenant, so the
    owner's scope is opened here): his session as it stands, no tone."""
    from app.utils.user_profiles import active_user_profile_context
    if not node_id or not user_id:
        return 0
    with active_user_profile_context({"chat_id": user_id, "user_id": user_id}):
        try:
            _catch_up()
        except PyMongoError as exc:
            logger.warning("[FocusStore] catch-up for a board failed: %s", exc)
        return show_on_robots(node_id=node_id)


def _apply_scene(name: str) -> Optional[Dict[str, Any]]:
    """A focus session's scene, only with the `scenes` switch on for him (`scene_store.offered`):
    off, the name stays on the session and nothing is switched."""
    from app.features import scene_store
    from app.utils.user_profiles import current_user_id
    if not name or not scene_store.offered(str(current_user_id() or "")):
        return None
    return scene_store.apply_scene(name)


def init_focus_store(mongo_db) -> None:
    configure(mongo_db)
    if mongo_db is not None:
        logger.info("[FocusStore] ready")


def _coll():
    return scoped(get_db(), _COLL)


def ensure_one_active(mongo_db) -> int:
    """At boot, on the raw handle: one active session per user, held by a unique index.

    The index cannot be built over a user who already has two (a double tap before it
    existed), so the extra ones are closed first, the newest kept. Returns how many."""
    newest: Dict[str, Any] = {}
    extra: List[Any] = []
    # بلا سقف: كل جلسة نشطة لازم تنقرا، والمكررة اللي برّا السقف كانت رح توقّف بناء الفهرس.
    for d in mongo_db[_COLL].find({"state": "active"}, {"user_id": 1}).sort("started_at", -1):
        if d.get("user_id") in newest:
            extra.append(d["_id"])
        else:
            newest[d.get("user_id")] = d["_id"]
    if extra:
        mongo_db[_COLL].update_many(
            {"_id": {"$in": extra}},
            {"$set": {"state": "cancelled", "ended_at": datetime.now(timezone.utc),
                      "focused_min": 0}})
        logger.warning("[FocusStore] closed %d extra active session(s)", len(extra))
    mongo_db[_COLL].create_index([("user_id", 1)], unique=True, name="one_active",
                                 partialFilterExpression={"state": "active"})
    return len(extra)


def _phase_total_sec(s: Dict[str, Any]) -> int:
    if s.get("phase", "focus") == "break":
        return int(s.get("break_min", 0)) * 60
    return int(s.get("focus_min", s.get("minutes", 0))) * 60


def active_focus() -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return None
    return coll.find_one({"state": "active"})


def start_focus(focus_min: int = 25, label: str = "", break_min: int = 0,
                cycles: int = 1, scene: str = "", end_scene: str = "") -> Dict[str, Any]:
    """يبدأ جلسة تركيز/بومودورو؛ `scene` عند البداية و`end_scene` (اختياري) عند الإنجاز."""
    coll = _coll()
    if coll is None:
        return {"ok": False}
    if _catch_up():
        return {"ok": False, "error": "already_active"}
    if not 1 <= int(focus_min) <= 240:
        return {"ok": False, "error": "bad_minutes", "message": lang.say("focus_bad_minutes")}
    focus_min = int(focus_min)
    break_min = max(0, min(120, int(break_min or 0)))
    cycles = max(1, min(12, int(cycles or 1)))
    now = datetime.now(timezone.utc)

    doc = {
        "_id": uuid.uuid4().hex,
        "label": str(label or "").strip(),
        "scene": str(scene or "").strip().lower(),
        "end_scene": str(end_scene or "").strip().lower(),
        "focus_min": focus_min,
        "break_min": break_min,
        "cycles": cycles,
        "cycle_idx": 1,
        "phase": "focus",
        "phase_ends_at": now + timedelta(minutes=focus_min),
        "started_at": now,
        "state": "active",
    }
    try:
        coll.insert_one(doc)
    except DuplicateKeyError:
        # A second «start» that raced the first past the check above (`one_active`).
        return {"ok": False, "error": "already_active"}

    # After the insert, so the start that lost the race switches nothing.
    scene_result = None
    if scene:
        try:
            scene_result = _apply_scene(scene)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[FocusStore] scene apply failed: {e}")
    show_on_robots(TONE_START)
    return {
        "ok": True, "focus_min": focus_min, "break_min": break_min,
        "cycles": cycles, "label": label, "scene": scene,
        "scene_actions": (scene_result or {}).get("actions", []),
    }


def stop_focus(completed: bool = True, end_scene: bool = True,
               chime: bool = True) -> Dict[str, Any]:
    """ينهي الجلسة: completed=True إنجاز (وبيطبّق end_scene إلا لو end_scene=False)، False إلغاء.

    The robot's ring goes either way; its end tone only with ``chime`` (not for a session
    found over long ago)."""
    for _ in range(3):      # its phase may move just as he ends it
        s = active_focus()
        if not s:
            break
        ended = _finish(s, completed=completed, end_scene=end_scene, chime=chime)
        if ended["ok"]:
            return ended
    return {"ok": False, "error": "no_session"}


def _finish(s: Dict[str, Any], *, completed: bool, end_scene: bool, chime: bool) -> Dict[str, Any]:
    """``stop_focus`` of the session as it was read, once."""
    now = datetime.now(timezone.utc)
    started = as_utc(s["started_at"])
    elapsed_min = max(0, int((now - started).total_seconds() / 60))

    # Earned focus minutes: breaks don't count; a cancel counts finished cycles plus the partial one.
    focus_min = int(s.get("focus_min", 0))
    cycle_idx = int(s.get("cycle_idx", 1))
    if completed:
        focused_min = focus_min * int(s.get("cycles", 1))
    else:
        focused_min = focus_min * (cycle_idx - 1)
        if s.get("phase", "focus") == "focus":
            pe = as_utc(s.get("phase_ends_at"))
            rem = max(0, (pe - now).total_seconds()) if pe else 0
            focused_min += max(0, int((focus_min * 60 - rem) // 60))
    focused_min = max(0, focused_min)

    if not _moved(_coll(), s, {"state": "done" if completed else "cancelled",
                              "ended_at": now, "focused_min": focused_min}):
        return {"ok": False, "error": "no_session"}
    if completed and end_scene and s.get("end_scene"):
        try:
            _apply_scene(s["end_scene"])
        except Exception:
            logger.debug("ignoring non-critical error", exc_info=True)
    show_on_robots(TONE_END if chime else "")

    return {
        "ok": True,
        "minutes": elapsed_min,
        "planned": s.get("focus_min", s.get("minutes", 0)),
        "label": s.get("label", ""),
        "completed": completed,
    }


def _advance(s: Optional[Dict[str, Any]]) -> bool:
    """ينقل الجلسة ``s`` لطورها التالي لو خلص وقته. True when it moved, here or in another
    thread that read the same row first: only the one that moves it rings and runs the scene."""
    coll = _coll()
    if coll is None or not s or s.get("state") != "active":
        return False
    pe = as_utc(s.get("phase_ends_at"))
    now = datetime.now(timezone.utc)
    if pe is None or now < pe:
        return False

    phase = s.get("phase", "focus")
    cycle_idx = int(s.get("cycle_idx", 1))
    focus_min = int(s.get("focus_min", 25))
    break_min = int(s.get("break_min", 0))
    if phase == "focus" and cycle_idx >= int(s.get("cycles", 1)):
        fresh = now - pe <= END_SCENE_LATE
        _finish(s, completed=True, end_scene=fresh, chime=fresh)
        return True

    # From when the phase ended, not now, so a late catch-up keeps the real timeline.
    if phase == "focus" and break_min > 0:
        new_end = pe + timedelta(minutes=break_min)
        if _moved(coll, s, {"phase": "break", "phase_ends_at": new_end}):
            _show_phase(pe, new_end, now, TONE_BREAK)
        return True

    new_end = pe + timedelta(minutes=focus_min)
    if not _moved(coll, s, {"phase": "focus", "cycle_idx": cycle_idx + 1, "phase_ends_at": new_end}):
        return True
    # Re-apply the scene only for a phase running now, not ones skipped while catching up.
    if s.get("scene") and new_end > now:
        try:
            _apply_scene(s["scene"])
        except Exception:
            logger.debug("ignoring non-critical error", exc_info=True)
    _show_phase(pe, new_end, now, TONE_START)
    return True


def _moved(coll, s: Dict[str, Any], change: Dict[str, Any]) -> bool:
    """The session changed as it was read (its phase's end names the phase); False when another
    thread changed it first."""
    return bool(coll.update_one({"_id": s["_id"], "state": "active", "phase_ends_at": s.get("phase_ends_at")},
                                {"$set": change}).modified_count)


def _show_phase(began: datetime, ends: datetime, now: datetime, tone: str) -> None:
    """A new phase on the robot, only one running now: a late read passes the skipped ones
    by. Its tone only when it began just now (`END_SCENE_LATE`)."""
    if ends > now:
        show_on_robots(tone if now - began <= END_SCENE_LATE else "")


def _catch_up() -> Optional[Dict[str, Any]]:
    """Advance through every phase that already ended (nothing does it on a timer); the session
    as it stands then, or None. The row the last check read is the one returned: read again, it
    was a second round trip on every chat prompt for the same row (20 Dec 2026)."""
    for _ in range(64):  # 12 cycles × 2 phases, with room to spare
        s = active_focus()
        if not _advance(s):
            return s
    return active_focus()


def users_with_phase_over(mongo_db, now: Optional[datetime] = None) -> List[str]:
    """Owners of an active session whose phase is over (raw cross-tenant read; only ids leave),
    for the minute runner to move each in its own scope."""
    if mongo_db is None:
        return []
    now = now or datetime.now(timezone.utc)
    return sorted({str(d["user_id"]) for d in mongo_db[_COLL].find(
        {"state": "active", "phase_ends_at": {"$lte": now}}, {"user_id": 1}).limit(500)
        if d.get("user_id")})


def advance(user_id: str) -> None:
    """The minute runner's move for one tenant: every phase of his that is over."""
    from app.utils.user_profiles import active_user_profile_context
    with active_user_profile_context({"chat_id": user_id, "user_id": user_id}):
        _catch_up()


def focus_status() -> Dict[str, Any]:
    s = _catch_up()
    if not s:
        return {"active": False}
    pe = as_utc(s.get("phase_ends_at"))
    now = datetime.now(timezone.utc)
    remaining_sec = max(0, int((pe - now).total_seconds())) if pe else 0
    return {
        "active": True,
        "label": s.get("label", ""),
        "scene": s.get("scene", ""),
        "phase": s.get("phase", "focus"),
        "cycle_idx": int(s.get("cycle_idx", 1)),
        "cycles": int(s.get("cycles", 1)),
        "focus_min": int(s.get("focus_min", s.get("minutes", 0))),
        "break_min": int(s.get("break_min", 0)),
        "remaining_min": remaining_sec // 60,
        "remaining_sec": remaining_sec,
        "total_sec": _phase_total_sec(s),
        "phase_ends_at_ms": int(pe.timestamp() * 1000) if pe else 0,
    }


# ── History ─────────────────────────────────────────────────────────────────


def _history_row(d: Dict[str, Any]) -> Dict[str, Any]:
    started = as_utc(d.get("started_at"))
    ended = as_utc(d.get("ended_at"))
    minutes = d.get("focused_min")
    if minutes is None and started and ended:
        minutes = int((ended - started).total_seconds() / 60)
    return {
        "id": d.get("_id"),
        "label": d.get("label", ""),
        "scene": d.get("scene", ""),
        "completed": d.get("state") == "done",
        "minutes": max(0, int(minutes or 0)),
        "cycles": int(d.get("cycles", 1)),
        "started_at": started.astimezone(USER_TZ).isoformat() if started else None,
        "ended_at": ended.astimezone(USER_TZ).isoformat() if ended else None,
    }


def focus_history(limit: int = 50, before: str = "", q: str = "") -> List[Dict[str, Any]]:
    """Finished sessions, newest first. ``before`` (a session's ``started_at`` as the app got
    it) gives the page older than that session, so the app's past-sessions page can read all of
    them a page at a time (16 Dec 2026). ``q`` keeps the sessions whose label holds it, case
    ignored. A ``before`` that does not read is ignored."""
    coll = _coll()
    if coll is None:
        return []
    limit = max(1, min(200, int(limit or 50)))
    query: Dict[str, Any] = {"state": {"$in": ["done", "cancelled"]}}
    cursor_at = _read_iso(before)
    if cursor_at is not None:
        query["started_at"] = {"$lt": cursor_at}
    words = (q or "").strip()[:80]
    if words:
        query["label"] = {"$regex": re.escape(words), "$options": "i"}
    cur = coll.find(query).sort("started_at", -1).limit(limit)
    return [_history_row(d) for d in cur]


def _read_iso(value: str) -> Optional[datetime]:
    """An ISO time with its offset, in UTC; None when empty or unreadable."""
    try:
        at = datetime.fromisoformat(str(value or "").strip())
    except ValueError:
        return None
    return as_utc(at).astimezone(timezone.utc)


# How many of a period's sessions she is handed to name; the total counts them all.
PERIOD_SESSIONS_SHOWN = 5


def focus_between(start: datetime, end: datetime) -> Dict[str, Any]:
    """His finished sessions begun in [start, end): the minutes focused in all of them and
    the newest `PERIOD_SESSIONS_SHOWN`. A session under a minute is a start that didn't happen
    and counts nowhere, as on the app's week line (`FocusWeek.swift`)."""
    coll = _coll()
    if coll is None:
        return {"minutes": 0, "count": 0, "sessions": []}
    # بلا سقف: the total counts every session in the period, so a cap would report fewer
    # minutes than he focused. One person's sessions in a year stay small.
    rows = [_history_row(d) for d in coll.find(
        {"state": {"$in": ["done", "cancelled"]}, "started_at": {"$gte": start, "$lt": end}}
    ).sort("started_at", -1)]
    rows = [r for r in rows if r["minutes"] >= 1]
    return {"minutes": sum(r["minutes"] for r in rows), "count": len(rows),
            "sessions": rows[:PERIOD_SESSIONS_SHOWN]}
