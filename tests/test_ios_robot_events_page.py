"""The app's «شو صار عالروبوت؟» page (16 Dec 2026): the robot's history (`GET /api/robot/events`,
`features/robot_events.py`) was readable from the chat and the call but not from the app. The page
sits in the robot's hub, reads the same route, and says each event and its reason in plain words.
Swift is type-checked in CI; here the wiring and the words are held.
"""
from __future__ import annotations

import pathlib
import re

from app.features import robot_events as RE

APP = pathlib.Path(__file__).resolve().parents[1] / "ios" / "SandyApp"
VIEW = APP / "Features" / "Sandy" / "RobotEventsView.swift"
BOARD = APP.parents[1] / "firmware" / "brain-core" / "main"
L10N = (APP / "Localization" / "L10n+Robot.swift").read_text()


def _keys(lang: str) -> set:
    part = L10N.split(f"        {lang}: [", 1)[1].split("\n        ]", 1)[0]
    return set(re.findall(r'"([a-zA-Z0-9_.]+)":', part))


def _board_reasons() -> set:
    """Every reason the board's code sends: a call's or the radio's end, a crash, a part's status."""
    said = "\n".join(f.read_text() for f in sorted(BOARD.glob("*.c")))
    sent = re.findall(r"\b(?:events_add|session_end|radio_close)\(([^;]*)", said)
    words = {w for call in sent for w in re.findall(r'"([a-z_]+)"', call)} - RE.KINDS
    status = (BOARD / "sandy_status.c").read_text()
    return words | set(re.findall(r'^ +\d+, "([a-z_]+)",$', status, re.M))


def test_the_page_reads_the_robots_history_route():
    src = VIEW.read_text()
    assert "struct RobotEventsView: View" in src
    assert '"/api/robot/events?days=' in src


def test_the_robots_hub_links_to_it():
    hub = (APP / "Features" / "Sandy" / "RobotView.swift").read_text()
    assert '"robot.hub.events") { RobotEventsView() }' in hub


def test_every_kind_and_reset_reason_has_words_in_both_languages():
    need = {"hub.events", "events.empty", "events.failed", "events.more"}
    need |= {f"events.kind.{k}" for k in RE.KINDS}
    need |= {f"events.why.{r}" for r in RE.RESET_REASONS}
    need |= {f"events.why.{r}" for r in _board_reasons()}
    for lang in ("ar", "en"):
        missing = need - _keys(lang)
        assert not missing, (lang, sorted(missing))
