"""An expense's money: what he paid, in what, and what it is in his own currency.

His own currency is the one he chose (`users_store.get_currency`); every sum is in it, so an
expense's ``amount`` always is. One paid in another keeps what he paid as well (``paid``,
``paid_currency``) and the ``rate`` of its day that made one of the other. With no rate to be had
the ``amount`` stays out, and so out of the sums, until `settle` finds one: it is never guessed.
A value he gave himself has no ``rate`` and is not worked out again from what he paid.

Expenses from before a currency was asked for carry none, and stay as they are.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date, datetime
from typing import Any, Dict, Mapping, Optional

from app.blocks import entries
from app.features import rates, users_store
from app.utils.thread_pool import submit_background
from app.utils.time import USER_TZ, as_utc
from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

FIELDS = ("amount", "currency", "paid", "paid_currency", "rate")
# A pass over his expenses (`settle`) no oftener than this, unless his currency changed.
_EVERY_S = 600.0
_settled: Dict[str, float] = {}
_lock = threading.Lock()


def code(value: Any) -> str:
    """An ISO code, "" for anything else."""
    text = str(value or "").strip().upper()
    return text if re.fullmatch(r"[A-Z]{3}", text) else ""


def day_of(at: Any = None) -> date:
    return as_utc(at or datetime.now(USER_TZ)).astimezone(USER_TZ).date()


def _number(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def valued(amount: float, currency: str, mine: str, day: date) -> Dict[str, Any]:
    """The money fields of ``amount`` paid in ``currency`` on ``day``, for a user whose own is ``mine``."""
    if currency == mine:
        return {"amount": amount, "currency": mine}
    paid = {"paid": amount, "paid_currency": currency}
    found = rates.rate(currency, mine, day)
    return {**paid, "amount": round(amount * found, 2), "currency": mine, "rate": found} if found else paid


def paid(data: Mapping[str, Any]) -> tuple[Optional[float], str]:
    """What he handed over and in what: the other currency's when its value is ours, else the amount."""
    if data.get("paid_currency") and ("rate" in data or _number(data.get("amount")) is None):
        return _number(data.get("paid")), str(data["paid_currency"])
    return _number(data.get("amount")), str(data.get("currency") or "")


def again(data: Mapping[str, Any], mine: str, day: date) -> Optional[Dict[str, Any]]:
    """``data`` with its value in ``mine``; None when there is nothing to change, or no rate yet."""
    amount, currency = paid(data)
    if amount is None or not currency or (data.get("currency") == mine and _number(data.get("amount")) is not None):
        return None
    new = valued(amount, currency, mine, day)
    if "amount" not in new:
        return None
    if data.get("paid_currency") and currency != data["paid_currency"]:
        # The value was his own word: it is turned over, and what he paid stays what he paid.
        new = {"amount": new["amount"], "currency": mine, "paid": data["paid"], "paid_currency": data["paid_currency"]}
    return {**{k: v for k, v in data.items() if k not in FIELDS}, **new}


def choose(user_id: str, currency: str) -> bool:
    """His own currency from now on. What he paid stays; its value in the new one is worked out at
    each expense's own day, in the background."""
    if not users_store.set_currency(user_id, currency):
        return False
    settle_later(user_id, now=True)
    return True


def settle(user_id: str) -> int:
    """Every expense whose value is not in his currency yet gets it, where there is a rate."""
    mine, done, missed = users_store.get_currency(user_id), 0, 0
    if not mine:
        return 0
    for row in entries.not_in(mine):
        new = again(row["data"], mine, day_of(row["at"]))
        if new is None:
            missed += 1
            if missed >= 3 and not done:  # the service is away: the next pass
                break
            continue
        done += entries.revalue(row["id"], row["data"], new, FIELDS)
    return done


def settle_later(user_id: str = "", *, now: bool = False) -> None:
    user_id = user_id or current_user_id() or ""
    with _lock:
        if not user_id or (not now and time.monotonic() - _settled.get(user_id, -_EVERY_S) < _EVERY_S):
            return
        if len(_settled) > 10_000:
            _settled.clear()
        _settled[user_id] = time.monotonic()
    submit_background(settle, user_id, _label="settle_currency")
