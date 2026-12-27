"""She is alive nearly all the time, out of the box (20 Dec 2026).

His words: «خلي ساندي فعلا احيا يعني دايما تعمل حركات حاسسها مش كتير بتعمل وخلي حركات الملل تظهر
دايما بديش تكون هادية بدي معظم الوقت ٩٥ فالمية واكتر بتتفاعل وحيوية». So the default pace is now
`always`: a beat every minute, and to a board that says `idle_fill` (firmware 0.13.19) each beat
carries a fill of moves she plays by herself between beats, a few seconds apart, most of them her
bored ones. He can still turn her down (calm, normal, lively) from the app, the chat and the call,
and turning her off or quiet stops a moving robot at once. The switch is on unless SANDY_FLAGS
says otherwise for it.
"""
from __future__ import annotations

from datetime import timedelta

from brain_fakes import A, brain_db  # noqa: F401 (fixture)
from test_idle_life import MINE, NOON, beat, beats, run, sent  # noqa: F401 (fixture)

from app.features import idle_life, idle_moves
from app.utils import flags
from app.utils.user_profiles import active_user_profile_context

BOARD_MOVES = set(idle_moves.QUIRKS) | {"peek", "look_door", "welcome", "bounce", "party",
                                       "crescent", "hum"}


def fill_on():
    beat(MINE, ("idle_life", "idle_scenes", "idle_fill"))


def mine(fn, *a, **kw):
    with active_user_profile_context(A):
        return fn(*a, **kw)


def test_always_is_the_default_pace_and_his_to_lower():
    assert idle_life.DEFAULT_PACE == "always"
    assert list(idle_life.PACES) == ["calm", "normal", "lively", "always"]


def test_a_beat_every_minute_with_a_fill_for_between(sent, brain_db):  # noqa: F811
    fill_on()
    run(brain_db, 60)
    got = beats(sent)
    assert len(got) >= 55
    for b in got:
        assert b["gap"] <= 4000 and b["for"] >= 75000
        names = b["fill"].split(",")
        assert 6 <= len(names) <= idle_life.FILL_MAX
        assert set(names) <= BOARD_MOVES and "sleep" not in names and "hum" not in names


def test_most_of_the_fill_is_her_boredom(sent, brain_db):  # noqa: F811
    fill_on()
    run(brain_db, 30)
    names = [n for b in beats(sent) for n in b["fill"].split(",")]
    bored = sum(n in idle_moves.BORED_SCENES for n in names)
    assert bored >= len(names) // 2


def test_bored_scenes_show_even_while_he_talks(sent, brain_db):  # noqa: F811
    fill_on()
    run(brain_db, 1)
    for m in range(60):
        mine(idle_life.heard, "userA", now=NOON + timedelta(minutes=1 + m))
        run(brain_db, 1, start=NOON + timedelta(minutes=1 + m), seed=m)
    scenes = {idle_moves.scene_of(s, 30) for s in idle_moves.BORED_SCENES.values()}
    bored = [b for b in beats(sent) if b["move"] in scenes]
    assert len(bored) >= len(beats(sent)) // 3


def test_an_older_board_gets_no_fill(sent, brain_db):  # noqa: F811
    run(brain_db, 10)
    assert beats(sent) and all("fill" not in b for b in beats(sent))


def test_a_lower_pace_has_less_or_no_fill(sent, brain_db):  # noqa: F811
    fill_on()
    mine(idle_life.configure, pace="lively")
    run(brain_db, 10)
    assert beats(sent) and all(b["gap"] >= 8000 for b in beats(sent))
    sent.clear()
    mine(idle_life.configure, pace="normal")
    run(brain_db, 30, start=NOON + timedelta(hours=1))
    assert beats(sent) and all("fill" not in b for b in beats(sent))


def test_off_or_quiet_stops_a_moving_robot_at_once(sent, brain_db):  # noqa: F811
    fill_on()
    mine(idle_life.configure, on=False)
    assert beats(sent)[-1]["move"] == "still"
    sent.clear()
    mine(idle_life.configure, on=True)
    mine(idle_life.configure, mute_minutes=30)
    assert beats(sent)[-1]["move"] == "still"


def test_the_switch_is_on_unless_set(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert flags.on("idle_life", "anyone") and "idle_life" in flags.enabled_for("anyone")
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": []}')
    assert not flags.on("idle_life", "anyone") and "idle_life" not in flags.enabled_for("anyone")
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": ["someone"]}')
    assert not flags.on("idle_life", "anyone") and flags.on("idle_life", "someone")
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert not flags.on("radio", "anyone")   # every other switch is still off until set
