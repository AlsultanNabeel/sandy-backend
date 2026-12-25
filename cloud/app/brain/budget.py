"""His month's spending against the limit he set: what the model is told once an expense is saved,
by talk (`tools_blocks.remember`) or from a receipt (`tools_receipts`)."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from app.blocks import entries
from app.brain.ctx import TurnCtx


def spending_of(user_id: str) -> Optional[Tuple[float, float]]:
    """(this month's spending, his limit), or None with no limit."""
    from app.features import users_store

    budget = users_store.get_budget(user_id)
    return (entries.stats(currency=users_store.get_currency(user_id))["spent"], budget) if budget else None


def note(user_id: str, spending: Optional[Tuple[float, float]] = None) -> str:
    """A line for the model once this month's spending passes 80% of the limit, else ""."""
    spending = spending or spending_of(user_id)
    if not spending:
        return ""
    spent, budget = spending
    if spent < budget * 0.8:
        return ""
    state = "تعدّى ميزانية الشهر" if spent >= budget else "قرّب يخلّص ميزانية الشهر"
    return f"{state}: صرف {spent:g} من {budget:g}. نبّهيه بلطف."


def after_expense(ctx: TurnCtx, out: Dict[str, Any]) -> None:
    """What an expense just saved does to the month: the note on the tool's answer ``out``, the
    app's warning under the reply, and her face."""
    spending = spending_of(ctx.user_id)
    line = note(ctx.user_id, spending)
    if line:
        out["budget"] = line
        # The same numbers for the app's warning under the reply (`parts`), not the model's.
        ctx.artifacts["budget"] = {"spent": spending[0], "limit": spending[1]}
    if spending and spending[0] >= spending[1]:
        # Past his month's limit: her face is worried, with no sound (`face_events`).
        from app.features import face_events
        face_events.on(ctx.user_id, "urgent")
