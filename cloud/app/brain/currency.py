"""Currencies in his words, and the one his spending is in (`features/money`): asked for before the
first expense is saved, kept until he changes it."""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Mapping, Optional, Tuple

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.matching import match_key
from app.features import money, users_store

# What people call them, as they start: «بالشيكل», «شواكل», "20 bucks". One not here is taken as the
# model read it.
CALLED: Dict[str, Tuple[str, ...]] = {
    "ILS": ("شيكل", "شيقل", "شواكل", "شواقل", "شيكلات", "shekel", "nis"),
    "EGP": ("جنيه", "مصري", "egyptian", "pound"),
    "JOD": ("دينار", "دنانير", "اردني", "jordanian", "dinar", "jd"),
    "USD": ("دولار", "dollar", "buck"),
    "EUR": ("يورو", "euro"),
    "GBP": ("باوند", "استرليني", "جنيه", "pound", "sterling", "quid"),
    "SAR": ("ريال", "سعودي", "saudi", "riyal"),
    "QAR": ("ريال", "قطري", "qatari", "riyal"),
    "AED": ("درهم", "دراهم", "اماراتي", "dirham"),
    "KWD": ("دينار", "دنانير", "كويتي", "kuwaiti", "dinar"),
    "TRY": ("ليره", "ليرات", "تركي", "turkish", "lira"),
}
_ANSWER_S = 600.0
_asked: Dict[str, float] = {}   # user -> when he was asked for his currency
_SIGNS = {"ILS": "₪", "USD": "$", "EUR": "€", "GBP": "£", "TRY": "₺"}


def named(code: str, words: str) -> bool:
    """Whether his line names this currency, by its code, its sign or as people call it."""
    line = match_key(words).split()
    if code.lower() in line or _SIGNS.get(code, code) in words or code not in CALLED:
        return True
    starts = tuple(match_key(c) for c in CALLED[code])
    # With «ب», «ال» and the like before it.
    return any(re.sub(r"^(?:[وفبل]?ال|[وفبلك])", "", w).startswith(starts) or w.startswith(starts) for w in line)


def his(user_id: str, code: str, words: str) -> bool:
    """Whether the currency the model gives is his word: his line names it, or it is his answer to
    `ask` («شيكيل», misspelt or misheard: the model's to read)."""
    asked = time.monotonic() - _asked.get(user_id, -_ANSWER_S) < _ANSWER_S
    return named(code, words) or (asked and not re.search(r"\d", words))


def name(code: str) -> str:
    phrase = f"currency_{code}"
    return lang.say(phrase) if phrase in lang.PHRASES else code


def said(amount: float, code: str) -> str:
    """«١٢٠٫٥ شيكل», "120.5 shekels"."""
    text = lang.number(f"{amount:,.3f}".rstrip("0").rstrip("."))
    return f"{text} {name(code)}" if code else text


def told(data: Mapping[str, Any]) -> str:
    """An expense's money as she says it: «٧٢ شيكل (دفعت ٢٠ دولار)»; what he paid when its value
    is not known yet."""
    if data.get("paid_currency"):
        given = said(data["paid"], data["paid_currency"])
        if data.get("amount") is None:
            return given
        return lang.say("money_both", amount=said(data["amount"], data["currency"]), paid=given)
    return said(data["amount"], data.get("currency") or "")


def ask(user_id: str) -> Dict[str, Any]:
    """Nothing is saved before his currency is known."""
    if len(_asked) > 10_000:
        _asked.clear()
    _asked[user_id] = time.monotonic()
    return refused("nothing saved: ask him only this, then call again with the same expense and his answer",
                   needs="his_currency", reply=lang.say("money_ask_mine"))


def notes(data: Mapping[str, Any], first: str = "") -> List[str]:
    """What she must add once an expense is saved: his currency kept for the first time, a value
    that waits for a rate."""
    out = []
    if first:
        out.append(lang.say("money_kept", currency=name(first)))
    if data.get("paid_currency") and data.get("amount") is None:
        out.append(lang.say("money_waits"))
    return out


def tell(out: Dict[str, Any], data: Mapping[str, Any], first: str, line: str) -> None:
    """The money of an expense just saved or corrected, on the tool's answer: in both currencies
    when there are two. ``line`` is the reply, with `{money}` in it."""
    if "currency" not in data and "paid_currency" not in data:
        return
    more = notes(data, first)
    out["money"] = told(data)
    out["reply"] = " ".join([line.replace("{money}", out["money"]), *more])
    if more or "paid_currency" in data:
        out["tell"] = "tell him everything the reply says, both amounts when there are two"


def _named(value: Any, ctx: TurnCtx) -> str:
    """The currency the model took from his line, only when his line names it: never its guess."""
    code = money.code(value)
    return code if code and his(ctx.user_id, code, ctx.message or ctx.heard) else ""


def priced(data: Dict[str, Any], ctx: TurnCtx) -> Tuple[Optional[Dict[str, Any]], str]:
    """(a new expense's data with its money worked out, his currency when this kept it for the first
    time). None when his own is not known and must be asked for."""
    amount, code = money.number(data.get("amount")), _named(data.get("currency"), ctx)
    rest = {k: v for k, v in data.items() if k not in money.FIELDS}
    if amount is None:
        return rest, ""
    mine = users_store.get_currency(ctx.user_id)
    first = "" if mine else code
    if first and not money.choose(ctx.user_id, first):
        return None, ""
    mine = mine or code
    return ({**rest, **money.valued(amount, code or mine, mine, money.day_of())} if mine else None), first


def corrected(row: Dict[str, Any], said: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """An expense's money fields after his correction («لا ثلاثين», «بالدولار مش شيكل»); {} when it
    is about something else. A number alone is of what he paid, in the currency he paid it."""
    data, amount = row.get("data") or {}, money.number(said.get("amount"))
    code = _named(said.get("currency"), ctx)
    if amount is None and not code:
        return {}
    was, paid_in = money.paid(data)
    mine = users_store.get_currency(ctx.user_id)
    if amount is not None and code and code == mine and data.get("paid_currency") not in (None, "", mine):
        # «طلعت عليّ ٧٥ شيكل»: his own word for its value; what he paid stays.
        return {"amount": amount, "currency": mine, "paid": data["paid"], "paid_currency": data["paid_currency"]}
    amount, code = was if amount is None else amount, code or paid_in
    if amount is None:
        return {}
    if not code:
        return {"amount": amount}   # from before a currency was asked for
    return money.valued(amount, code, mine or code, money.day_of(row.get("at")))
