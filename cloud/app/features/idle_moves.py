"""What her face can do between tasks (`idle_life` picks one): her moves by the day each unlocks and
the hour it fits, the scenes around them, and how likely each is now."""

from __future__ import annotations

import random
from datetime import datetime
from typing import Dict, List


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
# Each move as a short scene with the moves around it (`scene_of`; a step's ":ms" is how long it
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
BORED_SCENES: Dict[str, str] = {
    "fly": "sigh+look_around:5600+fly:18000+giggle:4000",
    "bubble": "sigh+bubble:10800+giggle:4000",
    "peekaboo": "stare+side_eye:5200+peekaboo:6600+giggle:4000",
    "dance": "look_around:5600+hum:10000+dance:12000",
    "dizzy": "sigh+dizzy:6000+cross_eyed:5200+giggle:4000",
    "hiccup": "yawn+hiccup:8100+startle+giggle:3000",
    "cross_eyed": "side_eye+cross_eyed:5200+stare+giggle:3000",
}


def part_of_day(local: datetime) -> int:
    """0 morning, 1 afternoon, 2 evening (and night), on his clock."""
    return 0 if 5 <= local.hour < 12 else 1 if local.hour < 18 else 2


def unlocked(days: int) -> List[str]:
    return [m for m, (day, _) in QUIRKS.items() if day <= days]


def pick(rng: random.Random, weighted: Dict[str, float]) -> str:
    names = [n for n, w in weighted.items() if w > 0]
    if not names:
        return ""
    return rng.choices(names, weights=[weighted[n] for n in names])[0]


def night(local: datetime) -> bool:
    return local.hour >= NIGHT_FROM or local.hour < NIGHT_TO


def cold_now(user_id: str) -> bool:
    """The weather she already has for his city is cold (never fetched here: the minute runner
    must not wait on the net; a glance fetches it)."""
    from app.features import weather
    city = weather.home_city(user_id) if user_id else ""
    now = weather.cached(city) if city else None
    try:
        return now is not None and float(now.get("temp_c")) < COLD_C
    except (TypeError, ValueError):
        return False


def scene_of(steps: str, days: int) -> str:
    """A scene's steps she has learned by now, joined with "+" as the board reads it."""
    mine = set(unlocked(days))
    return "+".join(step for step in steps.split("+") if step.split(":")[0] in mine)


def weight(move: str, local: datetime, cold: bool) -> float:
    """How often a move comes at this hour: sleepier at night, colder on a cold day."""
    dark = night(local)
    w = QUIRKS[move][1][part_of_day(local)]
    if w and dark and move in SLEEPY_MOVES:
        w *= MOOD_WEIGHT
    if w and cold and move in COLD_MOVES:
        w *= MOOD_WEIGHT * (2 if dark else 1)
    return w
