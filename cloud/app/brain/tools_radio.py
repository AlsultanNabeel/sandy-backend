"""The radio as two brain tools (phase six, `features/radio_store`): `radio_play` finds a station
and plays it on the phone or the robot, `radio_control` does the rest (stop, next, louder,
quieter, a volume, what plays, the sleep timer, his favourite). With the ``radio`` switch on, in
the chat and on the call (`tools._switched`); `prompt_rules.RADIO_RULE` says when.

No question first: nothing is paid, sent or deleted, and the reply says what plays. One station
per account: a new one replaces any other, phone or robot. A mood plays from the curated file
only; a name from its names and aliases first, then the directory; a country or a genre from the
directory, whose first three playable answers are tried at once (`_TRY_S` each) and the first
that answers plays. What the phone must do rides on the result as ``radio``
(`ctx.artifacts["radio"]`, the chat's `result["radio"]`, the call's `{"type": "radio"}` frame).
"""
from __future__ import annotations

import concurrent.futures as cf
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import radio_store as R
from app.features import robot_voice

logger = logging.getLogger(__name__)

_S = {"type": "string"}
_TRY = 3
_TRY_S = 3.0
_NAME_CHARS = 80
_pool = cf.ThreadPoolExecutor(max_workers=6, thread_name_prefix="radio_try")

ACTIONS = ("stop", "next", "louder", "quieter", "volume", "now", "sleep", "sleep_cancel",
           "favorite_save", "favorite_play")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "radio_play",
     "description": ("شغّلي راديو: محطة بالاسم («شغّلي مونت كارلو»)، أو بلد («راديو فلسطيني» country=PS)، أو "
                     "نوع («بدي جاز» genre=jazz)، أو مزاج («شي هادي عربي» mood=arabic_calm، «للتركيز» focus، "
                     "«أنام عليه» sleep، «قرآن» quran، «أخبار» news، «طرب» tarab، «عربي محفّز» arabic_upbeat). "
                     "Play a radio station. A question about stations («شو أحسن إذاعة؟») is not a request: no tool."),
     "parameters": {"type": "object", "properties": {
         "name": {**_S, "description": "اسم المحطة متل ما قاله"},
         "country": {**_S, "description": "رمز البلد بحرفين: فلسطيني PS، لبناني LB، مصري EG"},
         "genre": {**_S, "description": "النوع بالإنجليزي: jazz, rock, classical, pop"},
         "mood": {"type": "string", "enum": list(R.MOODS)},
         "where": {"type": "string", "enum": [R.PHONE, R.ROBOT],
                   "description": ("بس إذا قال وين («عالروبوت»، «عالجوال»)؛ بلاها: مكان المكالمة. لحالها بلا اسم: "
                                   "تنقل اللي شغّال هلّق («رجّعي الراديو عالجوال»)")}},
         "required": []}},
    {"name": "radio_control",
     "description": ("تحكّمي بالراديو الشغّال: stop «وقّفي الراديو»، next «غيّري»، louder «علّي»، quieter «وطّي»، "
                     "volume مع value، now «شو عم يشتغل؟»، sleep مع minutes «طفّيها بعد نص ساعة» (والراديو "
                     "شغّال، هاد مؤقّت الراديو مش تذكير ولا schedule)، sleep_cancel، favorite_save «احفظي هاي "
                     "مفضّلتي»، favorite_play «شغّلي المفضّلة»."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "value": {"type": "integer", "description": "مع volume: من 10 لـ 100"},
         "minutes": {"type": "integer", "description": "مع sleep: من 1 لـ 720"}},
         "required": ["action"]}},
]
NAMES = tuple(s["name"] for s in SCHEMAS)


def offered(user_id: str) -> bool:
    return R.offered(user_id)


def _source() -> str:
    from app.blocks import events
    return events.current_source()


def _off() -> Dict[str, Any]:
    return refused("the radio is not on for this account", reply=lang.say("radio_off"))


def _clean(text: Any) -> str:
    """A station's name from the directory, as data: one short line."""
    return re.sub(r"[\s«»]+", " ", str(text or "")).strip()[:_NAME_CHARS]


def _iso(value: Any) -> Optional[str]:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def payload(row: Dict[str, Any], action: str) -> Dict[str, Any]:
    """What the phone does: ``{action, where, rev, station, gain, stop_at}``."""
    now = row.get("now") or {}
    station = now.get("station") or {}
    return {"action": action, "where": now.get("where") or R.PHONE, "rev": int(row.get("rev") or 0),
            "station": {"uuid": station.get("uuid", ""), "name": station.get("name", ""),
                        "url": station.get("url", ""), "backups": list(station.get("backups") or [])},
            "gain": int(now.get("gain") or R.GAIN_DEFAULT), "stop_at": _iso(now.get("stop_at"))}


def _done(row: Dict[str, Any], action: str, reply: str, ctx: TurnCtx) -> Dict[str, Any]:
    radio = payload(row, action)
    ctx.artifacts["radio"] = radio
    return {"ok": True, "reply": reply, "radio": radio}


def _where(asked: Any) -> str:
    if asked in (R.PHONE, R.ROBOT):
        return str(asked)
    return R.ROBOT if _source() == "robot" else R.PHONE


def _robot() -> Tuple[Optional[Dict[str, Any]], str]:
    from app.features import node_store
    return R.robot_for(node_store.list_nodes())


def _tried(stations: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The first of up to `_TRY` directory stations that plays, tried side by side."""
    from app.features import radio_stream
    first = stations[:_TRY]
    futures = [_pool.submit(radio_stream.probe, s["url"], 0.2, _TRY_S) for s in first]
    cf.wait(futures, timeout=_TRY_S + 0.5)
    for station, future in zip(first, futures):
        if future.done() and not future.exception() and future.result().get("ok"):
            return station
    return None


def _candidates(args: Dict[str, Any], where: str) -> Tuple[List[Dict[str, Any]], bool]:
    """``(stations, from the directory)`` for what he asked. DirectoryDown passes through."""
    language = lang.current()
    mood = str(args.get("mood") or "")
    name = _clean(args.get("name"))
    if mood in R.MOODS and not name:
        return R.mood_stations(mood, language), False
    if name:
        station = R.find_name(name)
        if station:
            found = R.playable(station, R.health_rows([station["uuid"], station.get("backup_uuid", "")]), language)
            if found:
                return [{**found, "mood": R.mood_of(station["uuid"])}], False
    query = {"name": name, "country": str(args.get("country") or "")[:2].upper(),
             "genre": _clean(args.get("genre")).lower()[:40]}
    if not any(query.values()):
        return [], False
    stations = [{**s, "name": _clean(s["name"]), "backups": [], "query": query} for s in R.search(**query)]
    if where == R.ROBOT:
        stations = [s for s in stations if R.for_robot(s["url"])]
    return stations, True


def _asked(args: Dict[str, Any]) -> str:
    return _clean(args.get("name") or args.get("genre") or args.get("country") or "")


def _not_found(args: Dict[str, Any]) -> Dict[str, Any]:
    what = _asked(args)
    reply = lang.say("radio_none_found", what=what) if what else lang.say("radio_none_found_any")
    return refused("no station", reply=reply)


def _robot_refusal(why: str) -> Dict[str, Any]:
    return refused(f"robot {why}", reply=lang.say(f"radio_robot_{why}"))


def _play(station: Dict[str, Any], where: str, ctx: TurnCtx, *, node_id: str = "",
          tried: Optional[List[str]] = None, action: str = "play") -> Dict[str, Any]:
    """``station`` plays now: the row, the robot told when it is not this robot's own call."""
    from app.utils.thread_pool import submit_background
    if where == R.ROBOT:
        # The robot plays https only: a station with none (his favourite, a phone-only one) stays
        # on the phone, said so.
        links = [u for u in (station["url"], *station.get("backups", [])) if R.for_robot(u)]
        if not links:
            return refused("robot https only", reply=lang.say("radio_robot_phone_only", name=station["name"]))
        station = {**station, "url": links[0], "backups": links[1:]}
    row = R.start(station, where, node_id=node_id, tried=[*(tried or []), station["uuid"]])
    if not row:
        return refused("not kept", reply=lang.say("radio_busy"))
    if where == R.ROBOT and _source() != "robot" and not R.open_on_robot(node_id):
        R.stop()
        return _robot_refusal("unreached")
    submit_background(R.count_play, station.get("uuid", ""), _label="radio_click")
    key = "radio_playing_robot" if where == R.ROBOT else "radio_playing"
    return _done(row, action, lang.say(key, name=station["name"]), ctx)


def radio_play(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    R.note_talk()
    if R.names_nothing(args.get("name")):
        args = {**args, "name": ""}
    where = _where(args.get("where"))
    node_id = ""
    if where == R.ROBOT:
        node, why = _robot()
        if node is None:
            return _robot_refusal(why)
        node_id = str(node.get("node_id") or "")
    moved = args.get("where") in (R.PHONE, R.ROBOT) and not (_asked(args) or args.get("mood")) and R.playing()
    try:
        # «رجّعي الراديو عالجوال»: what plays goes there, the same station.
        stations, directory = ([moved["station"]], False) if moved and moved.get("station") else _candidates(args, where)
    except R.DirectoryDown:
        return refused("directory down", reply=lang.say("radio_directory_down"))
    if not stations:
        return refused("what", reply=lang.say("radio_what")) if not (_asked(args) or args.get("mood")) \
            else _not_found(args)
    current = R.playing()
    # On the robot only while its stream runs, or it was just asked to: one that dropped is
    # opened again.
    runs = (where != R.ROBOT or _source() == "robot" or robot_voice.attached_to(node_id)
            or R.just_started(current))
    if current and runs and current.get("where") == where and (current.get("station") or {}).get("uuid") == stations[0]["uuid"]:
        # The same ask twice: one stream, nothing reopened.
        return _done(R.row(), "play", lang.say("radio_already", name=stations[0]["name"]), ctx)
    station = _tried(stations) if directory else stations[0]
    if station is None:
        return _not_found(args)
    return _play(station, where, ctx, node_id=node_id)


def _next(current: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    station = current.get("station") or {}
    tried = list(current.get("tried") or [])
    seen = set(tried[-R.TRIED_KEPT:]) | {station.get("uuid")}
    try:
        if station.get("mood"):
            stations, directory = R.mood_stations(station["mood"], lang.current()), False
        elif station.get("query"):
            stations, directory = _candidates(station["query"], current.get("where") or R.PHONE)
        else:
            stations, directory = [], False
    except R.DirectoryDown:
        return refused("directory down", reply=lang.say("radio_directory_down"))
    fresh = [s for s in stations if s["uuid"] not in seen] or [s for s in stations if s["uuid"] != station.get("uuid")]
    pick = (_tried(fresh) if directory else (fresh[0] if fresh else None)) if fresh else None
    if pick is None:
        return refused("no other", reply=lang.say("radio_no_more"))
    return _play(pick, current.get("where") or R.PHONE, ctx, node_id=current.get("node_id") or "",
                 tried=tried, action="play")


def _gain(current: Dict[str, Any], action: str, value: Any) -> Optional[int]:
    gain = int(current.get("gain") or R.GAIN_DEFAULT)
    if action == "louder":
        gain += R.GAIN_STEP
    elif action == "quieter":
        gain -= R.GAIN_STEP
    else:
        try:
            gain = int(value)
        except (TypeError, ValueError):
            return None
    return max(R.GAIN_MIN, min(R.GAIN_MAX, gain))


def _favorite_play(ctx: TurnCtx) -> Dict[str, Any]:
    row = R.row()
    fav = row.get("favorite")
    if not fav or not fav.get("url"):
        return refused("no favourite", reply=lang.say("radio_no_favorite"))
    current = R.playing(row)
    where = (current or {}).get("where") or _where(None)
    node_id = ""
    if where == R.ROBOT:
        node, why = _robot()
        if node is None:
            return _robot_refusal(why)
        node_id = str(node.get("node_id") or "")
    station = {"uuid": fav.get("uuid", ""), "name": fav.get("name", ""), "url": fav["url"],
               "backups": list(fav.get("backups") or [])}
    return _play(station, where, ctx, node_id=node_id)


def _sleep(minutes: Any, ctx: TurnCtx) -> Dict[str, Any]:
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        minutes = 0
    if not R.SLEEP_MIN <= minutes <= R.SLEEP_MAX:
        return refused("bad minutes", reply=lang.say("radio_sleep_bad"))
    row = R.change(stop_at=datetime.now(timezone.utc) + timedelta(minutes=minutes))
    return _done(row, "sleep", lang.say("radio_sleep_set", minutes=lang.number(minutes)), ctx)


def radio_control(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    R.note_talk()
    action = str(args.get("action") or "")
    if action not in ACTIONS:
        return refused("unknown action", reply=lang.say("radio_bad_action"))
    if action == "favorite_play":
        return _favorite_play(ctx)
    current = R.playing()
    if current is None:
        return refused("nothing plays", reply=lang.say("radio_nothing"))
    name = (current.get("station") or {}).get("name", "")
    if action == "stop":
        return _done(R.stop(), "stop", lang.say("radio_stopped"), ctx)
    if action == "next":
        return _next(current, ctx)
    if action in ("louder", "quieter", "volume"):
        gain = _gain(current, action, args.get("value"))
        if gain is None:
            return refused("bad volume", reply=lang.say("radio_volume_bad"))
        return _done(R.change(gain=gain), "gain", lang.say("radio_volume", n=lang.number(gain)), ctx)
    if action == "now":
        key = "radio_now_robot" if current.get("where") == R.ROBOT else "radio_now_phone"
        return {"ok": True, "reply": lang.say(key, name=name)}
    if action == "sleep":
        return _sleep(args.get("minutes"), ctx)
    if action == "sleep_cancel":
        return _done(R.change(stop_at=None), "sleep", lang.say("radio_sleep_cancelled"), ctx)
    return {"ok": True, "reply": lang.say("radio_favorite_saved", name=name),
            "saved": bool(R.save_favorite(current.get("station") or {}))}


HANDLERS = {"radio_play": radio_play, "radio_control": radio_control}
