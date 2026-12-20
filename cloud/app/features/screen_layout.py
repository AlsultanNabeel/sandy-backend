"""How he arranged the app's screens: what shows on «اليوم» (`today`) and on Home control
(`home`), in which order, and what he took off.

His words, 20 Dec 2026: any device or any feature, wherever he wants on the screen, the main one
first. Before it the screens were fixed in code.

An item is one string, `kind:ref`:

  section:<key>   a part the screen already has (`SECTIONS[screen]`), «الجاي», his habits, his
                  devices by room…
  feature:<key>   a shortcut to one of Sandy's features (`FEATURES`), any screen
  device:<name>   one of his devices with every control it has, any screen

Kept on `sandy_users.layouts`: {screen: {"items": [...], "hidden": [...]}}. What is read back is
the arrangement as it stands: his items in his order (a device that is gone left out, an unknown
item dropped), then any of the screen's own sections he never placed and never took off (one a
newer app adds), so nothing new is lost and nothing he removed comes back. A section he takes off
goes to `hidden`; a feature or a device is just left out.

Chat, the call and the robot change it through `brain/tools_layout.py`; the app saves the whole
arrangement through `POST /api/layout/<screen>`. Either way the phone is told (`{"sync":
"layout"}`), so a change from talk shows on the screen.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.features import users_store

FIELD = "layouts"
SCREENS = ("today", "home")
KINDS = ("section", "feature", "device")

# Each screen's own parts, in the order the screen had them before he arranged anything.
SECTIONS: Dict[str, Tuple[str, ...]] = {
    "today": ("sandy_line", "waiting", "up_next", "rest_of_day", "anytime", "habits", "places", "spent"),
    "home": ("devices", "timers", "robot", "scenes", "boards"),
}

# Shortcuts to Sandy's features; the app hides one whose switch is off for him.
FEATURES: Tuple[str, ...] = (
    "focus", "focus_history", "home", "robot", "weather", "photos", "reminders", "expenses",
    "tasks", "people", "skills", "rules", "suggestions", "idle", "browser", "listen", "tables",
    "persona",
)

# A safety cap, not a product limit.
MAX_ITEMS = 80


def _ref_ok(screen: str, kind: str, ref: str, devices: Optional[set]) -> bool:
    if kind == "section":
        return ref in SECTIONS[screen]
    if kind == "feature":
        return ref in FEATURES
    if kind == "device":
        return bool(ref) and (devices is None or ref in devices)
    return False


def split(item: str) -> Tuple[str, str]:
    kind, _, ref = str(item or "").strip().partition(":")
    return kind.strip().lower(), ref.strip().lower()


def item_id(kind: str, ref: str) -> str:
    return f"{kind}:{ref}"


def _device_names() -> set:
    """His devices' names, in the active user's scope."""
    from app.features.device_store import list_devices

    return {d["name"] for d in list_devices()}


def clean(screen: str, items: Any, devices: Optional[set] = None) -> List[str]:
    """The known items of a list, each once, in its order, at most MAX_ITEMS."""
    out: List[str] = []
    for raw in items if isinstance(items, list) else []:
        kind, ref = split(raw)
        iid = item_id(kind, ref)
        if _ref_ok(screen, kind, ref, devices) and iid not in out:
            out.append(iid)
    return out[:MAX_ITEMS]


def _saved(user_id: str, screen: str) -> Dict[str, List[str]]:
    row = (users_store.get_user(user_id) or {}).get(FIELD) or {}
    mine = row.get(screen) if isinstance(row, dict) else None
    mine = mine if isinstance(mine, dict) else {}
    return {"items": list(mine.get("items") or []), "hidden": list(mine.get("hidden") or []),
            "arranged": bool(mine)}


def get(user_id: str, screen: str) -> Dict[str, Any]:
    """The screen as it stands for him: `items` in order, `hidden` (sections he took off) and
    `arranged` (False while it is the screen's own order)."""
    saved = _saved(user_id, screen)
    devices = _device_names()
    items = clean(screen, saved["items"], devices)
    hidden = [h for h in clean(screen, saved["hidden"]) if split(h)[0] == "section"]
    items += [item_id("section", s) for s in SECTIONS[screen]
              if item_id("section", s) not in items and item_id("section", s) not in hidden]
    return {"screen": screen, "items": items, "hidden": hidden, "arranged": saved["arranged"]}


def _write(user_id: str, screen: str, items: List[str], hidden: List[str]) -> None:
    from app.services import schedule_sync

    coll = users_store.collection()
    if coll is None or not user_id:
        return
    coll.update_one({"_id": user_id},
                    {"$set": {f"layouts.{screen}": {"items": items[:MAX_ITEMS], "hidden": hidden}}})
    schedule_sync.changed("layout")


def save(user_id: str, screen: str, items: Any, hidden: Any = None) -> Dict[str, Any]:
    """The whole arrangement, as the app's editor sends it. A section of the screen in neither
    list counts as taken off."""
    kept = clean(screen, items, _device_names())
    off = [h for h in clean(screen, hidden or []) if split(h)[0] == "section" and h not in kept]
    off += [item_id("section", s) for s in SECTIONS[screen]
            if item_id("section", s) not in kept and item_id("section", s) not in off]
    _write(user_id, screen, kept, off)
    return get(user_id, screen)


def _placed(items: List[str], iid: str, index: Optional[int], before: str, after: str) -> List[str]:
    rest = [i for i in items if i != iid]
    if before and before in rest:
        at = rest.index(before)
    elif after and after in rest:
        at = rest.index(after) + 1
    elif index is None:
        at = len(rest)
    else:
        at = max(0, min(index, len(rest)))
    return rest[:at] + [iid] + rest[at:]


def add(user_id: str, screen: str, iid: str, index: Optional[int] = None,
        before: str = "", after: str = "") -> Dict[str, Any]:
    """Puts an item on the screen (at the end, at `index` from 0, or by another item); one
    already there moves. Raises ValueError for an item the screen cannot show."""
    kind, ref = split(iid)
    if not _ref_ok(screen, kind, ref, _device_names()):
        raise ValueError(iid)
    now = get(user_id, screen)
    items = _placed(now["items"], item_id(kind, ref), index, before, after)
    _write(user_id, screen, items, [h for h in now["hidden"] if h != item_id(kind, ref)])
    return get(user_id, screen)


def move(user_id: str, screen: str, iid: str, index: Optional[int] = None,
         before: str = "", after: str = "") -> Dict[str, Any]:
    """Moves an item that is on the screen; raises LookupError for one that is not."""
    now = get(user_id, screen)
    if iid not in now["items"]:
        raise LookupError(iid)
    _write(user_id, screen, _placed(now["items"], iid, index, before, after), now["hidden"])
    return get(user_id, screen)


def remove(user_id: str, screen: str, iid: str) -> Dict[str, Any]:
    """Takes an item off the screen; raises LookupError for one that is not on it."""
    now = get(user_id, screen)
    if iid not in now["items"]:
        raise LookupError(iid)
    hidden = now["hidden"] + ([iid] if split(iid)[0] == "section" else [])
    _write(user_id, screen, [i for i in now["items"] if i != iid], hidden)
    return get(user_id, screen)


def reset(user_id: str, screen: str) -> Dict[str, Any]:
    """Back to the screen's own order."""
    from app.services import schedule_sync

    coll = users_store.collection()
    if coll is not None and user_id:
        coll.update_one({"_id": user_id}, {"$unset": {f"layouts.{screen}": ""}})
        schedule_sync.changed("layout")
    return get(user_id, screen)
