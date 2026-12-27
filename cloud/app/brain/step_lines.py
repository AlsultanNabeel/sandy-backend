"""What she is doing now, in one line from the tool and its words (phase nine,
`ARCHITECTURE_MAP.md` §2.4e): «بدوّر على «أسعار الذهب»»، «بقرا mostaql.com».

Each tool has its own sentence (`lang` phrase ``step_<tool>``), in the turn's language, filled only
from the fields allowed here, each cut to `CUT` characters: never a form's values, a sealed field,
or anything a page said. A tool with no sentence is «عم اشتغل…». The chat sends it beside the
tool's name (`{"step", "line"}`), the call beside its working frame, a background job keeps it as
its step. Behind the ``live_status`` switch.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple

from app.brain import lang
from app.utils import flags

SWITCH = "live_status"
CUT = 40
THINK = "think"


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def _cut(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= CUT else text[: CUT - 1].rstrip() + "…"


def _site(url: Any) -> str:
    from app.features.web_page import site_of
    return _cut(site_of(str(url or "")))


def _list_name(name: Any) -> str:
    from app.blocks.kinds import LIST, get_kind
    kind = get_kind(LIST, str(name or ""))
    if kind is None:
        return ""
    return kind.en if lang.current() == lang.EN else kind.ar


def _list_add(args: Mapping[str, Any]) -> str:
    text, where = _cut(args.get("text")), _list_name(args.get("list"))
    if not text:
        return lang.say("step_other")
    return lang.say("step_list_add_to", text=text, list=where) if where else lang.say("step_list_add", text=text)


def _ours(words: str) -> str:
    """The model's own words (a search, a query) only when they are in the turn's language: an
    Arabic search in an English turn made the whole line read Arabic (13 Dec 2026)."""
    return words if words and lang.of(words, fallback=lang.current()) == lang.current() else ""


def _web_search(args: Mapping[str, Any]) -> str:
    query = _ours(_cut(args.get("query")))
    return lang.say("step_web_search", query=query) if query else lang.say("step_web_search_any")


def _recall(args: Mapping[str, Any]) -> str:
    q = _ours(_cut(args.get("query")))
    return lang.say("step_recall", q=q) if q else lang.say("step_recall_period")


def _weather(args: Mapping[str, Any]) -> str:
    city = _cut(args.get("city"))
    return lang.say("step_weather", city=city) if city else lang.say("step_weather_home")


def _table(args: Mapping[str, Any]) -> str:
    table = _cut(args.get("table"))
    return lang.say("step_table_query", table=table) if table else lang.say("step_table_any")


def _task(args: Mapping[str, Any]) -> str:
    title = _cut(args.get("title"))
    return lang.say("step_task_create", title=title) if title else lang.say("step_task_any")


def _site_line(key: str):
    def line(args: Mapping[str, Any]) -> str:
        site = _site(args.get("url"))
        return lang.say(key, site=site) if site else lang.say("step_other")
    return line


def _person(key: str):
    def line(args: Mapping[str, Any]) -> str:
        name = _cut(args.get("name"))
        return lang.say(key, name=name) if name else lang.say("step_other")
    return line


# Each tool's line, from its allowed fields only. `page_fill` names its site, never its values.
_LINES = {
    "web_search": _web_search, "page_read": _site_line("step_page_read"),
    "page_fill": _site_line("step_page_fill"), "page_browse": _site_line("step_page_browse"), "weather": _weather, "list_add": _list_add,
    "recall": _recall, "table_query": _table, "task_create": _task,
    "person_recall": _person("step_person_recall"), "person_note": _person("step_person_note"),
}
# Tools whose line takes none of their words.
_PLAIN = {"list_update": "step_list_update", "list_delete": "step_list_delete",
          "summarize": "step_summarize", "remember": "step_remember", "schedule": "step_schedule",
          "device_control": "step_device_control", "device_state": "step_device_state",
          "self_state": "step_self_state",
          "image": "step_image", "work_later": "step_work_later", "day_brief": "step_day_brief",
          "radio_play": "step_radio_play", THINK: "step_think",
          "photos_find": "step_photos_find", "photo_look": "step_photo_look",
          "receipt_save": "step_receipt_save", "photo_keep": "step_photo_keep", "photo_group_save": "step_photo_group_save",
          "photo_group_delete": "step_photo_group_delete",
          "services": "tool_said_services", "service_read": "step_service_read", "service_act": "step_service_act",
          # His tables, tasks and pages: each its own short line, never «عم اشتغل…».
          "table_create": "step_table_create",
          "table_list": "step_table_list",
          "table_change": "step_table_change",
          "table_rows_add": "step_table_rows_add",
          "table_rows_update": "step_table_rows_update",
          "table_rows_delete": "step_table_rows_delete",
          "table_export": "step_table_export", "pdf_make": "step_pdf_make",
          "table_restore": "step_table_restore",
          "task_create": "step_task_create",
          "task_list": "step_task_list",
          "task_update": "step_task_update",
          "task_cancel": "step_task_cancel",
          "board_create": "step_board_create",
          "board_list": "step_board_list",
          "board_change": "step_board_change",
          "board_delete": "step_board_delete",
          "board_restore": "step_board_restore"}


def line(name: str, args: Mapping[str, Any] = None) -> str:
    """What the tool ``name`` does now, in the turn's language."""
    args = args if isinstance(args, Mapping) else {}
    if name in _LINES:
        return _LINES[name](args)
    return lang.say(_PLAIN.get(name, "step_other"))


def joined(calls: Sequence[Tuple[str, Dict[str, Any]]]) -> str:
    """Tools called side by side, in one line («بدوّر على … وبشوف الطقس»)."""
    lines: List[str] = list(dict.fromkeys(line(n, a) for n, a in calls))
    if not lines:
        return lang.say("step_other")
    out = lines[0]
    for more in lines[1:]:
        out = lang.say("step_and", a=out, b=more)
    return out
