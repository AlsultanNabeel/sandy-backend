"""She is always alive: scenes, boredom, night and cold (16 Dec 2026, his words: «بدي ساندي حية
اكتر»).

Each beat to a board that plays scenes (`idle_scenes`, firmware 0.13.18) is a short scene, the
move with the moves around it, ten to twenty seconds; an older board gets the move alone. A beat
comes every minute and a half to three. After twenty minutes without a word from him most beats
are a long scene of her own (a fly chase, bubbles, dancing alone) over her calm or sleepy face.
At night her sleepy moves come far more often, on a cold day her cold ones (the blanket most at
night). She never falls asleep on her own: only when he says good night.
"""
from __future__ import annotations

import random
import re
from datetime import timedelta
from pathlib import Path

from brain_fakes import brain_db  # noqa: F401 (fixture)
from test_idle_life import MINE, NOON, beat, beats, run, sent  # noqa: F401 (fixture)

from app.features import idle_life, weather

FACE = (Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"
        / "sandy_face.c").read_text(encoding="utf-8")
BOARD_MOVES = set(re.findall(r'\{"(\w+)",\s*LIFE_\w+,\s*\d+,', FACE))


def scenes_on():
    beat(MINE, ("idle_life", "idle_scenes"))


def steps(b):
    return [s.split(":")[0] for s in b["move"].split("+")]


def test_every_scene_is_made_of_moves_the_board_knows():
    for name, scene in {**idle_life.SCENES, **idle_life.BORED_SCENES}.items():
        names = [s.split(":")[0] for s in scene.split("+")]
        assert name in names and set(names) <= BOARD_MOVES, name
    assert set(idle_life.QUIRKS) <= BOARD_MOVES
    assert set(idle_life.SCENES) >= {m for m, (_, w) in idle_life.QUIRKS.items() if any(w)}


def test_a_board_that_plays_scenes_gets_scenes_an_older_one_the_move(sent, brain_db):  # noqa: F811
    run(brain_db, 30)
    old = [b for b in beats(sent) if b["move"] != "peek"]
    assert old and all("+" not in b["move"] for b in old)
    sent.clear()
    scenes_on()
    run(brain_db, 30, start=NOON + timedelta(hours=2))
    new = [b for b in beats(sent) if b["move"] != "peek"]
    assert new and all("+" in b["move"] for b in new)


def test_she_moves_every_minute_and_a_half_to_three(sent, brain_db):  # noqa: F811
    from app.utils.user_profiles import active_user_profile_context
    from test_idle_life import A
    with active_user_profile_context(A):
        idle_life.configure(pace="normal")   # the default is a beat every minute (`always`)
    run(brain_db, 60)
    assert 18 <= len(beats(sent)) <= 42


def test_bored_she_plays_long_scenes_of_her_own(sent, brain_db):  # noqa: F811
    scenes_on()
    run(brain_db, 1)
    sent.clear()
    run(brain_db, 10, start=NOON + timedelta(minutes=1))
    assert not any(steps(b)[0] in idle_life.BORED_SCENES and "+" in b["move"]
                   and b["move"] == idle_life._scene(idle_life.BORED_SCENES[steps(b)[0]], 30)
                   for b in beats(sent))
    sent.clear()
    run(brain_db, 60, start=NOON + idle_life.BORED_SCENE_AFTER)
    bored = [b for b in beats(sent) if b["move"] in
             {idle_life._scene(s, 30) for s in idle_life.BORED_SCENES.values()}]
    assert len(bored) >= len(beats(sent)) // 2
    assert any("fly:" in b["move"] for b in beats(sent))


def _share(brain_db, start, moves, hours=6, seed=3):  # noqa: F811
    from app.utils.user_profiles import active_user_profile_context
    from test_idle_life import A
    with active_user_profile_context(A):
        state = {"learned": idle_life.unlocked(30), "recent": []}
        rng = random.Random(seed)
        from zoneinfo import ZoneInfo
        local = start.astimezone(ZoneInfo("Africa/Cairo"))
        got = [idle_life._quirk(state, local, 30, rng, cold=moves == "cold")["move"]
               for _ in range(400)]
    return got


def test_at_night_she_is_sleepy_and_on_a_cold_day_cold(brain_db):  # noqa: F811
    day = _share(brain_db, NOON, "")
    night = _share(brain_db, NOON + timedelta(hours=13), "")      # 23:00 in Cairo
    sleepy = set(idle_life.SLEEPY_MOVES)
    assert sum(m in sleepy for m in night) > 2 * sum(m in sleepy for m in day)
    cold = _share(brain_db, NOON, "cold")
    assert sum(m in idle_life.COLD_MOVES for m in cold) > 2 * sum(m in idle_life.COLD_MOVES for m in day)


def test_the_cold_comes_from_the_weather_she_already_has(monkeypatch):
    monkeypatch.setattr(weather, "home_city", lambda uid: "Cairo")
    monkeypatch.setattr(weather, "cached", lambda city: {"temp_c": 6})
    assert idle_life._cold("userA") is True
    monkeypatch.setattr(weather, "cached", lambda city: {"temp_c": 24})
    assert idle_life._cold("userA") is False
    monkeypatch.setattr(weather, "cached", lambda city: None)
    assert idle_life._cold("userA") is False


def test_she_never_falls_asleep_on_her_own(sent, brain_db):  # noqa: F811
    scenes_on()
    run(brain_db, 12 * 60)
    assert not any("sleep" in steps(b) for b in beats(sent))
    assert "blanket" in idle_life.unlocked(0)
