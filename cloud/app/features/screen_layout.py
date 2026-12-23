"""How he arranged the app: his pages and every component on them (`UI_CUSTOMIZATION.md`).

His words, 20 Dec 2026: any feature, control, device or shortcut on any page, pages of his own,
every component its own size, moved, duplicated, hidden, undone and redone; and no new system
stacked on an old one. Until that morning «اليوم» and Home control were ordered lists of
`kind:ref` strings (`sandy_users.layouts`); those lists migrate here (`migrate`) and are dropped
on the first write.

One document per user, `sandy_users.ui_layout`, schema `VERSION`:

  {"version": 2, "rev": 7, "pages": [page, ...]}
  page:      {"id", "kind": "builtin"|"custom", "title", "icon", "density", "dismissed",
              "components": [component, ...]}
  component: {"id", "kind", "ref", "span", "height", "style", "icon_size", "hidden",
              "newline", "config"}

A component is one *instance*: the same feature or device can be on a page twice with different
sizes, each with its own id. `kind` is `section` (a part one of the built-in pages draws, its key
unique across pages), `feature` (a shortcut to one of Sandy's features), `device` (one of his
devices with its controls) or `page` (a link to one of his own pages). Sizes are in a 12-column
grid; `CAPS` says what each kind may take, and anything else is clamped, so a bad value never
reaches a screen. The app mirrors `CAPS`, `SECTIONS` and `FEATURES`
(`Features/Layout/Engine/ComponentCatalog.swift`, `tests/test_app_screen_layout.py`).

Everything above `# ── The store` is pure: a document in, a new document out. The app's editor
saves whole documents (`save`, with the revision it started from); talk changes one thing at a
time through `change` (`brain/tools_layout.py`). Both write through `_commit`, which keeps a
short history for undo and redo and tells the phone (`{"sync": "layout"}`).
"""

from __future__ import annotations

import copy
import hashlib
import secrets
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.features import users_store

VERSION = 2
FIELD = "ui_layout"
HISTORY_FIELD = "ui_layout_history"   # left out of `users_store.get_user`
OLD_FIELD = "layouts"   # the home-layout lists of 20 Dec 2026, read once by `migrate`

BUILTIN = ("today", "home", "life")
KINDS = ("section", "feature", "device", "page")

# Each built-in page's own parts, in the order the page had them. A key is unique across pages,
# so a part placed on another page is still known by its key alone (`SECTION_HOME`).
SECTIONS: Dict[str, Tuple[str, ...]] = {
    "today": ("sandy_line", "waiting", "up_next", "rest_of_day", "anytime", "habits", "spent"),
    "home": ("devices", "timers", "robot", "scenes", "boards"),
    "life": (),
}
SECTION_HOME: Dict[str, str] = {key: page for page, keys in SECTIONS.items() for key in keys}

# Shortcuts to Sandy's features; the app hides one whose switch is off for him.
FEATURES: Tuple[str, ...] = (
    "focus", "focus_history", "home", "robot", "weather", "photos", "reminders", "expenses",
    "tasks", "people", "skills", "rules", "suggestions", "idle", "browser", "listen", "tables",
    "persona",
)

# Shortcuts a built-in page starts with, after its parts. «اليوم» had them as a fixed row
# («places»: Focus, Home, the robot) until the row became three movable shortcuts.
STARTER: Dict[str, Tuple[str, ...]] = {"today": ("focus", "home", "robot"), "home": (), "life": ()}

STYLES = ("tile", "icon", "card", "row")
ICON_SIZES = ("medium", "small", "large")
DENSITIES = ("comfortable", "compact")
CONTROLS = ("all", "main")

# What each kind may take: (min span, max span, default span), heights, styles; the first of
# each list is the default. A device's span 0 is "its own width": half a row, or the whole row
# for a remote with more buttons than half a row holds (the app decides, it has the buttons).
CAPS: Dict[str, Dict[str, Any]] = {
    "section": {"span": (6, 12, 12), "heights": ("regular",), "styles": ("tile",)},
    "feature": {"span": (3, 12, 4), "heights": ("regular", "compact", "large"), "styles": STYLES},
    "device": {"span": (4, 12, 0), "heights": ("regular", "large"), "styles": ("tile",)},
    "page": {"span": (3, 12, 6), "heights": ("regular", "compact", "large"), "styles": STYLES},
}

# Safety caps, not product limits.
MAX_PAGES = 30
MAX_PER_PAGE = 120
MAX_TOTAL = 600
MAX_TITLE = 40
MAX_HISTORY = 20


class Stale(Exception):
    """A save from a revision that is no longer the current one; carries the current document."""

    def __init__(self, current_doc: Dict[str, Any]):
        super().__init__("stale")
        self.current = current_doc


# ── Ids ────────────────────────────────────────────────────────────────────

def new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(5)


def _ok_id(value: Any, prefixes: Tuple[str, ...]) -> bool:
    s = str(value or "")
    return (2 < len(s) <= 26 and s[:2] in prefixes
            and all(ch.isdigit() or "a" <= ch <= "z" or ch == "_" for ch in s[2:]))


def migrated_id(item: str) -> str:
    """The same id for the same old item on every read, so an edit made to a component the
    migration made finds it again before anything is written."""
    return "m_" + hashlib.sha1(item.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]


# ── Components and pages ───────────────────────────────────────────────────

def component(kind: str, ref: str, cid: Optional[str] = None, **size: Any) -> Dict[str, Any]:
    """A component with its kind's defaults; `size` overrides any of them (then `fix` clamps)."""
    caps = CAPS[kind]
    comp = {"id": cid or new_id("c_"), "kind": kind, "ref": ref, "span": caps["span"][2],
            "height": caps["heights"][0], "style": caps["styles"][0], "icon_size": ICON_SIZES[0],
            "hidden": False, "newline": False, "config": {}}
    comp.update({k: v for k, v in size.items() if k in comp and k not in ("id", "kind", "ref")})
    return fix(comp)


def fix(comp: Dict[str, Any]) -> Dict[str, Any]:
    """A component's sizes inside what its kind may take; its config to the keys it may have."""
    caps = CAPS[comp["kind"]]
    lo, hi, default = caps["span"]
    try:
        span = int(comp.get("span", default))
    except (TypeError, ValueError):
        span = default
    if not (span == 0 and default == 0):
        span = max(lo, min(hi, span or default or lo))
    comp["span"] = span
    for key, allowed in (("height", caps["heights"]), ("style", caps["styles"]), ("icon_size", ICON_SIZES)):
        if comp.get(key) not in allowed:
            comp[key] = allowed[0]
    comp["hidden"] = bool(comp.get("hidden"))
    comp["newline"] = bool(comp.get("newline"))
    raw = comp.get("config") if isinstance(comp.get("config"), dict) else {}
    config: Dict[str, str] = {}
    label = str(raw.get("label") or "").strip()[:MAX_TITLE]
    if label:
        config["label"] = label
    if comp["kind"] == "device" and raw.get("controls") in CONTROLS[1:]:
        config["controls"] = raw["controls"]
    comp["config"] = config
    return comp


def builtin_page(pid: str) -> Dict[str, Any]:
    """A built-in page as it starts: its parts in their order, then its starter shortcuts."""
    comps = [component("section", key, migrated_id("section:" + key)) for key in SECTIONS[pid]]
    comps += [component("feature", key, migrated_id("feature:" + key)) for key in STARTER[pid]]
    return {"id": pid, "kind": "builtin", "title": "", "icon": "", "density": DENSITIES[0],
            "dismissed": [], "components": comps}


def default_doc() -> Dict[str, Any]:
    return {"version": VERSION, "rev": 0, "pages": [builtin_page(pid) for pid in BUILTIN]}


def _from_v1(screen: str, old: Dict[str, Any]) -> Dict[str, Any]:
    """One screen of the home-layout lists as a page: each item a component of its kind's
    default size, the parts he took off as `dismissed`, «places» as its three shortcuts (none
    of them when he had taken the row off)."""
    page = builtin_page(screen)
    hidden = [str(x).strip().lower() for x in old.get("hidden") or []]
    comps: List[Dict[str, Any]] = []
    seen = set()
    for raw in old.get("items") or []:
        kind, _, ref = str(raw).strip().lower().partition(":")
        if kind == "section" and ref == "places":
            pairs = [("feature", key) for key in STARTER[screen]]
        elif kind in ("section", "feature", "device") and ref:
            pairs = [(kind, ref)]
        else:
            pairs = []
        for k, r in pairs:
            if (k, r) not in seen:
                seen.add((k, r))
                comps.append(component(k, r, migrated_id(f"{k}:{r}")))
    page["components"] = comps
    page["dismissed"] = [h for h in hidden if h.startswith("section:") and h[8:] in SECTIONS[screen]]
    return page


def migrate(row: Dict[str, Any]) -> Dict[str, Any]:
    """His document from a user row: the stored one, or one made from the old lists, or the
    default. Not cleaned; `clean` does that."""
    doc = row.get(FIELD)
    if isinstance(doc, dict) and doc.get("version") == VERSION and isinstance(doc.get("pages"), list):
        return copy.deepcopy(doc)
    out = default_doc()
    old = row.get(OLD_FIELD) if isinstance(row.get(OLD_FIELD), dict) else {}
    out["pages"] = [_from_v1(p["id"], old[p["id"]]) if isinstance(old.get(p["id"]), dict) else p
                    for p in out["pages"]]
    return out


def _ref_ok(kind: str, ref: str, devices: Optional[set], pages: set) -> bool:
    if kind == "section":
        return ref in SECTION_HOME
    if kind == "feature":
        return ref in FEATURES
    if kind == "device":
        return bool(ref) and (devices is None or ref in devices)
    if kind == "page":
        return ref in pages
    return False


def _clean_component(raw: Any, devices: Optional[set], pages: set, ids: set) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").strip().lower()
    ref = str(raw.get("ref") or "").strip().lower()
    if kind not in KINDS or not _ref_ok(kind, ref, devices, pages):
        return None
    cid = str(raw.get("id") or "")
    if not _ok_id(cid, ("c_", "m_")) or cid in ids:
        cid = new_id("c_")
    ids.add(cid)
    return fix({**raw, "id": cid, "kind": kind, "ref": ref})


def _clean_page(raw: Dict[str, Any], devices: Optional[set], pages: set, ids: set,
                budget: List[int]) -> Dict[str, Any]:
    pid = raw["id"]
    builtin = pid in BUILTIN
    comps: List[Dict[str, Any]] = []
    for item in raw.get("components") if isinstance(raw.get("components"), list) else []:
        if len(comps) >= MAX_PER_PAGE or budget[0] <= 0:
            break
        # A page holds no link to itself.
        if isinstance(item, dict) and str(item.get("kind")) == "page" and str(item.get("ref")) == pid:
            continue
        comp = _clean_component(item, devices, pages, ids)
        if comp:
            comps.append(comp)
            budget[0] -= 1
    dismissed = [] if not builtin else sorted({
        str(d).lower() for d in raw.get("dismissed") or []
        if str(d).lower().startswith("section:") and str(d).lower()[8:] in SECTIONS[pid]})
    title = "" if builtin else (str(raw.get("title") or "").strip()[:MAX_TITLE] or "…")
    return {"id": pid, "kind": "builtin" if builtin else "custom", "title": title,
            "icon": "" if builtin else str(raw.get("icon") or "").strip()[:60],
            "density": raw.get("density") if raw.get("density") in DENSITIES else DENSITIES[0],
            "dismissed": dismissed, "components": comps}


def clean(doc: Any, devices: Optional[set] = None) -> Dict[str, Any]:
    """A document anyone can draw: the built-in pages first in their order, his pages after in
    his; unknown pages, kinds and refs dropped (a device he deleted, a link to a page that is
    gone); ids unique; sizes clamped; caps kept. `devices` None skips the device check."""
    doc = doc if isinstance(doc, dict) else {}
    by_id: Dict[str, Dict[str, Any]] = {}
    for p in doc.get("pages") or []:
        pid = str(p.get("id") or "") if isinstance(p, dict) else ""
        if pid and pid not in by_id and (pid in BUILTIN or _ok_id(pid, ("p_",))):
            by_id[pid] = p
    custom = [pid for pid in by_id if pid not in BUILTIN][:MAX_PAGES - len(BUILTIN)]
    ids: set = set()
    budget = [MAX_TOTAL]
    pages = [_clean_page(by_id.get(pid) or builtin_page(pid), devices, set(custom), ids, budget)
             for pid in list(BUILTIN) + custom]
    try:
        rev = max(0, int(doc.get("rev") or 0))
    except (TypeError, ValueError):
        rev = 0
    return {"version": VERSION, "rev": rev, "pages": pages}


def complete(doc: Dict[str, Any]) -> Dict[str, Any]:
    """A clean document as it is drawn: a built-in page's part that is neither on any page nor
    taken off is added at its end (a part a newer app adds), never one he took off."""
    out = copy.deepcopy(doc)
    placed = {c["ref"] for p in out["pages"] for c in p["components"] if c["kind"] == "section"}
    for page in out["pages"]:
        if page["kind"] != "builtin":
            continue
        for key in SECTIONS[page["id"]]:
            if key not in placed and "section:" + key not in page["dismissed"]:
                page["components"].append(component("section", key, migrated_id("section:" + key)))
    return out


# ── Lookups ────────────────────────────────────────────────────────────────

def page_of(doc: Dict[str, Any], pid: str) -> Optional[Dict[str, Any]]:
    return next((p for p in doc["pages"] if p["id"] == pid), None)


def find(doc: Dict[str, Any], cid: str) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """(page, component) for an instance id, or (None, None)."""
    for page in doc["pages"]:
        for comp in page["components"]:
            if comp["id"] == cid:
                return page, comp
    return None, None


def page_by_name(doc: Dict[str, Any], said: str) -> Optional[str]:
    """A page id from a word: a page's id, or one of his pages by its title."""
    low = str(said or "").strip().lower()
    if not low:
        return None
    for page in doc["pages"]:
        if page["id"] == low or (page["kind"] == "custom" and page["title"].strip().lower() == low):
            return page["id"]
    return None


def _index(comps: List[Dict[str, Any]], index: Optional[int], before: str, after: str) -> int:
    ids = [c["id"] for c in comps]
    if before and before in ids:
        return ids.index(before)
    if after and after in ids:
        return ids.index(after) + 1
    if index is None:
        return len(comps)
    return max(0, min(int(index), len(comps)))


def _total(doc: Dict[str, Any]) -> int:
    return sum(len(p["components"]) for p in doc["pages"])


# ── Operations: a clean document in, a new one out; ValueError or LookupError for the caller ──

def add(doc: Dict[str, Any], pid: str, comp: Dict[str, Any], index: Optional[int] = None,
        before: str = "", after: str = "") -> Dict[str, Any]:
    out = copy.deepcopy(doc)
    page = page_of(out, pid)
    if page is None:
        raise LookupError(pid)
    if len(page["components"]) >= MAX_PER_PAGE or _total(out) >= MAX_TOTAL:
        raise ValueError("full")
    if comp["kind"] == "page" and comp["ref"] == pid:
        raise ValueError("self")
    page["components"].insert(_index(page["components"], index, before, after), comp)
    if comp["kind"] == "section":
        for p in out["pages"]:
            if "section:" + comp["ref"] in p["dismissed"]:
                p["dismissed"].remove("section:" + comp["ref"])
    return out


def remove(doc: Dict[str, Any], cid: str) -> Dict[str, Any]:
    """Takes an instance off its page. A built-in part with no other instance left anywhere is
    remembered as taken off on its own page, so it does not come back by itself."""
    out = copy.deepcopy(doc)
    page, comp = find(out, cid)
    if comp is None:
        raise LookupError(cid)
    page["components"] = [c for c in page["components"] if c["id"] != cid]
    if comp["kind"] == "section":
        still = any(c["kind"] == "section" and c["ref"] == comp["ref"]
                    for p in out["pages"] for c in p["components"])
        home = page_of(out, SECTION_HOME[comp["ref"]])
        if not still and home is not None and "section:" + comp["ref"] not in home["dismissed"]:
            home["dismissed"].append("section:" + comp["ref"])
    return out


def move(doc: Dict[str, Any], cid: str, to_page: Optional[str] = None, index: Optional[int] = None,
         before: str = "", after: str = "") -> Dict[str, Any]:
    out = copy.deepcopy(doc)
    page, comp = find(out, cid)
    if comp is None:
        raise LookupError(cid)
    target = page_of(out, to_page) if to_page else page
    if target is None:
        raise LookupError(to_page)
    if comp["kind"] == "page" and comp["ref"] == target["id"]:
        raise ValueError("self")
    if target is not page and len(target["components"]) >= MAX_PER_PAGE:
        raise ValueError("full")
    page["components"] = [c for c in page["components"] if c["id"] != cid]
    target["components"].insert(_index(target["components"], index, before, after), comp)
    return out


def resize(doc: Dict[str, Any], cid: str, **size: Any) -> Dict[str, Any]:
    """Changes one instance's size, presentation or config and nothing else on the page."""
    out = copy.deepcopy(doc)
    _, comp = find(out, cid)
    if comp is None:
        raise LookupError(cid)
    for key in ("span", "height", "style", "icon_size", "newline"):
        if size.get(key) is not None:
            comp[key] = size[key]
    if isinstance(size.get("config"), dict):
        comp["config"] = {**comp["config"], **size["config"]}
    fix(comp)
    return out


def duplicate(doc: Dict[str, Any], cid: str) -> Tuple[Dict[str, Any], str]:
    """A second instance right after the first: same thing, same size, its own id."""
    out = copy.deepcopy(doc)
    page, comp = find(out, cid)
    if comp is None:
        raise LookupError(cid)
    if len(page["components"]) >= MAX_PER_PAGE or _total(out) >= MAX_TOTAL:
        raise ValueError("full")
    twin = {**copy.deepcopy(comp), "id": new_id("c_")}
    page["components"].insert(page["components"].index(comp) + 1, twin)
    return out, twin["id"]


def set_hidden(doc: Dict[str, Any], cid: str, hidden: bool) -> Dict[str, Any]:
    out = copy.deepcopy(doc)
    _, comp = find(out, cid)
    if comp is None:
        raise LookupError(cid)
    comp["hidden"] = bool(hidden)
    return out


def page_create(doc: Dict[str, Any], title: str, icon: str = "") -> Tuple[Dict[str, Any], str]:
    out = copy.deepcopy(doc)
    title = str(title or "").strip()[:MAX_TITLE]
    if not title:
        raise ValueError("title")
    if len(out["pages"]) >= MAX_PAGES:
        raise ValueError("full")
    pid = new_id("p_")
    out["pages"].append({"id": pid, "kind": "custom", "title": title, "icon": str(icon or "")[:60],
                         "density": DENSITIES[0], "dismissed": [], "components": []})
    return out, pid


def page_rename(doc: Dict[str, Any], pid: str, title: str) -> Dict[str, Any]:
    out = copy.deepcopy(doc)
    page = page_of(out, pid)
    if page is None or page["kind"] != "custom":
        raise LookupError(pid)
    title = str(title or "").strip()[:MAX_TITLE]
    if not title:
        raise ValueError("title")
    page["title"] = title
    return out


def page_delete(doc: Dict[str, Any], pid: str) -> Dict[str, Any]:
    """Deletes one of his pages and every link to it. A built-in page cannot go."""
    out = copy.deepcopy(doc)
    page = page_of(out, pid)
    if page is None or page["kind"] != "custom":
        raise LookupError(pid)
    out["pages"] = [p for p in out["pages"] if p["id"] != pid]
    for p in out["pages"]:
        p["components"] = [c for c in p["components"] if not (c["kind"] == "page" and c["ref"] == pid)]
    return out


def page_move(doc: Dict[str, Any], pid: str, index: int) -> Dict[str, Any]:
    """Moves one of his pages among his pages (the built-in ones keep their places)."""
    out = copy.deepcopy(doc)
    page = page_of(out, pid)
    if page is None or page["kind"] != "custom":
        raise LookupError(pid)
    builtin = [p for p in out["pages"] if p["kind"] == "builtin"]
    custom = [p for p in out["pages"] if p["kind"] == "custom" and p["id"] != pid]
    at = max(0, min(int(index), len(custom)))
    out["pages"] = builtin + custom[:at] + [page] + custom[at:]
    return out


def reset(doc: Dict[str, Any], pid: Optional[str] = None) -> Dict[str, Any]:
    """One page back to how it starts (his own page emptied), or every page (his own deleted)."""
    if pid is None:
        return {**default_doc(), "rev": doc.get("rev", 0)}
    out = copy.deepcopy(doc)
    page = page_of(out, pid)
    if page is None:
        raise LookupError(pid)
    fresh = builtin_page(pid) if page["kind"] == "builtin" else {**page, "components": []}
    out["pages"] = [fresh if p["id"] == pid else p for p in out["pages"]]
    if page["kind"] == "builtin":
        # Its own parts come home: an instance of one on another page goes.
        mine = set(SECTIONS[pid])
        for p in out["pages"]:
            if p["id"] != pid:
                p["components"] = [c for c in p["components"]
                                   if not (c["kind"] == "section" and c["ref"] in mine)]
    return out


# ── The store ──────────────────────────────────────────────────────────────

def _device_names() -> set:
    """His devices' names, in the active user's scope."""
    from app.features.device_store import list_devices

    return {d["name"] for d in list_devices()}


def _row(user_id: str) -> Dict[str, Any]:
    """His layout and its undo copies, read fresh: `users_store.get_user` leaves the copies out."""
    coll = users_store.collection()
    if coll is None or not user_id:
        return {}
    return coll.find_one({"_id": user_id}, {FIELD: 1, OLD_FIELD: 1, HISTORY_FIELD: 1}) or {}


def _history(row: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    h = row.get(HISTORY_FIELD) if isinstance(row.get(HISTORY_FIELD), dict) else {}
    return {"past": list(h.get("past") or []), "future": list(h.get("future") or [])}


def _served(doc: Dict[str, Any], history: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    return {**complete(doc), "can_undo": bool(history["past"]), "can_redo": bool(history["future"])}


def _snapshot(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in doc.items() if k not in ("rev", "can_undo", "can_redo")}


def current(user_id: str) -> Dict[str, Any]:
    """His document, clean, as stored (not completed): what an operation starts from."""
    return clean(migrate(_row(user_id)), _device_names())


def get(user_id: str) -> Dict[str, Any]:
    """His pages as they are drawn, with whether there is something to undo or redo."""
    row = _row(user_id)
    return _served(clean(migrate(row), _device_names()), _history(row))


def guest() -> Dict[str, Any]:
    """What a guest sees: every built-in page as it starts, nothing kept."""
    return _served(default_doc(), {"past": [], "future": []})


def _commit(user_id: str, new: Dict[str, Any], base_rev: int,
            history: Optional[Dict[str, List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """Writes `new` if the stored revision is still `base_rev`, else raises Stale. The replaced
    document goes on the undo stack and the redo stack empties, unless `history` is given (undo
    and redo give theirs). The old home-layout lists go with the first write."""
    from app.services import schedule_sync

    coll = users_store.collection()
    row = _row(user_id)
    if coll is None or not user_id:
        return _served(new, _history(row))
    old = clean(migrate(row))
    if old["rev"] != base_rev:
        raise Stale(get(user_id))
    if history is None:
        h = _history(row)
        history = {"past": (h["past"] + [_snapshot(old)])[-MAX_HISTORY:], "future": []}
    saved = {**_snapshot(new), "rev": base_rev + 1}
    stored = row.get(FIELD)
    stored_ok = isinstance(stored, dict) and stored.get("version") == VERSION
    # The first save too: two phones saving their first at once, the second is told to read again.
    match = {"_id": user_id, **({f"{FIELD}.rev": stored.get("rev", 0)} if stored_ok else {FIELD: stored})}
    res = coll.update_one(match, {"$set": {FIELD: saved, HISTORY_FIELD: history}, "$unset": {OLD_FIELD: ""}})
    if res.matched_count == 0:
        raise Stale(get(user_id))
    schedule_sync.changed("layout")
    return _served(saved, history)


def save(user_id: str, doc: Any, base_rev: int) -> Dict[str, Any]:
    """The whole document, as the app's editor sends it, cleaned against his devices."""
    return _commit(user_id, clean(doc, _device_names()), int(base_rev))


def change(user_id: str, op: Callable[[Dict[str, Any]], Any]) -> Tuple[Dict[str, Any], Any]:
    """Applies one operation to his current document and writes it: (served document, what the
    operation gave besides the document, or None). Talk's way in."""
    doc = current(user_id)
    got = op(doc)
    new, extra = got if isinstance(got, tuple) else (got, None)
    return _commit(user_id, clean(new, _device_names()), doc["rev"]), extra


def step(user_id: str, direction: str) -> Optional[Dict[str, Any]]:
    """Undo (`back`) or redo (`forward`) one change; None when there is nothing to step to."""
    row = _row(user_id)
    h = _history(row)
    take, put = ("past", "future") if direction == "back" else ("future", "past")
    if not h[take]:
        return None
    now = clean(migrate(row))
    target = h[take].pop()
    h[put] = (h[put] + [_snapshot(now)])[-MAX_HISTORY:]
    return _commit(user_id, clean({**target, "rev": now["rev"]}, _device_names()), now["rev"], history=h)
