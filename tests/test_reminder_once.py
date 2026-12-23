"""The same reminder asked for twice in one turn is the model repeating itself: one reminder. Two equal
expenses are two, he may have bought two coffees."""
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import entries, schedules
from app.brain import tools
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context


def test_the_same_reminder_twice_in_a_turn_is_one(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        ctx, args = TurnCtx(user_id="userA"), {"text": "الدوا", "when": "بكرا الساعة 9 الصبح"}
        first, second = (tools.execute("schedule", dict(args), ctx) for _ in range(2))
        assert first["ok"] and second["id"] == first["id"]
        assert len(schedules.list_schedules("reminder")) == 1
        # Another time is another reminder, and so is the same one after it was cancelled, or next turn.
        assert tools.execute("schedule", {**args, "when": "بكرا الساعة 10 الصبح"}, ctx)["id"] != first["id"]
        schedules.update(first["id"], status="cancelled")
        assert tools.execute("schedule", dict(args), ctx)["id"] != first["id"]
        assert tools.execute("schedule", dict(args), TurnCtx(user_id="userA"))["ok"]


def test_two_equal_expenses_are_both_kept(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        ctx = TurnCtx(user_id="userA", message="قهوتين كل وحدة بخمسة")
        for _ in range(2):
            assert tools.execute("remember", {"kind": "expense", "text": "قهوة", "data": {"amount": 5}}, ctx)["ok"]
        assert len(entries.list_entries("expense")) == 2
