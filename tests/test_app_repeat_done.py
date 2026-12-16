"""Done on a repeating reminder's banner takes it off the robot's face.

A repeat keeps its series, so the phone does not close it; it tells the
server only that this ring is over (`POST /api/schedules/<id>/seen`). That is
sent now, not through the outbox: sent late, it could take down the next ring.
"""
from pathlib import Path

IOS = Path(__file__).resolve().parent.parent / "ios" / "SandyApp"
MANAGER = (IOS / "Services" / "NotificationManager.swift").read_text(encoding="utf-8")
BLOCKS = (IOS / "Core" / "Networking" / "APIClient+Blocks.swift").read_text(encoding="utf-8")


def _done_case():
    start = MANAGER.index("case .done:")
    return MANAGER[start:MANAGER.index("case .delete:", start)]


def test_a_repeats_done_tells_the_server_it_was_seen():
    done = _done_case()
    assert "} else {" in done
    assert "api.seenSchedule(id: reminderId)" in done.split("} else {", 1)[1]


def test_a_one_off_done_still_closes_it():
    assert 'api.updateSchedule(id: reminderId, status: "cancelled")' in _done_case()


def test_seen_is_sent_now_not_kept_for_later():
    start = BLOCKS.index("func seenSchedule(")
    body = BLOCKS[start:BLOCKS.index("\n    }\n", start)]
    assert 'send("/api/schedules/\\(id)/seen", method: "POST")' in body
    assert "queued(" not in body
