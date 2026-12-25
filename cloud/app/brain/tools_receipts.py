"""`receipt_save`: a receipt he sent as a photo in the chat, recorded in his expenses.

`features/receipts` reads the photo; this decides what is done with it. A receipt that reads
whole is recorded at once, on its own day, and «undo» takes it back like any expense. One thing
unclear is asked about, that one alone, and his answer comes back as an argument with the same
photo, which is not read again. The same receipt a second time, and a bill that shows as unpaid,
wait for his yes. A photo that is no receipt is handed back for her to talk about.

His spending is one sum (`entries.stats`), so every amount in it is in his own currency: the one he
chose (his settings, or by talk), else the one most of his receipts are in, else this first
receipt's. A receipt that prints none is counted in the one he chose, and she says so; one only
guessed never decides, he is asked. A receipt in another is asked about, in his money, and keeps what was printed beside it; no rate is ever guessed.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional

from app.blocks import entries
from app.brain import budget, lang
from app.brain import when as W
from app.brain.categorize import categorize_later
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_key
from app.features import attachments, receipts, users_store
from app.utils.time import USER_TZ, as_utc

_S = {"type": "string"}
_N = {"type": "number"}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "receipt_save",
     "description": ("سجّلي بمصاريفه فاتورة أو وصل شراء بعت صورته بالشات (الـ id من «[صورة … id=…]»). لما "
                     "يبعت صورة فاتورة ناديها فوراً حتى لو بلا كلام؛ مش لصورة عادية، ولا لو بس بيسأل عن "
                     "اللي مكتوب فيها. الأداة بتقرا المحل والتاريخ والمجموع والعملة لحالها: ما تبعتي إنتِ أي "
                     "رقم من الصورة، ولا remember معها. إذا رجعت needs اسأليه هالإشي بس، وناديها كمان مرة "
                     "بنفس الـ id مع جوابه. Record a photographed receipt as an expense; the other fields are "
                     "only what he says himself."),
     "parameters": {"type": "object", "properties": {
         "attachment_ids": {"type": "array", "items": _S, "description": (
             "صورة الفاتورة؛ أكتر من وحدة بس لو كلهم أجزاء من نفس الفاتورة. كل فاتورة لحالها بنداء")},
         "total": {**_N, "description": "المجموع، بس لو هو حكاه"},
         "currency": {**_S, "description": "عملة الفاتورة ISO، بس لو هو حكاها (ILS, EGP, USD...)"},
         "in_his_currency": {**_N, "description": (
             "قديش طلعت بعملته هو، من كلامه، لفاتورة بعملة تانية؛ ما تحسبيها إنتِ")},
         "his_currency": {**_S, "description": "ISO، بس لو حكى إن مصاريفه كلها بهالعملة"},
         "date": {**_S, "description": "يوم الشراء بكلامه أو YYYY-MM-DD، بس لو هو حكاه"},
         "shop": {**_S, "description": "اسم المحل، بس لو هو حكاه"},
         "category": {"type": "string", "enum": list(receipts.CATEGORIES),
                      "description": "بس لو هو حدّد التصنيف"}},
         "required": ["attachment_ids"]}},
]


def _photos(args: Dict[str, Any]) -> List[Dict[str, Any]]:
    ids = args.get("attachment_ids")
    ids = ids if isinstance(ids, list) else [ids]
    return [p for p in attachments.for_message(list(dict.fromkeys(str(i) for i in ids if i)))
            if p.get("kind") == "image" and p.get("data")]


def _code(value: Any) -> str:
    code = str(value or "").strip().upper()
    return code if re.fullmatch(r"[A-Z]{3}", code) else ""


def _positive(value: Any) -> Optional[float]:
    n = receipts.number(value)
    return n if n and n > 0 else None


def _money(amount: float, code: str) -> str:
    """«١٢٠٫٥ شيكل», "120.5 shekels"."""
    said = lang.number(f"{amount:,.3f}".rstrip("0").rstrip("."))
    return f"{said} {_currency(code)}" if code else said


def _currency(code: str) -> str:
    phrase = f"currency_{code}"
    return lang.say(phrase) if phrase in lang.PHRASES else code


def _needs(photos: List[Dict[str, Any]], what: str, **slots: Any) -> Dict[str, Any]:
    # What was asked is kept, so his next line is read as its answer (`_his_words`).
    receipts.keep_said(photos, {**receipts.said(photos), "asked": what})
    return refused(f"nothing recorded: ask him only this, then call again with his answer ({what})",
                   needs=what, reply=lang.say(f"receipt_ask_{'mine' if what == 'in_his_currency' else what}",
                                              **slots))


def _day(at: Any) -> str:
    """A day on his clock as people say it: «٣١ كانون الأول», «31 Dec»."""
    local = as_utc(at).astimezone(USER_TZ)
    return f"{lang.number(local.day)} {lang.MONTHS[lang.current()][local.month - 1]}"


# What he may say of a receipt himself; its numbers among them.
_HIS = ("total", "in_his_currency", "currency", "his_currency", "date", "shop", "category")
_HIS_NUMBERS = _HIS[:2]


def _names_currency(code: str, words: str) -> bool:
    """Whether his line names this currency, by its code or as people call it."""
    phrase = lang.PHRASES.get(f"currency_{code}", {})
    # The word that names it, without its ending: «بالشيكل», "20 dollars".
    called = [match_key(said).split()[0 if language == lang.AR else -1] for language, said in phrase.items()]
    line = match_key(words)
    return code.lower() in line.split() or any(c.rstrip("s") in line for c in called)


def _his_words(args: Dict[str, Any], ctx: TurnCtx, asked: str) -> Dict[str, Any]:
    """The arguments that can be his. The model may hand over its own reading, a rate or a guess of
    its own beside his answer: a number, a day or a currency is taken only when his line says it,
    or when it is the one thing he was ``asked`` («مصري», «مية وعشرين»: the model's to read). A
    number he wrote decides even then."""
    words = ctx.message.strip()
    if ctx.with_image and not words:
        return {}
    written = {n for part in re.findall(r"[\d٠-٩][\d٠-٩.,٫٬]*", words) for n in receipts.amounts(part)}
    out = {k: args[k] for k in _HIS if args.get(k) not in (None, "")}
    for key in _HIS_NUMBERS:
        if key in out and (written or key != asked) and receipts.number(out[key]) not in written:
            del out[key]
    for key in ("currency", "his_currency"):
        if key in out and key != asked and not _names_currency(_code(out[key]), words):
            del out[key]
    if "date" in out and asked != "date" and match_key(str(out["date"])) not in match_key(words):
        del out["date"]
    return out


def receipt_save(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    photos = _photos(args)
    if not photos:
        return refused("no photo of his chat with those ids (sent in the last 30 days)")
    seen = receipts.read(photos, ctx.user_id)
    if seen is None:
        return refused("the receipt could not be read", reply=lang.say("receipt_unread"))
    if seen["kind"] == receipts.OTHER:
        return refused("not a receipt: nothing recorded. Answer him about the photo as you would any photo")

    # A yes runs what the question said, never the held call's own arguments, some of them dropped.
    so_far = receipts.said(photos)
    asked = str(so_far.pop("asked", ""))
    args = {**so_far, **({} if ctx.confirmed else _his_words(args, ctx, "" if ctx.with_image else asked))}
    receipts.keep_said(photos, args)
    total = _positive(args.get("total")) or seen["total"]
    currency = _code(args.get("currency")) or seen["currency"]
    if total is None:
        return _needs(photos, "total")
    if seen["kind"] == receipts.REFUND:
        return refused("a refund, not an expense", reply=lang.say("receipt_refund", amount=_money(total, currency)))
    chosen = _code(args.get("his_currency")) or users_store.get_currency(ctx.user_id)
    # Not printed and not told: the one he chose himself, said in the reply. One printed but
    # unreadable is asked about.
    assumed = not currency and bool(chosen) and "currency" not in seen["unclear"]
    if assumed:
        currency = chosen
    if not currency:
        return _needs(photos, "currency")
    mine = chosen or entries.usual_currency()
    said_day = W.parse_day(args["date"]) if args.get("date") else None
    if said_day is None and "date" in seen["unclear"]:
        return _needs(photos, "date")

    if args.get("his_currency"):
        users_store.set_currency(ctx.user_id, chosen)
    data: Dict[str, Any] = {"amount": total, "currency": currency}
    if currency and mine and currency != mine:
        spent = _positive(args.get("in_his_currency"))
        if spent is None:
            return _needs(photos, "in_his_currency", paid=_money(total, currency), mine=_currency(mine))
        data = {"amount": spent, "currency": mine, "paid": total, "paid_currency": currency}

    shop = receipts.words(args.get("shop"), 60) or seen["shop"]
    named = [row for row in seen["lines"] if row["name"]]
    name = shop or lang.say("sep").join(row["name"] for row in named[:2]) or lang.say("receipt")
    marks = receipts.marks(photos, seen, seen["total"] or total)
    if not ctx.confirmed:
        before = next((e for e in entries.of_receipt(marks) if receipts.same(marks, e["data"]["receipt"])), None)
        if before is not None:
            return needs_confirmation(lang.say("receipt_again", shop=name, amount=_money(data["amount"], data["currency"]),
                                               day=_day(before["at"])), destructive=False)
        if seen["kind"] == receipts.UNPAID:
            return needs_confirmation(lang.say("receipt_unpaid", shop=name, amount=_money(data["amount"], data["currency"])),
                                      destructive=False)
    return _record(ctx, name, data, seen, marks, said_day, str(args.get("category") or ""), assumed)


def _record(ctx: TurnCtx, name: str, data: Dict[str, Any], seen: Dict[str, Any], marks: List[str],
            said_day: Optional[date], category: str, assumed: bool) -> Dict[str, Any]:
    category = category if category in receipts.CATEGORIES else seen["category"]
    data = {**data, "receipt": marks, **({"category": category} if category else {}),
            **{k: seen[k] for k in ("lines", "lines_rest", "tax", "discount") if seen.get(k)}}
    at = receipts.moment(said_day or (date.fromisoformat(seen["date"]) if seen["date"] else None), seen["time"])
    eid = entries.add("expense", name, data, at=at, source=ctx.source)
    if not eid:
        return refused("not saved")
    bought = [row["name"] for row in seen["lines"] if row["name"]]
    categorize_later(eid, "expense", f"{name}: {', '.join(bought)}" if bought else name, data)
    amount = _money(data["amount"], data["currency"])
    slots = {"amount": amount, "shop": name, "day": _day(at)}
    if "paid" in data:
        reply = lang.say("receipt_saved_paid", paid=_money(data["paid"], data["paid_currency"]), **slots)
    else:
        reply = lang.say("receipt_saved", **slots)
    if assumed:
        reply = f"{reply} {lang.say('receipt_assumed', currency=_currency(data['currency']))}"
    out = {"ok": True, "id": eid, "tell": "اذكريله المحل والمبلغ وعملته" + ("، وإنها مش مكتوبة على الفاتورة فحسبتيها بعملته الدائمة" if assumed else ""), "shop": name, "lines": len(seen["lines"]), "category": category,
           "date_printed": bool(seen["date"]), "reply": f"{reply} {lang.say('undo_hint')}"}
    budget.after_expense(ctx, out)
    return out


HANDLERS = {"receipt_save": receipt_save}
