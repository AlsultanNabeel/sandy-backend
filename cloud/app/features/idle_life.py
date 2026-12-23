"""Her face between tasks: small moves and glances the server picks, so she never looks like a
loop (16 Dec 2026).

With nothing running her face only blinked, looked around and dozed off, the same few seconds
over and over. Now every few minutes (`GAP_MIN_S` to `GAP_MAX_S`, at random) the minute runner
(`services/schedule_runner.run_all_due` → `tick`) picks one beat for each of his online robots
that draw it (`CAPABILITY`, firmware 0.13.15; the long radio hum and `still` from 0.13.16) and sends it on their `idle` service channel:
``{"move": "sneeze", "line": "", "ms": 8000}``. About one beat in three is a glance
(`GLANCES`): she peeks up and her pill says the time, the next reminder, the weather or the
date. When he tells her in the chat he is on his way home (`brain/tools_idle.coming_home`) she
looks at the door every few minutes, the chat's state block says so, and a call on the robot (or
his «I'm home») gets a welcome; after hours without a word from him (`BORED_AFTER`) she bounces
and asks a small question. On his birthday (`brain/tools_idle.birthday_set`), in Ramadan, on the
two Eids and on New Year's Day about half her beats are the occasion's look. The board plays the move by itself and shows
the line, if any, in the pill above her brows for ``ms`` (`sandy_face.c::face_idle_beat`).

Why the server picks and not the board: the board would repeat its own short list forever. The
server knows the time of day (`QUIRKS` weights a move by morning, afternoon and evening), what
she did last (`RECENT_KEEP` beats are never picked again soon), how long he has had her (a move
unlocks on its day, `QUIRKS`, and its first showing says she learned it) and what is going on in
his day.

Never a beat in his quiet hours, in Focus, on a call, or while her busy pill shows something
(the radio alone is the exception: she hums along, with no line). Behind the ``idle_life`` switch.
"""

from __future__ import annotations

import json
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.db import get_db
from app.utils import flags
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

SWITCH = "idle_life"
CAPABILITY = "idle_life"
# A board that plays scenes, moves joined with "+", and her answer's moves over a call
# (firmware 0.13.18); an older one gets the scene's own move alone.
SCENE_CAPABILITY = "idle_scenes"
# A board that plays a beat's `fill` by itself between beats (firmware 0.13.19).
FILL_CAPABILITY = "idle_fill"
CHANNEL = "idle"
_COLL = "sandy_idle_life"

# She should always look alive (his words, 16 Dec 2026): a scene of ten to twenty seconds every
# minute or three. The minute runner ticks once a minute, so a minute is the shortest gap.
GAP_MIN_S, GAP_MAX_S = 90, 3 * 60
# How often he wants her moves (`configure`, from the app, the chat or the call): the gap between
# two of them, at random within the range.
# `always` (his words, 20 Dec 2026: «بدي معظم الوقت ٩٥ فالمية واكتر بتتفاعل»): a beat every minute,
# and a board that plays fills keeps moving between them (`FILL_GAP_MS`).
PACES: Dict[str, tuple] = {"calm": (4 * 60, 8 * 60), "normal": (GAP_MIN_S, GAP_MAX_S),
                           "lively": (60, 90), "always": (50, 60)}
DEFAULT_PACE = "always"
# Between two beats a fill board plays the beat's `fill` by itself: a move of about six seconds,
# a rest of about `FILL_GAP_MS` (half to one and a half of it), for `FILL_FOR_MS` from the beat, so
# a missed minute still leaves her moving and a server gone quiet stops her soon. At most
# `FILL_MAX` names, half of them her bored moves (`BORED_SCENES`), the rest her moves of the hour.
FILL_GAP_MS: Dict[str, int] = {"lively": 10000, "always": 2500}
FILL_FOR_MS = 90 * 1000
FILL_MAX = 16
FILL_NEVER = ("sleep", "hum")
MUTE_MAX_MIN = 24 * 60
# Looked at again this soon when a beat could not go (quiet, busy, Focus): no beat is owed.
RETRY_S = 5 * 60
RECENT_KEEP = 8
SHOW_MS = 8000

# Her small moves: the day (since his first robot was paired) each unlocks, and how likely it is
# in the morning (5 to 12), the afternoon (12 to 18) and the evening.
QUIRKS: Dict[str, tuple] = {
    "look_around": (0, (3, 3, 3)),
    "wink": (0, (2, 2, 2)),
    "yawn": (0, (3, 1, 3)),
    "stretch": (0, (3, 1, 1)),
    "think": (0, (2, 2, 2)),
    "startle": (0, (1, 2, 1)),
    "shy": (0, (1, 1, 2)),
    "side_eye": (0, (1, 2, 2)),
    "hum": (1, (1, 2, 2)),
    "sigh": (1, (1, 2, 2)),
    "peekaboo": (1, (1, 2, 2)),
    "sneeze": (2, (1, 2, 1)),
    "shiver": (2, (2, 1, 2)),
    "hiccup": (3, (1, 2, 1)),
    "nod_off": (3, (1, 2, 3)),
    "cross_eyed": (4, (1, 2, 2)),
    "fly": (5, (1, 3, 2)),
    "bubble": (6, (1, 2, 2)),
    "giggle": (7, (1, 2, 2)),
    "dance": (7, (1, 2, 3)),
    "stare": (9, (1, 2, 1)),
    "dizzy": (10, (1, 1, 2)),
    "wonder": (12, (2, 1, 2)),
    "nod": (14, (2, 2, 1)),
    "blanket": (0, (1, 1, 2)),
    # Only when he says good night (`react`) or asks for it: never on her own by day.
    "sleep": (0, (0, 0, 0)),
}
# Each move as a short scene with the moves around it (`_scene`; a step's ":ms" is how long it
# plays), so a beat lasts ten to twenty seconds and not two. Steps she has not learned yet drop.
SCENES: Dict[str, str] = {
    "look_around": "look_around:8000+think",
    "wink": "side_eye+wink+giggle:3000",
    "yawn": "stretch+yawn+sigh",
    "stretch": "stretch+yawn+look_around:5600",
    "think": "think+wonder:5000+nod",
    "startle": "startle+look_around:5600+sigh",
    "shy": "wink+shy+giggle:3000",
    "side_eye": "side_eye:5200+stare+giggle:3000",
    "hum": "hum:15000+dance:6000",
    "sigh": "sigh+look_around:5600+side_eye",
    "peekaboo": "peekaboo:6600+giggle:4000",
    "sneeze": "sneeze:4400+shiver:3000+sigh",
    "shiver": "shiver:5000+blanket:12000",
    "hiccup": "hiccup:8100+startle+giggle:3000",
    "nod_off": "yawn+nod_off+stretch",
    "cross_eyed": "cross_eyed:5200+dizzy+giggle:3000",
    "fly": "look_around+fly:16000+giggle:3000",
    "bubble": "bubble:10800+giggle:3000",
    "giggle": "giggle:6000+shy",
    "dance": "hum:6000+dance:12000",
    "stare": "stare+giggle:3000+wink",
    "dizzy": "dizzy:6000+cross_eyed",
    "wonder": "wonder:6000+think+nod",
    "nod": "nod:4400+hum:6000",
    "blanket": "shiver:3000+blanket:16000",
}
# At night (`NIGHT_FROM` to `NIGHT_TO` on his clock) her sleepy moves come far more often, and on
# a cold day (the weather she already fetched, under `COLD_C`) her cold ones, the blanket most at
# night. Her quiet hours still hold every move.
NIGHT_FROM, NIGHT_TO = 21, 5
SLEEPY_MOVES = ("yawn", "stretch", "nod_off", "sigh", "blanket")
COLD_C = 12
COLD_MOVES = ("shiver", "blanket")
MOOD_WEIGHT = 4
# What she does to music playing on her: she hums from the moment a station starts on her
# (`radio_changed`) and on through it, a hum each minute that outlasts the next (`RADIO_HUM_MS`
# against `RADIO_HUM_GAP_S`), and is still (`STILL_MOVE`) when it stops.
RADIO_MOVE = "hum"
RADIO_HUM_MS = 75 * 1000
RADIO_HUM_GAP_S = 60
STILL_MOVE = "still"

# About one beat in three is a glance: she peeks up at her pill and it says something useful the
# server knows (`GLANCES`), never the same kind twice in a row.
GLANCE_SHARE = 0.35
GLANCE_MOVE = "peek"
GLANCES = ("clock", "next", "weather", "date", "birthday")
# How far ahead «what is next» looks.
NEXT_WITHIN_H = 12

# He told her in the chat he is on his way home (`brain/tools_idle.coming_home`): she looks at the
# door every `WAIT_GAP_S`, and greets him when he is back (a call on the robot, or he says he is).
# She stops waiting `COMING_LATE` after the time he gave, or `COMING_MAX` after he said it.
WAIT_MOVE, WELCOME_MOVE, BORED_MOVE = "look_door", "welcome", "bounce"
# Not a word from him for `BORED_SCENE_AFTER`: she is bored, and most of her beats
# (`BORED_SHARE`, every `BORED_GAP_S`) are a long scene of her own, chasing a fly, blowing bubbles,
# dancing alone, over her calm or sleepy face. Each scene by the move at its heart, which counts
# as her move (never the same one close together).
BORED_SCENE_AFTER = timedelta(minutes=20)
BORED_SHARE = 0.75
BORED_SHARE_ALWAYS = 0.5
BORED_GAP_S = (60, 2 * 60)
BORED_SCENES: Dict[str, str] = {
    "fly": "sigh+look_around:5600+fly:18000+giggle:4000",
    "bubble": "sigh+bubble:10800+giggle:4000",
    "peekaboo": "stare+side_eye:5200+peekaboo:6600+giggle:4000",
    "dance": "look_around:5600+hum:10000+dance:12000",
    "dizzy": "sigh+dizzy:6000+cross_eyed:5200+giggle:4000",
    "hiccup": "yawn+hiccup:8100+startle+giggle:3000",
    "cross_eyed": "side_eye+cross_eyed:5200+stare+giggle:3000",
}
WAIT_GAP_S = (2 * 60, 4 * 60)
WAIT_LINES = ("idle_waiting_1", "idle_waiting_2", "idle_waiting_3")
COMING_LATE = timedelta(minutes=90)
COMING_MAX = timedelta(hours=4)
WELCOME_MS = 6000
# Not a word from him for `BORED_AFTER` (chat or call): she bounces and asks a small question,
# then plays on, at most once every `BORED_EVERY`.
BORED_AFTER = timedelta(hours=1)
BORED_EVERY = timedelta(hours=2)
BORED_LINES = ("idle_bored_1", "idle_bored_2", "idle_bored_3", "idle_bored_4")

# Occasions: on his birthday, in Ramadan, on the two Eids and on New Year's Day about half her
# beats (`OCCASION_SHARE`) are the occasion's look; in the week before his birthday a glance
# counts down to it. The Islamic dates are the tabular calendar's (`hijri`), which can be a day
# off the sighting where he lives.
PARTY_MOVE, CRESCENT_MOVE = "party", "crescent"
OCCASION_SHARE = 0.5
BIRTHDAY_SOON_DAYS = 7


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def _coll():
    return scoped(get_db(), _COLL, bump=False)


def init_idle_life(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[_COLL].create_index("user_id", unique=True, background=True)
    except PyMongoError as exc:
        logger.warning("[idle] index skipped: %s", exc)


def _state() -> Dict[str, Any]:
    coll = _coll()
    return (coll.find_one({}) if coll is not None else None) or {}


def _save(**fields: Any) -> None:
    coll = _coll()
    if coll is None:
        return
    try:
        coll.update_one({}, {"$set": fields}, upsert=True)
    except DuplicateKeyError:       # his row's first write, made by the other thread
        coll.update_one({}, {"$set": fields})


def _aware(dt: Any) -> Optional[datetime]:
    # Mongo hands datetimes back naive (UTC).
    if not isinstance(dt, datetime):
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def part_of_day(local: datetime) -> int:
    """0 morning, 1 afternoon, 2 evening (and night), on his clock."""
    return 0 if 5 <= local.hour < 12 else 1 if local.hour < 18 else 2


def unlocked(days: int) -> List[str]:
    return [m for m, (day, _) in QUIRKS.items() if day <= days]


def _pick(rng: random.Random, weighted: Dict[str, float]) -> str:
    names = [n for n, w in weighted.items() if w > 0]
    if not names:
        return ""
    return rng.choices(names, weights=[weighted[n] for n in names])[0]


def night(local: datetime) -> bool:
    return local.hour >= NIGHT_FROM or local.hour < NIGHT_TO


def _cold(user_id: str) -> bool:
    """The weather she already has for his city is cold (never fetched here: the minute runner
    must not wait on the net; a glance fetches it)."""
    from app.features import weather
    city = weather.home_city(user_id) if user_id else ""
    now = weather.cached(city) if city else None
    try:
        return now is not None and float(now.get("temp_c")) < COLD_C
    except (TypeError, ValueError):
        return False


def _scene(steps: str, days: int) -> str:
    """A scene's steps she has learned by now, joined with "+" as the board reads it."""
    mine = set(unlocked(days))
    return "+".join(step for step in steps.split("+") if step.split(":")[0] in mine)


def _quirk(state: Dict[str, Any], local: datetime, days: int,
           rng: random.Random, cold: bool = False) -> Dict[str, Any]:
    """A move he has not seen just now; the first showing of a newly unlocked one says so."""
    from app.brain import lang
    learned = set(state.get("learned") or [])
    new = [m for m in unlocked(days) if m not in learned and any(QUIRKS[m][1])]
    if new:
        move = new[0]
        return {"key": move, "move": move, "line": lang.say("idle_learned"), "learned": move,
                "scene": _scene(SCENES.get(move, move), days)}
    # Never the last few, but always a few left to pick from while she knows few moves.
    mine = unlocked(days)
    keep = min(RECENT_KEEP, max(len(mine) - 3, 0))
    recent = set((state.get("recent") or [])[-keep:]) if keep else set()
    part = part_of_day(local)
    dark = night(local)

    def weight(m: str) -> float:
        w = QUIRKS[m][1][part]
        if w and dark and m in SLEEPY_MOVES:
            w *= MOOD_WEIGHT
        if w and cold and m in COLD_MOVES:
            w *= MOOD_WEIGHT * (2 if dark else 1)
        return w

    move = _pick(rng, {m: weight(m) for m in mine if m not in recent})
    return {"key": move, "move": move, "line": "",
            "scene": _scene(SCENES.get(move, move), days) if move else ""}


def _glance_line(kind: str, user_id: str, local: datetime, state: Optional[Dict[str, Any]] = None) -> str:
    """The line for a glance of ``kind`` in the turn's language, or "" when there is nothing to
    say (no reminder ahead, no weather fetched yet, no birthday this week)."""
    from app.brain import lang
    if kind == "birthday":
        days = _birthday_in(state or {}, local.date())
        if days == 1:
            return lang.say("idle_birthday_tomorrow")
        if days and days <= BIRTHDAY_SOON_DAYS:
            return lang.say("idle_birthday_soon", n=lang.number(days))
        return ""
    if kind == "clock":
        return lang.say("idle_clock", time=lang.clock(local.hour, local.minute))
    if kind == "date":
        if lang.current() == lang.AR:
            from app.utils.arabic_days import WEEKDAY_TO_AR_NAME
            weekday, month = WEEKDAY_TO_AR_NAME[local.weekday()], lang.MONTHS[lang.AR][local.month - 1]
        else:
            import calendar
            weekday, month = calendar.day_name[local.weekday()], lang.MONTHS[lang.EN][local.month - 1]
        return lang.say("idle_date", weekday=weekday, day=lang.number(local.day), month=month)
    if kind == "next":
        from app.blocks import schedules
        now = local.astimezone(timezone.utc)
        rows = schedules.list_schedules("reminder", status="pending", since=now,
                                        until=now + timedelta(hours=NEXT_WITHIN_H), limit=1)
        at = _aware(rows[0].get("fire_at")) if rows else None
        if not at or not str(rows[0].get("text") or "").strip():
            return ""
        at = at.astimezone(local.tzinfo)
        return lang.say("idle_next", time=lang.clock(at.hour, at.minute), text=rows[0]["text"].strip())
    if kind == "weather":
        from app.features import weather
        from app.utils.thread_pool import submit_background
        city = weather.home_city(user_id)
        if not city:
            return ""
        now = weather.cached(city)
        if not now or str(now.get("temp_c", "")).strip() == "":
            # Fetched off the minute runner; a later glance shows it.
            submit_background(weather.get_weather, city, _label="idle_weather")
            return ""
        return lang.say("idle_weather", temp=lang.number(now["temp_c"]))
    return ""


def _glance(state: Dict[str, Any], user_id: str, local: datetime,
            rng: random.Random) -> Optional[Dict[str, Any]]:
    kinds = [k for k in GLANCES if k != state.get("glance")]
    rng.shuffle(kinds)
    for kind in kinds:
        line = _glance_line(kind, user_id, local, state)
        if line:
            return {"key": GLANCE_MOVE, "move": GLANCE_MOVE, "line": line, "glance": kind}
    return None


def _fill(state: Dict[str, Any], local: datetime, days: int, rng: random.Random,
          cold: bool = False) -> List[str]:
    """What a fill board plays by itself until the next beat: `FILL_MAX` names, a repeat
    weighing more, half her bored moves and half her moves of the hour (sleepier at night,
    colder on a cold day)."""
    mine = [m for m in unlocked(days) if m not in FILL_NEVER]
    bored = [m for m in BORED_SCENES if m in mine]
    part, dark = part_of_day(local), night(local)

    def weight(m: str) -> float:
        w = QUIRKS[m][1][part]
        if w and dark and m in SLEEPY_MOVES:
            w *= MOOD_WEIGHT
        if w and cold and m in COLD_MOVES:
            w *= MOOD_WEIGHT * (2 if dark else 1)
        return w

    others = {m: weight(m) for m in mine if m not in bored}
    half = FILL_MAX // 2 if bored and any(others.values()) else FILL_MAX
    out = [rng.choice(bored) for _ in range(half)] if bored else []
    while len(out) < FILL_MAX and any(others.values()):
        out.append(_pick(rng, others))
    while len(out) < FILL_MAX and bored:
        out.append(rng.choice(bored))
    rng.shuffle(out)
    return out


def choose(state: Dict[str, Any], local: datetime, days: int, rng: random.Random,
           user_id: str = "") -> Optional[Dict[str, Any]]:
    """The next beat for the current tenant: ``{key, move, line}``, or None for nothing. A move
    just unlocked comes first; otherwise now and then a glance, else a move."""
    learned = set(state.get("learned") or [])
    # Never two glances in a row: her pill is not a clock.
    # A move she never picks on her own (`sleep`) is never shown as new, so it cannot hold back
    # her glances.
    if (user_id and not state.get("glanced")
            and all(m in learned for m in unlocked(days) if any(QUIRKS[m][1]))
            and rng.random() < GLANCE_SHARE):
        beat = _glance(state, user_id, local, rng)
        if beat:
            return beat
    beat = _quirk(state, local, days, rng, _cold(user_id) if user_id else False)
    return beat if beat.get("move") or beat.get("line") else None


def payload(beat: Dict[str, Any], scenes: bool = False, fill: bool = False) -> str:
    """The beat as the board reads it: its scene for a board that plays scenes, else its move;
    `talk` when her answer sent it; its `fill`, `gap` and `for` for a board that plays fills."""
    from app.features import robot_busy
    line = robot_busy._short(beat.get("line") or "") if beat.get("line") else ""
    move = (beat.get("scene") if scenes and beat.get("scene") else beat.get("move")) or ""
    out: Dict[str, Any] = {"move": move, "line": line, "ms": int(beat.get("ms") or SHOW_MS)}
    if beat.get("talk") and scenes:
        out["talk"] = True
    if fill and beat.get("fill"):
        out.update({"fill": beat["fill"], "gap": int(beat["gap"]), "for": FILL_FOR_MS})
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def _send(node_ids: Iterable[str], beat: Dict[str, Any], only: str = "") -> int:
    """To each of these boards the current tenant owns that draws it (and says `only`, when
    given); how many took it."""
    from app.features import node_store
    from app.integrations import robot_link
    client = robot_link.get_robot_link()
    sent = 0
    for nid in node_ids:
        node = node_store.get_node(nid)   # scoped: only his own board
        caps = (node or {}).get("capabilities") or []
        if node is None or not node.get("online") or CAPABILITY not in caps or (only and only not in caps):
            continue
        sent += bool(client.send_service(f"{nid}/{CHANNEL}",
                                            payload(beat, SCENE_CAPABILITY in caps, FILL_CAPABILITY in caps)))
    return sent


def _quiet(user_id: str, now: datetime) -> bool:
    """Not now: his quiet hours, a Focus session or a call open."""
    from app.api.voice_ws import calls
    from app.features import focus_store, notify_prefs
    if notify_prefs.quiet(notify_prefs.get(user_id), now):
        return True
    return bool(focus_store.active_focus()) or calls.live(user_id)


def _days_with_her(nodes: List[Dict[str, Any]], now: datetime) -> int:
    paired = [p for p in (_aware(n.get("paired_at")) for n in nodes) if p]
    return max(0, (now - min(paired)).days) if paired else 0


def _remember(state: Dict[str, Any], beat: Dict[str, Any], now: datetime,
              rng: random.Random) -> None:
    recent = list(state.get("recent") or [])
    if not beat.get("glance") and not beat.get("special"):
        # A glance, a wait or a question is not one of her moves: it pushes none out of `recent`.
        recent = [k for k in recent if k != beat["key"]] + [beat["key"]]
    pace = state.get("pace") or DEFAULT_PACE
    # Bored, she plays on sooner, unless he asked for calm.
    own = PACES.get(pace, PACES[DEFAULT_PACE])
    bored = (beat.get("bored_scene") or beat.get("bored")) and pace != "calm" and own[1] > BORED_GAP_S[1]
    gap = WAIT_GAP_S if beat.get("key") == WAIT_MOVE else BORED_GAP_S if bored else own
    fields: Dict[str, Any] = {"recent": recent[-RECENT_KEEP:], "last_beat": now,
                              "next_at": now + timedelta(seconds=rng.randint(*gap)),
                              "glanced": bool(beat.get("glance"))}
    if beat.get("said"):
        fields["said"] = beat["said"]
    if beat.get("bored"):
        fields["last_bored"] = now
    if beat.get("learned"):
        fields["learned"] = sorted(set(state.get("learned") or []) | {beat["learned"]})
    if beat.get("glance"):
        fields["glance"] = beat["glance"]
    _save(**fields)


def hijri(day) -> tuple:
    """(year, month, day) on the tabular Islamic calendar for a Gregorian ``date``."""
    jd = day.toordinal() + 1721425
    rest = jd - 1948440 + 10632
    cycle = (rest - 1) // 10631
    rest = rest - 10631 * cycle + 354
    j = ((10985 - rest) // 5316) * ((50 * rest) // 17719) + (rest // 5670) * ((43 * rest) // 15238)
    rest = rest - ((30 - j) // 15) * ((17719 * j) // 50) - (j // 16) * ((15238 * j) // 43) + 29
    month = (24 * rest) // 709
    return 30 * cycle + j - 30, month, rest - (709 * month) // 24


def _birthday_in(state: Dict[str, Any], today) -> Optional[int]:
    """Days from ``today`` to his next birthday (0 on the day), or None when unknown."""
    row = state.get("birthday") or {}
    try:
        month, day = int(row["month"]), int(row["day"])
    except (KeyError, TypeError, ValueError):
        return None
    for year in (today.year, today.year + 1):
        # A 29 February birthday is kept on 28 February in a year without one.
        try:
            date = today.replace(year=year, month=month, day=day)
        except ValueError:
            date = today.replace(year=year, month=month, day=day - 1)
        if date >= today:
            return (date - today).days
    return None


def occasion(state: Dict[str, Any], local: datetime) -> Optional[Dict[str, Any]]:
    """Today's occasion on his clock, as a beat, or None."""
    from app.brain import lang
    today = local.date()
    if _birthday_in(state, today) == 0:
        return {"key": "birthday", "move": PARTY_MOVE, "line": lang.say("idle_birthday")}
    _, month, day = hijri(today)
    if month == 10 and day <= 3 or month == 12 and 10 <= day <= 13:
        return {"key": "eid", "move": CRESCENT_MOVE, "line": lang.say("idle_eid")}
    if month == 9:
        return {"key": "ramadan", "move": CRESCENT_MOVE, "line": lang.say("idle_ramadan")}
    if today.month == 1 and today.day == 1:
        return {"key": "new_year", "move": PARTY_MOVE, "line": lang.say("idle_new_year")}
    return None


def _moving(state: Dict[str, Any], now: datetime) -> bool:
    """Her own moves may play: he has not turned them off, nor asked for quiet till later."""
    muted = _aware(state.get("muted_until"))
    return not state.get("off") and not (muted and now < muted)


def configure(on: Optional[bool] = None, pace: Optional[str] = None,
              mute_minutes: Optional[int] = None, unmute: bool = False,
              now: Optional[datetime] = None, talk: Optional[bool] = None) -> None:
    """His settings for her moves (in his scope), the same from the app, the chat and the call.
    Raises ValueError on a pace or a quiet time out of range."""
    now = now or datetime.now(timezone.utc)
    fields: Dict[str, Any] = {}
    if pace is not None:
        if pace not in PACES:
            raise ValueError("bad_pace")
        fields["pace"] = pace
        fields["next_at"] = None   # the new pace from her next beat
    if mute_minutes is not None:
        minutes = int(mute_minutes)
        if not 1 <= minutes <= MUTE_MAX_MIN:
            raise ValueError("bad_minutes")
        fields["muted_until"] = now + timedelta(minutes=minutes)
    if unmute:
        fields["muted_until"] = None
        fields["next_at"] = None
    if on is not None:
        fields["off"] = not on
        if on:
            fields["next_at"] = None
    if talk is not None:
        fields["talk_off"] = not talk
    if fields:
        _save(**fields)
    if on is False or mute_minutes is not None or (pace is not None and pace not in FILL_GAP_MS):
        # A robot playing a fill would go on by itself for a while: it stops now.
        _send([str(n.get("node_id") or "") for n in _robots()], _still(), only=FILL_CAPABILITY)


def _boards() -> List[Dict[str, Any]]:
    """His boards (in his scope), with `paired_at` as a time again (`list_nodes` gives text)."""
    from app.features import node_store
    out = []
    for n in node_store.list_nodes() or []:
        paired = n.get("paired_at")
        try:
            paired = datetime.fromisoformat(paired) if isinstance(paired, str) and paired else paired
        except ValueError:
            paired = None
        out.append({**n, "paired_at": paired})
    return out


def _robots() -> List[Dict[str, Any]]:
    return [n for n in _boards() if n.get("online") and CAPABILITY in (n.get("capabilities") or [])]


def settings(user_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Where her moves stand for him (in his scope): what the app shows and the chat tells."""
    now = now or datetime.now(timezone.utc)
    state = _state()
    days = _days_with_her(_boards(), now)
    muted = _aware(state.get("muted_until"))
    coming = _coming(state, now)
    birthday = state.get("birthday") or {}
    return {
        "on": not state.get("off"),
        "talk": not state.get("talk_off"),
        "pace": state.get("pace") or DEFAULT_PACE,
        "paces": list(PACES),
        "muted_until": muted if muted and now < muted else None,
        "birthday": {"month": int(birthday["month"]), "day": int(birthday["day"])}
        if birthday.get("month") else None,
        "coming": {"at": _aware(coming.get("at")), "eta": _aware(coming.get("eta"))} if coming else None,
        "days": days,
        "moves": [{"name": m, "day": day, "unlocked": day <= days} for m, (day, _) in QUIRKS.items()],
        "moments": list(MOMENTS),
        "robot": bool(_robots()),
    }


def play(user_id: str, move: Optional[str] = None, now: Optional[datetime] = None,
         rng: Optional[random.Random] = None) -> tuple:
    """A move now, because he asked (in his scope): one he names or any she knows. Plays even with
    her own moves off. ("ok", move), or ("unknown" | "locked" | "no_robot", move)."""
    now = now or datetime.now(timezone.utc)
    move = (move or "").strip()
    if move and move not in QUIRKS:
        return "unknown", move
    days = _days_with_her(_boards(), now)
    mine = unlocked(days)
    if move and move not in mine:
        return "locked", move
    robots = [str(n.get("node_id") or "") for n in _robots()]
    if not robots:
        return "no_robot", move
    move = move or (rng or random.Random()).choice(mine)
    if not _send(robots, {"key": move, "move": move, "line": ""}):
        return "no_robot", move
    return "ok", move


# Her moves as part of her answer (`react`, the `face_move` tool in the chat and on the call): she
# yawns when he says good night, giggles at a joke, sleeps when he says sleep well. Any of her
# moves, learned or not yet, and a few of her moments' own. They play over a call (firmware
# 0.13.18) and even with her own moves off or quiet; he turns them off on their own (`talk`).
TALK_MOVES = tuple(QUIRKS) + (BORED_MOVE, PARTY_MOVE, WELCOME_MOVE)
TALK_MS = 8000


def react(user_id: str, move: str) -> tuple:
    """A move of hers with what she says (in his scope): ("ok", move), or ("unknown" | "off" |
    "no_robot", move)."""
    move = (move or "").strip()
    if move not in TALK_MOVES:
        return "unknown", move
    if _state().get("talk_off"):
        return "off", move
    robots = [str(n.get("node_id") or "") for n in _robots()]
    beat = {"key": move, "move": move, "line": "", "ms": TALK_MS, "talk": True}
    if not robots or not _send(robots, beat):
        return "no_robot", move
    logger.info("[idle] user=%s talk=%s", user_id, move)
    return "ok", move


# Her moments, to try one now from the app, the chat or the call (`try_moment`), so he need not
# wait hours for one: what he sees then is what she would show on her own.
MOMENTS = ("bored", "welcome", "waiting", "clock", "next", "weather", "date",
           "birthday", "ramadan", "eid", "new_year", "learned")


def _moment(name: str, user_id: str, now: datetime, rng: random.Random) -> Optional[Dict[str, Any]]:
    from app.brain import lang
    from app.utils.time import zone_for
    local = now.astimezone(zone_for(user_id))
    if name == "bored":
        key = rng.choice(BORED_LINES)
        days = _days_with_her(_boards(), now)
        return {"key": BORED_MOVE, "move": BORED_MOVE, "line": lang.say(key),
                "scene": f"{BORED_MOVE}+" + _bored_steps(_state(), days, rng)[1]}
    if name == "welcome":
        return {"key": WELCOME_MOVE, "move": WELCOME_MOVE, "ms": WELCOME_MS,
                "line": lang.say(f"idle_welcome_{part_of_day(local)}")}
    if name == "waiting":
        return {"key": WAIT_MOVE, "move": WAIT_MOVE, "line": lang.say(rng.choice(WAIT_LINES))}
    if name in ("clock", "next", "weather", "date"):
        line = _glance_line(name, user_id, local, _state())
        return {"key": GLANCE_MOVE, "move": GLANCE_MOVE, "line": line} if line else None
    if name in ("birthday", "new_year"):
        return {"key": name, "move": PARTY_MOVE, "line": lang.say(f"idle_{name}")}
    if name in ("ramadan", "eid"):
        return {"key": name, "move": CRESCENT_MOVE, "line": lang.say(f"idle_{name}")}
    if name == "learned":
        move = rng.choice(unlocked(_days_with_her(_boards(), now)) or list(QUIRKS)[:1])
        return {"key": move, "move": move, "line": lang.say("idle_learned")}
    return None


def try_moment(user_id: str, name: str, now: Optional[datetime] = None,
               rng: Optional[random.Random] = None) -> tuple:
    """One of her moments now, because he asked to see it (in his scope): it changes nothing of
    his (no wait starts or ends, nothing is counted). ("ok", name), or ("unknown" | "empty" |
    "no_robot", name); "empty" when the moment has nothing to say now (no reminder ahead, no
    weather yet)."""
    now = now or datetime.now(timezone.utc)
    if name not in MOMENTS:
        return "unknown", name
    beat = _moment(name, user_id, now, rng or random.Random())
    if beat is None:
        return "empty", name
    robots = [str(n.get("node_id") or "") for n in _robots()]
    if not robots or not _send(robots, beat):
        return "no_robot", name
    return "ok", name


def set_birthday(month: int, day: int) -> None:
    _save(birthday={"month": int(month), "day": int(day)})


def forget_birthday() -> None:
    _save(birthday={})


def _coming(state: Dict[str, Any], now: datetime) -> Optional[Dict[str, Any]]:
    """His «on my way home», while it still stands."""
    row = state.get("coming") or {}
    at, eta = _aware(row.get("at")), _aware(row.get("eta"))
    if not at:
        return None
    ends = min(at + COMING_MAX, eta + COMING_LATE) if eta else at + COMING_MAX
    return {"at": at, "eta": eta} if now < ends else None


def coming(minutes: Optional[int], now: Optional[datetime] = None) -> None:
    """He is on his way home, in about ``minutes`` (None: he did not say)."""
    now = now or datetime.now(timezone.utc)
    eta = now + timedelta(minutes=int(minutes)) if minutes else None
    # She looks at the door from the next minute on.
    _save(coming={"at": now, "eta": eta}, next_at=now)


def not_coming() -> None:
    _save(coming={})


def coming_line(now: Optional[datetime] = None) -> str:
    """The state block's line while he is on his way home (`brain/context.state_block`), or ""."""
    from app.brain import lang
    from app.utils.time import zone_for
    from app.utils.user_profiles import current_user_id
    now = now or datetime.now(timezone.utc)
    row = _coming(_state(), now)
    if not row:
        return ""
    if not row["eta"]:
        return "جاي عالبيت هلأ (قال إنه بالطريق)."
    eta = row["eta"].astimezone(zone_for(current_user_id() or ""))
    with lang.using(lang.AR):
        return f"جاي عالبيت هلأ، قال بيوصل حوالي {lang.clock(eta.hour, eta.minute)}."


def heard(user_id: str, now: Optional[datetime] = None) -> None:
    """He said something to her (chat or call): her boredom counts from here."""
    if not offered(user_id):
        return
    try:
        _save(last_talk=now or datetime.now(timezone.utc))
    except PyMongoError as exc:   # never worth a failed turn
        logger.warning("[idle] last talk not kept: %s", exc)


def welcome(user_id: str, now: Optional[datetime] = None) -> int:
    """He is home: a welcome on his robots if she was waiting for him, and the wait ends. In the
    current tenant; how many boards took it."""
    from app.brain import lang
    from app.features import node_store
    from app.utils.time import zone_for
    now = now or datetime.now(timezone.utc)
    if not offered(user_id) or not _coming(_state(), now):
        return 0
    not_coming()
    local = now.astimezone(zone_for(user_id))
    beat = {"key": WELCOME_MOVE, "move": WELCOME_MOVE, "ms": WELCOME_MS,
            "line": lang.say(f"idle_welcome_{part_of_day(local)}")}
    ids = [str(n.get("node_id") or "") for n in node_store.list_nodes() or []]
    sent = _send(ids, beat)
    logger.info("[idle] user=%s welcome sent=%s", user_id, sent)
    return sent


def heard_on_robot(user_id: str) -> None:
    """A call opened on his robot: he is home (`api/voice_ws/session`, on the background pool)."""
    from app.brain import lang
    from app.utils.user_profiles import active_user_profile_context
    if not offered(user_id):
        return
    try:
        with active_user_profile_context({"chat_id": user_id, "user_id": user_id,
                                          "permissions": "all", "relation": "user"}), \
                lang.using(lang.for_user(user_id)):
            heard(user_id)
            welcome(user_id)
    except (PyMongoError, OSError, RuntimeError) as exc:   # never worth a failed call
        logger.warning("[idle] welcome skipped for %s: %s", user_id, exc)


def _hum() -> Dict[str, Any]:
    return {"key": RADIO_MOVE, "move": RADIO_MOVE, "line": "", "ms": RADIO_HUM_MS}


def _still() -> Dict[str, Any]:
    return {"key": STILL_MOVE, "move": STILL_MOVE, "line": ""}


def radio_changed() -> int:
    """A station started, changed or stopped (`radio_store`, in his scope): she hums at once on
    each of his robots it plays on alone, and is still on those it no longer does. Never fails
    the radio; how many boards took it."""
    from app.api.voice_ws import calls
    from app.features import node_store, robot_busy
    from app.utils.user_profiles import current_user_id
    user_id = current_user_id() or ""
    if not offered(user_id):
        return 0
    try:
        state = _state()
        if not _moving(state, datetime.now(timezone.utc)):
            return 0
        ids = [str(n.get("node_id") or "") for n in node_store.list_nodes() or []]
        humming = [nid for nid in ids if robot_busy._radio_line(nid, "ar")
                   and len(robot_busy.lines_for(nid)) == 1]
        stopped = [nid for nid in state.get("humming") or [] if nid not in humming]
        sent = 0
        if humming and not calls.live(user_id):
            sent += _send(humming, _hum())
        if stopped:
            sent += _send(stopped, _still())
        # The minute's hums carry on from here; one that comes while she hums only lengthens it.
        _save(humming=humming if not calls.live(user_id) else [])
        return sent
    except (PyMongoError, OSError, RuntimeError) as exc:   # her face never fails the radio
        logger.warning("[idle] hum not sent: %s", exc)
        return 0


def _waiting_beat(state: Dict[str, Any], rng: random.Random) -> Dict[str, Any]:
    from app.brain import lang
    lines = [k for k in WAIT_LINES if k != state.get("said")] or list(WAIT_LINES)
    key = rng.choice(lines)
    return {"key": WAIT_MOVE, "move": WAIT_MOVE, "line": lang.say(key), "said": key, "special": True}


def _bored_beat(state: Dict[str, Any], now: datetime, rng: random.Random,
                days: int = 0) -> Optional[Dict[str, Any]]:
    from app.brain import lang
    talk, bored = _aware(state.get("last_talk")), _aware(state.get("last_bored"))
    if not talk or now - talk < BORED_AFTER or (bored and now - bored < BORED_EVERY):
        return None
    lines = [k for k in BORED_LINES if k != state.get("said")] or list(BORED_LINES)
    key = rng.choice(lines)
    return {"key": BORED_MOVE, "move": BORED_MOVE, "line": lang.say(key), "said": key,
            "special": True, "bored": True,
            "scene": f"{BORED_MOVE}+" + _bored_steps(state, days, rng)[1]}


def _bored_steps(state: Dict[str, Any], days: int, rng: random.Random) -> tuple:
    """(the move at its heart, the scene) of a bored scene she can play, not one just played."""
    mine = set(unlocked(days))
    recent = set((state.get("recent") or [])[-RECENT_KEEP:])
    hearts = [m for m in BORED_SCENES if m in mine and m not in recent] or \
        [m for m in BORED_SCENES if m in mine]
    if not hearts:
        return "look_around", _scene(SCENES["look_around"], days)
    heart = rng.choice(hearts)
    return heart, _scene(BORED_SCENES[heart], days)


def _bored_scene_beat(state: Dict[str, Any], now: datetime, days: int,
                      rng: random.Random) -> Optional[Dict[str, Any]]:
    """Not a word from him for `BORED_SCENE_AFTER`: most beats are a long scene of her own."""
    talk = _aware(state.get("last_talk"))
    if (state.get("pace") or DEFAULT_PACE) == "always":
        # Her boredom shows all the time (his words, 20 Dec 2026), even while he talks.
        if rng.random() >= BORED_SHARE_ALWAYS:
            return None
    elif not talk or now - talk < BORED_SCENE_AFTER or rng.random() >= BORED_SHARE:
        return None
    mine = set(unlocked(days))
    recent = set((state.get("recent") or [])[-RECENT_KEEP:])
    if not [m for m in BORED_SCENES if m in mine and m not in recent]:
        return None   # every one played just now: a move of another kind
    heart, scene = _bored_steps(state, days, rng)
    return {"key": heart, "move": heart, "line": "", "scene": scene, "bored_scene": True}


def _keep_humming(user_id: str, state: Dict[str, Any], nodes: List[Dict[str, Any]],
                  now: datetime) -> int:
    """The radio's own clock, apart from her moves: each minute a fresh hum to every robot of his
    that plays a station and shows nothing else (it lasts past the next one), and "still" to one
    it stopped on. A call holds her mouth for the call."""
    from app.api.voice_ws import calls
    from app.features import robot_busy
    ids = [str(n.get("node_id") or "") for n in nodes]
    live = calls.live(user_id)
    humming = [] if live else [nid for nid in ids if robot_busy._radio_line(nid, "ar")
                               and len(robot_busy.lines_for(nid)) == 1]
    stopped = [nid for nid in state.get("humming") or [] if nid not in humming]
    sent = 0
    last = _aware(state.get("hummed_at"))
    fresh = [nid for nid in humming if nid not in (state.get("humming") or [])]
    due = humming if (not last or now - last >= timedelta(seconds=RADIO_HUM_GAP_S)) else fresh
    if due:
        sent += _send(due, _hum())
    if stopped and not live:
        _send(stopped, _still())
    if due or stopped:
        fields: Dict[str, Any] = {"humming": humming}
        if due:
            fields["hummed_at"] = now
        _save(**fields)
    return sent


def beat_for(user_id: str, nodes: List[Dict[str, Any]], now: datetime,
             rng: random.Random) -> int:
    """One tenant's turn on the minute (in his scope): a beat to his robots if one is due and
    nothing stands in its way. How many boards took it."""
    from app.features import robot_busy
    from app.utils.time import zone_for
    state = _state()
    days = _days_with_her(nodes, now)
    if "learned" not in state:
        # What she can do the day the switch comes on is hers already: only what unlocks
        # later is news. The row may be there already (he talked to her first, or set her moves).
        first = {"learned": unlocked(days), "last_talk": state.get("last_talk") or now}
        state = {**state, **first}
        _save(**first, next_at=now)
    if not _moving(state, now):   # he turned her moves off, or quiet for a while
        if state.get("humming"):
            _send(state["humming"], _still())
            _save(humming=[])
        return 0
    hummed = _keep_humming(user_id, state, nodes, now)
    sent = hummed
    next_at = _aware(state.get("next_at"))
    if (next_at and now < next_at) or _quiet(user_id, now):
        if not (next_at and now < next_at):
            _save(next_at=now + timedelta(seconds=RETRY_S))
        if hummed:
            logger.info("[idle] user=%s beat=- hum=%s sent=0", user_id, hummed)
        return sent
    ids = [str(n.get("node_id") or "") for n in nodes]
    free = [nid for nid in ids if not robot_busy.lines_for(nid)]
    beat = None
    if free:
        if _coming(state, now):
            beat = _waiting_beat(state, rng)
        else:
            if state.get("coming"):
                not_coming()   # he never came: she stops looking at the door
            local = now.astimezone(zone_for(user_id))
            special = occasion(state, local) if rng.random() < OCCASION_SHARE else None
            if special:
                special["special"] = True
            beat = (_bored_beat(state, now, rng, days) or special
                    or _bored_scene_beat(state, now, days, rng)
                    or choose(state, local, days, rng, user_id))
    pace = state.get("pace") or DEFAULT_PACE
    if beat and pace in FILL_GAP_MS and beat.get("key") != WAIT_MOVE:
        local = now.astimezone(zone_for(user_id))
        beat["fill"] = ",".join(_fill(state, local, days, rng, _cold(user_id)))
        beat["gap"] = FILL_GAP_MS[pace]
    if beat:
        sent += _send(free, beat)
        _remember(state, beat, now, rng)
    else:
        _save(next_at=now + timedelta(seconds=RETRY_S))
    # A hum is its own count: a minute with only the radio's hum is "beat=- hum=1", not a beat.
    logger.info("[idle] user=%s beat=%s hum=%s sent=%s", user_id, (beat or {}).get("key") or "-",
                hummed, sent - hummed)
    return sent


def tick(mongo_db, now: Optional[datetime] = None, rng: Optional[random.Random] = None) -> int:
    """The minute runner's turn: each account with the switch on and an online robot that draws
    it. One account never stops the others; how many boards took a beat."""
    from app.brain import lang
    from app.utils.user_profiles import active_user_profile_context
    if mongo_db is None:
        return 0
    now = now or datetime.now(timezone.utc)
    rng = rng or random.Random()
    try:
        # بلا سقف: every online robot that plays her moves gets its beat; one small row each.
        rows = list(mongo_db["sandy_nodes"].find(
            {"online": True, "capabilities": CAPABILITY},
            {"node_id": 1, "user_id": 1, "paired_at": 1}))
    except PyMongoError as exc:
        logger.warning("[idle] the robots could not be read: %s", exc)
        return 0
    by_user: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        uid = str(row.get("user_id") or "")
        if uid and offered(uid):
            by_user.setdefault(uid, []).append(row)
    sent = 0
    for uid, nodes in by_user.items():
        try:
            with active_user_profile_context({"chat_id": uid, "user_id": uid,
                                              "permissions": "all", "relation": "user"}), \
                    lang.using(lang.for_user(uid)):
                sent += beat_for(uid, nodes, now, rng)
        except (PyMongoError, OSError, RuntimeError) as exc:  # her face never stops the tick
            logger.warning("[idle] user %s skipped: %s", uid, exc)
    return sent
