"""A push that missed a bad moment goes again (B6-12); the history list goes past its first page
(B3-09), and an older app's copy of a turn is not kept twice."""
from __future__ import annotations

from datetime import timedelta

import pytest
from brain_fakes import A, brain_db, chat_lines  # noqa: F401
from test_chat_first_send_and_retry import _h, env  # noqa: F401
import test_schedule_runner as due
from test_schedule_runner import _add, _get, _tick, push  # noqa: F401

from app.api import conversations_api as C
from app.services import apns
from app.services import schedule_runner as R


class _Answer:
    def __init__(self, code, reason=""):
        self.status_code, self.reason, self.text = code, reason, reason

    def json(self):
        return {"reason": self.reason}


@pytest.fixture
def apple(monkeypatch):
    """Apple's side: `plan` is what each post does, in order; the last one stays."""
    class Http:
        plan, posts = [], []

        def post(self, url, headers, content, timeout=None):
            self.posts.append(headers)
            step = self.plan.pop(0) if len(self.plan) > 1 else self.plan[0]
            if isinstance(step, Exception):
                raise step
            return step
    http = Http()
    http.plan, http.posts = [], []
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(apns, "_http", lambda: http)
    monkeypatch.setattr(apns, "_cached_token", "signed")
    monkeypatch.setattr(apns, "_cached_at", 10.0**12)
    return http


def test_a_dead_connection_costs_one_more_try_and_shows_once(apple):
    apple.plan = [OSError("reset"), _Answer(200)]
    assert apns.send("tok", "t", "b", data={"schedule_id": "s1"}) == (True, "ok")
    assert [h["apns-collapse-id"] for h in apple.posts] == ["s1", "s1"]
    apple.plan, apple.posts[:] = [OSError("down")], []
    assert apns.send("tok", "t", "b") == (False, "transport_error")
    assert len(apple.posts) == 2 and len({h["apns-collapse-id"] for h in apple.posts}) == 1


def test_a_refused_provider_token_is_not_used_again(apple):
    apple.plan = [_Answer(403, "ExpiredProviderToken")]
    assert apns.send("tok", "t", "b") == (False, "http_403")
    assert apns._cached_token is None


@pytest.mark.parametrize("status, tries", [("transport_error", 4), ("http_503", 4), ("http_400", 1), ("gone", 1)])
def test_a_push_waits_a_minute_and_goes_again_when_that_may_help(brain_db, push, status, tries):  # noqa: F811
    push["state"].update(ok=False, status=status)
    sid, now = _add("daily_nudge", "صباح الخير"), due.NOW
    for _ in range(6):
        _tick(now=now)
        now += timedelta(minutes=1)
    assert len(push["sent"]) == tries and _get(sid)["status"] == "failed"


def test_a_push_that_goes_the_second_time_is_sent_and_her_robot_rings_once(brain_db, push, monkeypatch):  # noqa: F811
    rang = []
    monkeypatch.setattr(R, "_ring_robot", lambda *a: rang.append(1))
    push["state"].update(ok=False, status="transport_error")
    sid = _add()
    _tick()
    assert _get(sid)["status"] == "pending"
    push["state"].update(ok=True, status="ok")
    _tick(now=due.NOW + timedelta(minutes=1))
    assert _get(sid)["status"] == "sent" and rang == [1]


# ── his chats ──

UID, CID = A["chat_id"], "conversation-1"


def test_the_list_goes_on_from_the_last_row(env, monkeypatch):  # noqa: F811
    c, db, _ = env
    monkeypatch.setattr(C, "_PAGE", 3)
    for i in range(5):
        db["conversations"].insert_one({"_id": f"conversation-{i}", "user_id": "u1", "title": str(i),
                                        "updated_at": f"2026-12-0{i + 1}T00:00:00+00:00"})
    db["conversations"].insert_one({"_id": "conversation-b", "user_id": "u2", "title": "his",
                                    "updated_at": "2026-12-01T00:00:00+00:00"})

    def ids(**q):
        return [r["title"] for r in c.get("/api/conversations", query_string=q, headers=_h("u1")).get_json()["items"]]
    assert ids() == ["4", "3", "2"]
    assert ids(before="2026-12-03T00:00:00+00:00") == ["2", "1", "0"]


def test_an_older_apps_copy_of_a_turn_the_server_kept_first_is_not_a_second_one(brain_db):  # noqa: F811
    """It names no message: both lines came twice whenever the server was the quicker one."""
    C.keep_turn(brain_db, UID, CID, "message-1", "مرحبا", [], {"reply": "أهلين"}, None)
    C.keep_line(brain_db, UID, CID, "user", "مرحبا")
    C.keep_line(brain_db, UID, CID, "sandy", "أهلين")
    assert len(chat_lines(brain_db, CID)) == 2
    brain_db["conversation_messages"].update_one({"conversation_id": CID, "role": "sandy"},
                                                 {"$set": {"ts": "2026-01-01T00:00:00+00:00"}})
    C.keep_line(brain_db, UID, CID, "user", "مرحبا")          # he said it again, later
    assert len(chat_lines(brain_db, CID)) == 3
