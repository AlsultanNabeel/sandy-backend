"""`screen_layout`: arrange the app from the chat and the call, the robot's call included, with
every verb the app's editor has (`features/screen_layout`): put a device, a feature, a part of a
page or a link to one of his pages on any page, take it off, move it (on its page or to another),
size it, duplicate it, hide it and show it again; make, rename, move and delete his own pages;
undo, redo, and put a page or all of them back as they were.

His words, 20 Dec 2026: every feature, however small, from every place; the editor and this tool
write the same document through the same engine. No question first: a layout is one word away
from back (`undo`), and nothing leaves the phone. The phone is told at once, so the screen follows.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import screen_layout as SL

ACTIONS = ("show", "add", "remove", "move", "resize", "duplicate", "hide", "unhide",
           "page_create", "page_rename", "page_delete", "page_move", "undo", "redo", "reset")
SIZES = ("small", "medium", "large", "full")
_ALL_SECTIONS = sorted(SL.SECTION_HOME)
_THING = {"type": "string", "description": (
    "جهاز باسمه، أو مفتاح من features أو sections، أو id عنصر من show. "
    "A device by name, a feature or section key, or an item id from show.")}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "screen_layout",
     "description": (
         "ترتيب صفحات التطبيق كلها: today «اليوم» (الرئيسية)، home «البيت»، life «حياتي»، وصفحاته "
         "الخاصة باسمها. add «حطّيلي المروحة بالرئيسية»؛ remove «شيلي العادات»؛ move «طلّعي الطقس لفوق»، "
         "«انقلي المروحة لصفحة المطبخ» (to_page)؛ resize «كبّري زر التركيز» (size أو span من 12)؛ "
         "duplicate؛ hide/unhide؛ page_create «اعمليلي صفحة اسمها المطبخ» (زرها بينحط لحاله على page)؛ page_rename؛ page_delete؛ "
         "page_move؛ undo «رجّعي آخر تغيير»؛ redo؛ reset «رجّعي الرئيسية زي ما كانت» (بلا page: كل "
         "الصفحات)؛ show شو عليها. اعملي فوراً بلا سؤال. "
         f"features: {', '.join(SL.FEATURES)}. sections: {', '.join(_ALL_SECTIONS)}. "
         "Arrange every page of the app: any device, feature, part or page link, anywhere, any size."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "page": {"type": "string", "description": "today (الافتراضي)، home، life، أو اسم صفحة من صفحاته"},
         "device": {"type": "string", "description": "جهاز من أجهزته باسمه"},
         "feature": {"type": "string", "enum": list(SL.FEATURES)},
         "section": {"type": "string", "enum": _ALL_SECTIONS},
         "link": {"type": "string", "description": "اسم صفحة من صفحاته، لزر بيفتحها"},
         "item": {**_THING, "description": "id عنصر من show، لما يكون في نسختين. An item id from show."},
         "to_page": {"type": "string", "description": "الصفحة اللي ينتقل إلها (move)"},
         "place": {"type": "string", "enum": ["top", "bottom"], "description": "فوق أو تحت"},
         "position": {"type": "integer", "description": "رقم المكان من فوق، 1 أول واحد"},
         "before": {**_THING, "description": "قبل هاد العنصر. Before this item."},
         "after": {**_THING, "description": "بعد هاد العنصر. After this item."},
         "size": {"type": "string", "enum": list(SIZES), "description": "صغير، وسط، كبير، عرض الصفحة"},
         "span": {"type": "integer", "description": "العرض من 12"},
         "height": {"type": "string", "enum": ["compact", "regular", "large"]},
         "style": {"type": "string", "enum": list(SL.STYLES)},
         "icon_size": {"type": "string", "enum": list(SL.ICON_SIZES)},
         "newline": {"type": "boolean", "description": "يبلش سطر جديد"},
         "label": {"type": "string", "description": "اسمه هو للعنصر"},
         "title": {"type": "string", "description": "اسم الصفحة (page_create، page_rename الاسم الجديد)"}},
         "required": ["action"]}},
]


def _thing(said: str) -> Optional[Tuple[str, str]]:
    """(kind, ref) from a word: a section, a feature or one of his devices by name or label."""
    from app.brain.tools_world import _resolve_device

    key = str(said or "").strip().lower()
    if not key:
        return None
    kind, _, ref = key.partition(":")
    if ref and kind in SL.KINDS:
        return kind, ref
    if key in SL.SECTION_HOME:
        return "section", key
    if key in SL.FEATURES:
        return "feature", key
    device = _resolve_device(key)
    return ("device", device["name"]) if device else None


def _on_page(doc: Dict[str, Any], pid: str, said: str) -> Optional[str]:
    """An instance id on the page from a word: an id itself, or the first instance of a thing
    (one he can see before a hidden one)."""
    page = SL.page_of(doc, pid)
    said = str(said or "").strip()
    if page is None or not said:
        return None
    if any(c["id"] == said for c in page["components"]):
        return said
    thing = _thing(said)
    if thing is None:
        return None
    hits = sorted((c for c in page["components"] if (c["kind"], c["ref"]) == thing), key=lambda c: c["hidden"])
    return hits[0]["id"] if hits else None


def _named(args: Dict[str, Any], doc: Dict[str, Any]) -> Tuple[Optional[Tuple[str, str]], str]:
    """(kind, ref) for the thing the call names, and what he said."""
    for kind in ("section", "feature"):
        if args.get(kind):
            return (kind, str(args[kind]).strip().lower()), str(args[kind])
    if args.get("device"):
        return _thing(str(args["device"])), str(args["device"])
    if args.get("link"):
        pid = SL.page_by_name(doc, str(args["link"]))
        return (("page", pid) if pid else None), str(args["link"])
    return None, ""


class _Unknown(Exception):
    """A word in the call that names nothing here: said back, nothing moved."""


def _known(args: Dict[str, Any]) -> None:
    """Every word taken from a list is on it (`_Unknown` otherwise), whatever the action."""
    for name, spec in SCHEMAS[0]["parameters"]["properties"].items():
        said = args.get(name)
        if said in (None, "") or "enum" not in spec or name == "action":
            continue
        args[name] = str(said).strip().lower()
        if args[name] not in spec["enum"]:
            raise _Unknown(str(said))


def _beside(doc: Dict[str, Any], pid: str, said: Any) -> str:
    """The item he named to go before or after; one that is not on the page is `_Unknown`."""
    if said in (None, ""):
        return ""
    linked = SL.page_by_name(doc, str(said))
    found = _on_page(doc, pid, str(said)) or (_on_page(doc, pid, f"page:{linked}") if linked else None)
    if found is None:
        raise _Unknown(str(said))
    return found


def _where(doc: Dict[str, Any], pid: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if args.get("place") == "top":
        return {"index": 0}
    if args.get("place") == "bottom":
        return {}
    if args.get("position") not in (None, ""):
        return {"index": max(0, int(args["position"]) - 1)}
    return {"before": _beside(doc, pid, args.get("before")), "after": _beside(doc, pid, args.get("after"))}


def _size(kind: str, args: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    lo, _, default = SL.CAPS[kind]["span"]
    if args.get("size") in SIZES:
        out["span"] = {"small": lo, "medium": default or 6, "large": 8, "full": 12}[args["size"]]
    if args.get("span") not in (None, ""):
        out["span"] = int(args["span"])
    for key in ("height", "style", "icon_size", "newline"):
        if args.get(key) not in (None, ""):
            out[key] = args[key]
    if str(args.get("label") or "").strip():
        out["config"] = {"label": str(args["label"]).strip()}
    return out


def _shown(layout: Dict[str, Any], pid: str) -> Dict[str, Any]:
    """What the model reads back: his pages, and the asked page's items in order."""
    page = SL.page_of(layout, pid) or layout["pages"][0]
    items = [{"id": c["id"], "what": f"{c['kind']}:{c['ref']}", "span": c["span"], "style": c["style"],
              **({"hidden": True} if c["hidden"] else {}),
              **({"label": c["config"]["label"]} if c["config"].get("label") else {})}
             for c in page["components"]]
    return {"ok": True, "page": page["id"], "items": items,
            "pages": [{"id": p["id"], "title": p["title"] or p["id"]} for p in layout["pages"]],
            "can_undo": layout.get("can_undo", False), "can_redo": layout.get("can_redo", False)}


def _title(args: Dict[str, Any], doc: Dict[str, Any], but: str = "") -> Tuple[str, Optional[Dict[str, Any]]]:
    """(the page's name, or a refusal in her words): none, too long to fit, or another page's."""
    title = str(args.get("title") or "").strip()
    if not title:
        return "", refused("no_title", reply=lang.say("layout_page_title"))
    if len(title) > SL.MAX_TITLE:
        return "", refused("title_too_long", reply=lang.say("layout_page_long", n=lang.number(SL.MAX_TITLE)))
    if SL.page_by_name(doc, title) not in (None, but):
        return "", refused("title_taken", reply=lang.say("layout_page_taken", title=title))
    return title, None


def _pages(uid: str, args: Dict[str, Any], doc: Dict[str, Any], action: str) -> Dict[str, Any]:
    if action == "page_create":
        title, no = _title(args, doc)
        if no:
            return no
        # Its button goes on the page he named, else the main one: the app opens a page from a link.
        on = SL.page_by_name(doc, str(args.get("page") or "today"))
        if not on:
            return refused("no_such_page", reply=lang.say("layout_page_missing"))

        def made(d: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
            out, pid = SL.page_create(d, title)
            return SL.add(out, on, SL.component("page", pid)), pid

        layout, pid = SL.change(uid, made)
        return {**_shown(layout, pid), "changed": pid, "link_added_on": on}
    pid = SL.page_by_name(doc, str(args.get("page") or ""))
    if not pid or pid in SL.BUILTIN:
        return refused("not_his_page", reply=lang.say("layout_page_missing"))
    if action == "page_rename":
        title, no = _title(args, doc, pid)
        if no:
            return no
        layout, _ = SL.change(uid, lambda d: SL.page_rename(d, pid, title))
        return {**_shown(layout, pid), "changed": pid}
    if action == "page_delete":
        layout, _ = SL.change(uid, lambda d: SL.page_delete(d, pid))
        return {**_shown(layout, "today"), "changed": pid}
    index = len(doc["pages"]) if args.get("place") == "bottom" else 0
    if args.get("place") != "top" and args.get("position") not in (None, ""):
        index = max(0, int(args["position"]) - 1)
    layout, _ = SL.change(uid, lambda d: SL.page_move(d, pid, index))
    return {**_shown(layout, pid), "changed": pid}


def _items(uid: str, args: Dict[str, Any], doc: Dict[str, Any], pid: str, action: str) -> Dict[str, Any]:
    thing, said = _named(args, doc)
    if action == "add":
        if thing is None:
            if said:
                return refused("not_found", reply=lang.say("not_found_named", said=said) + ".")
            return refused("nothing_named", reply=lang.say("layout_which"))
        comp = SL.component(thing[0], thing[1], **_size(thing[0], args))
        layout, _ = SL.change(uid, lambda d: SL.add(d, pid, comp, **_where(d, pid, args)))
        return {**_shown(layout, pid), "changed": comp["id"]}
    cid = _on_page(doc, pid, str(args.get("item") or ""))
    if cid is None and thing is not None:
        cid = _on_page(doc, pid, f"{thing[0]}:{thing[1]}")
    if cid is None:
        if thing is None and not said and not args.get("item"):
            return refused("nothing_named", reply=lang.say("layout_which"))
        return refused("not_on_page", reply=lang.say("layout_not_there"))
    _, comp = SL.find(doc, cid)
    if action == "remove":
        layout, _ = SL.change(uid, lambda d: SL.remove(d, cid))
    elif action == "move":
        to = SL.page_by_name(doc, str(args.get("to_page") or "")) if args.get("to_page") else pid
        if not to:
            return refused("no_such_page", reply=lang.say("layout_page_missing"))
        layout, _ = SL.change(uid, lambda d: SL.move(d, cid, to, **_where(d, to, args)))
        pid = to
    elif action == "resize":
        size = _size(comp["kind"], args)
        if not size:
            return refused("no_size", reply=lang.say("layout_which_size"))
        layout, _ = SL.change(uid, lambda d: SL.resize(d, cid, **size))
    elif action == "duplicate":
        layout, cid = SL.change(uid, lambda d: SL.duplicate(d, cid))
    else:
        layout, _ = SL.change(uid, lambda d: SL.set_hidden(d, cid, action == "hide"))
    return {**_shown(layout, pid), "changed": cid}


def screen_layout(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    if action not in ACTIONS:
        return refused(f"unknown action {action!r}")
    uid = ctx.user_id
    doc = SL.current(uid)
    pid = SL.page_by_name(doc, str(args.get("page") or "today"))
    try:
        _known(args)
        if action.startswith("page_"):
            return _pages(uid, args, doc, action)
        if action in ("undo", "redo"):
            layout = SL.step(uid, "back" if action == "undo" else "forward")
            if layout is None:
                return refused("nothing_to_" + action, reply=lang.say("layout_nothing_" + action))
            return {**_shown(layout, pid or "today"), "reply": lang.say("layout_" + action)}
        if not pid:
            return refused("no_such_page", reply=lang.say("layout_page_missing"))
        if action == "reset":
            target = pid if args.get("page") else None
            layout, _ = SL.change(uid, lambda d: SL.reset(d, target))
            return {**_shown(layout, pid), "reply": lang.say("layout_reset")}
        if action == "show":
            return _shown(SL.get(uid), pid)
        return _items(uid, args, doc, pid, action)
    except _Unknown as exc:
        return refused("unknown_word", reply=lang.say("layout_unknown", said=str(exc)[:40]))
    except ValueError:
        return refused("cannot_show", reply=lang.say("layout_cannot"))
    except LookupError:
        return refused("not_on_page", reply=lang.say("layout_not_there"))
    except SL.Stale:
        return refused("changed_meanwhile", reply=lang.say("layout_changed_meanwhile"))


HANDLERS = {"screen_layout": screen_layout}
