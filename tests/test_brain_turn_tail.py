"""After the reply's last word, the stream's `done` waits on the turn's own reads: whether the
app stopped it (`stops.take`), the due messages to his future self (`future.due`) and the undo
offer (`changes.of_turn`). They need nothing of one another, so they run side by side, and the
due message still rides on the reply, last."""
from __future__ import annotations

import threading

from brain_fakes import A, ScriptedModel, brain_db, text_reply  # noqa: F401

from app.blocks import changes
from app.brain import future, loop, stops
from app.utils.user_profiles import active_user_profile_context


def _turn(model, message):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA", source="web",
                             complete=model)


def test_the_three_reads_after_the_reply_run_side_by_side(brain_db, monkeypatch):  # noqa: F811
    # Each read waits until all three are running: one after another, the first times out.
    together = threading.Barrier(3, timeout=2)
    met = []

    def _meet(name, value):
        def read(*a, **k):
            together.wait()
            met.append(name)
            return value
        return read

    monkeypatch.setattr(stops, "take", _meet("take", None))
    monkeypatch.setattr(future, "due", _meet("due", ("📬 رسالة منك لنفسك", ["d1"])))
    monkeypatch.setattr(future, "mark_delivered", lambda ids: len(ids))
    monkeypatch.setattr(changes, "of_turn", _meet("of_turn", []))

    state = _turn(ScriptedModel(text_reply("أهلين")), "احكيلي نكتة قصيرة")

    assert sorted(met) == ["due", "of_turn", "take"]
    assert state["final_response"] == "أهلين\n\n📬 رسالة منك لنفسك"
    assert state["undo"] is None


def test_a_stopped_reply_carries_no_due_message(brain_db, monkeypatch):  # noqa: F811
    delivered = []
    monkeypatch.setattr(stops, "take", lambda *a, **k: "أهل")
    monkeypatch.setattr(future, "due", lambda *a, **k: ("📬 رسالة منك لنفسك", ["d1"]))
    monkeypatch.setattr(future, "mark_delivered", lambda ids: delivered.extend(ids))

    state = _turn(ScriptedModel(text_reply("أهلين")), "احكيلي نكتة قصيرة")

    assert "📬" not in state["final_response"]
    assert delivered == []
