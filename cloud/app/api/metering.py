"""Per-account quota for chat and every route that spends money on a provider.

One unit per call against the same daily/per-minute budget as a chat message.
"""
from __future__ import annotations

import os
from typing import Optional, Tuple

from app.brain import lang
from app.features import allowance

# (daily, per minute). The owner (by token or by account) and subscribers share the top tier.
SUBSCRIBER_DAILY, SUBSCRIBER_PER_MIN = 5000, 60
FREE_DAILY, FREE_PER_MIN = 40, 12
# Minutes of voice a day (live calls on the app or the robot, and replies read aloud), from
# the settings; a subscriber's (and the owner's) is higher.
CALL_MINUTES_FREE = float(os.getenv("SANDY_CALL_MINUTES_FREE", "10"))
CALL_MINUTES_SUBSCRIBER = float(os.getenv("SANDY_CALL_MINUTES_SUBSCRIBER", "60"))
# Listening mode's own day (phase eight), apart from the call's minutes: the live model is
# silent then, only the transcriber costs (about ten cents an hour).
LISTEN_MINUTES_DAILY = float(os.getenv("SANDY_LISTEN_MINUTES_DAILY", "240"))

# The app shows the message, in the user's language (`lang`, `limit_<code>`); the code is
# for branching.
_LIMIT_CODES = ("rate_limited", "daily_quota_exceeded", "call_minutes_exceeded", allowance.CODE)


def _limits(role: str, user_id: str) -> Tuple[int, int]:
    from app.features import users_store

    if role == "owner" or is_owner_account(user_id) or users_store.is_subscriber(user_id):
        return SUBSCRIBER_DAILY, SUBSCRIBER_PER_MIN
    return FREE_DAILY, FREE_PER_MIN


def meter_or_error(role: str, user_id: str) -> Optional[str]:
    """Record one unit; the error code if over the limit, else None."""
    from app.features import usage_store

    daily, per_min = _limits(role, user_id)
    return usage_store.check_and_record(
        user_id, daily_limit=daily, per_min_limit=per_min
    )


def paid_extra_or_error(role: str, user_id: str) -> Optional[str]:
    """`meter_or_error` for what waits once the month's allowance is used: a picture, a photo
    read, a summary. The chat itself never does (`brain/essentials`)."""
    return allowance.CODE if allowance.over(user_id) else meter_or_error(role, user_id)


def refund(user_id: str) -> None:
    """Give back a unit `meter_or_error` took for a call that then billed nothing."""
    from app.features import usage_store

    usage_store.refund(user_id)


def is_owner_account(user_id: str) -> bool:
    """The account itself is marked the project owner's in the settings (SANDY_OWNER_ACCOUNTS),
    however it signed in."""
    from app import config

    wanted = {u.strip() for u in config.SANDY_OWNER_ACCOUNTS.split(",") if u.strip()}
    return bool(user_id) and user_id in wanted


def voice_seconds_left(user_id: str) -> float:
    """Seconds of voice this account has left today."""
    return max(0.0, _voice_cap_s(user_id) - _voice_used_s(user_id))


def _voice_used_s(user_id: str) -> float:
    from app.features import usage_store
    return usage_store.voice_seconds_today(user_id)


def _voice_cap_s(user_id: str) -> float:
    """The subscriber's cap for a subscriber or the owner's account, by the account and never by
    how it signed in."""
    from app.features import users_store
    top = is_owner_account(user_id) or users_store.is_subscriber(user_id)
    return (CALL_MINUTES_SUBSCRIBER if top else CALL_MINUTES_FREE) * 60


def take_voice_seconds(user_id: str, seconds: float) -> bool:
    """``seconds`` taken before they are spent, so that many at once cannot all pass the day's last
    minute; False, and nothing taken, when the day was over without them."""
    from app.features.usage_store import add_voice_seconds
    add_voice_seconds(user_id, seconds)
    if _voice_used_s(user_id) - seconds < _voice_cap_s(user_id):
        return True
    add_voice_seconds(user_id, -seconds)
    return False


def listen_seconds_left(user_id: str) -> float:
    """Seconds of listening mode this account has left today (any account, subscribed or not)."""
    from app.features import usage_store
    return max(0.0, LISTEN_MINUTES_DAILY * 60 - usage_store.listen_seconds_today(user_id))


def limit_response(code: str) -> dict:
    return {
        "error": code,
        "message": lang.say(f"limit_{code}" if code in _LIMIT_CODES else "limit_other"),
    }


def meter_claims(claims: dict) -> Optional[Tuple[dict, int]]:
    """Meter a signed-in caller: a ready ``(body, 429)`` refusal, or None."""
    over = meter_or_error(claims["role"], str(claims["user_id"]))
    if over:
        return limit_response(over), 429
    return None
