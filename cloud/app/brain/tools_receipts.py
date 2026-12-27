"""`receipt_save`: a receipt he sent as a photo in the chat, recorded in his expenses.

`features/receipts` reads the photo; this decides what is done with it. A receipt that reads
whole is recorded at once, on its own day, and «undo» takes it back like any expense. One thing
unclear is asked about, that one alone, and his answer comes back as an argument with the same
photo, which is not read again. The same receipt a second time, and a bill that shows as unpaid,
wait for his yes. A photo that is no receipt is handed back for her to talk about.

His spending is one sum, in his own currency (`features/money`): asked for before the first expense,
then kept. A receipt that prints none is counted in it, and she says so; one in another keeps what
was printed beside its value that day.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from app.blocks import entries
from app.brain import budget, currency, lang
from app.brain import when as W
from app.brain.categorize import categorize_later
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_key
from app.features import attachments, money, receipts, users_store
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


def _positive(value: Any) -> Optional[float]:
    n = receipts.number(value)
    return n if n and n > 0 else None


def _needs(photos: List[Dict[str, Any]], what: str) -> Dict[str, Any]:
    # What was asked is kept, so his next line is read as its answer (`_his_words`).
    receipts.keep_said(photos, {**receipts.said(photos), "asked": what})
    return refused(f"nothing recorded: ask him only this, then call again with his answer ({what})",
                   needs=what, reply=lang.say(f"receipt_ask_{what}"))


def _day(at: Any) -> str:
    """A day on his clock as people say it: «٣١ كانون الأول», «31 Dec»; its year too when it is
    not a near one."""
    local = as_utc(at).astimezone(USER_TZ)
    shown = f"{lang.number(local.day)} {lang.MONTHS[lang.current()][local.month - 1]}"
    away = datetime.now(USER_TZ).date() - local.date()
    return f"{shown} {lang.number(local.year)}" if away.days > 180 else shown


# What he may say of a receipt himself; its numbers among them.
_HIS = ("total", "in_his_currency", "currency", "his_currency", "date", "shop", "category")
_HIS_NUMBERS = _HIS[:2]


def _his_words(args: Dict[str, Any], ctx: TurnCtx, asked: str) -> Dict[str, Any]:
    """The arguments that can be his. The model may hand over its own reading, a rate or a guess of
    its own beside his answer: a number, a day or a currency is taken only when his line says it,
    or when it is the one thing he was ``asked`` («مصري», «مية وعشرين»: the model's to read). A
    number he wrote decides even then."""
    words = ctx.message.strip()
    if ctx.with_image and not words:
        return {}
    written = receipts.written(words)
    out = {k: args[k] for k in _HIS if args.get(k) not in (None, "")}
    for key in _HIS_NUMBERS:
        if key in out and (written or key != asked) and receipts.number(out[key]) not in written:
            del out[key]
    if asked == "his_currency" and "currency" in out:
        out.setdefault("his_currency", out.pop("currency"))   # the one asked about, whatever its place
    for key in ("currency", "his_currency"):
        if key in out and key != asked and not currency.named(money.code(out[key]), words):
            del out[key]
    if "date" in out and asked != "date" and match_key(str(out["date"])) not in match_key(words):
        del out["date"]
    return out


def receipt_save(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    photos = _photos(args)
    if not photos:
        return refused("no photo of his chat with those ids (sent in the last 30 days)")
    try:
        seen = receipts.read(photos, ctx.user_id)
    except receipts.ReaderAway:
        return refused("the photo could not be looked at just now; nothing is wrong with it",
                       reply=lang.say("receipt_reader_away"))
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
    printed = money.code(args.get("currency")) or seen["currency"]
    if total is None:
        return _needs(photos, "total")
    if seen["kind"] == receipts.REFUND:
        return refused("a refund, not an expense", reply=lang.say("receipt_refund", amount=currency.said(total, printed)))
    # The one he chose; the first he names, here included, is his from now on.
    chosen = users_store.get_currency(ctx.user_id)
    mine = money.code(args.get("his_currency")) or chosen or money.code(args.get("currency"))
    if not mine:
        return _needs(photos, "his_currency")
    # Not printed and not told: his own, said in the reply. One printed but unreadable is asked about.
    assumed = not printed and "currency" not in seen["unclear"]
    if not printed and not assumed:
        return _needs(photos, "currency")
    said_day = W.parse_day(args["date"]) if args.get("date") else None
    if said_day is None and "date" in seen["unclear"]:
        return _needs(photos, "date")

    at = receipts.moment(said_day or (date.fromisoformat(seen["date"]) if seen["date"] else None), seen["time"])
    spent = _positive(args.get("in_his_currency"))
    if spent is not None and printed not in ("", mine):
        data = {"amount": spent, "currency": mine, "paid": total, "paid_currency": printed}
    else:
        data = money.valued(total, printed or mine, mine, money.day_of(at))

    shop = receipts.words(args.get("shop"), 60) or seen["shop"]
    named = [row for row in seen["lines"] if row["name"]]
    name = shop or lang.say("sep").join(row["name"] for row in named[:2]) or lang.say("receipt")
    marks = receipts.marks(photos, seen, seen["total"] or total)
    if not ctx.confirmed:
        before = next((e for e in entries.of_receipt(marks) if receipts.same(marks, e["data"]["receipt"])), None)
        if before is not None:
            return needs_confirmation(lang.say("receipt_again", shop=name, amount=currency.told(data),
                                               day=_day(before["at"])), destructive=False)
        if seen["kind"] == receipts.UNPAID:
            return needs_confirmation(lang.say("receipt_unpaid", shop=name, amount=currency.told(data)),
                                      destructive=False)
    return _record(ctx, name, data, seen, marks, at, str(args.get("category") or ""), assumed, mine,
                   dated=said_day is not None)


def _record(ctx: TurnCtx, name: str, data: Dict[str, Any], seen: Dict[str, Any], marks: List[str],
            at: datetime, category: str, assumed: bool, mine: str, dated: bool) -> Dict[str, Any]:
    category = category if category in receipts.CATEGORIES else seen["category"]
    data = {**data, "receipt": marks, **({"category": category} if category else {}),
            **{k: seen[k] for k in ("lines", "lines_rest", "tax", "discount") if seen.get(k)}}
    chosen = users_store.get_currency(ctx.user_id)
    if mine != chosen and not money.choose(ctx.user_id, mine):
        return refused("not saved")
    first = "" if chosen else mine
    eid = entries.add("expense", name, data, at=at, source=ctx.source)
    if not eid:
        return refused("not saved")
    bought = [row["name"] for row in seen["lines"] if row["name"]]
    categorize_later(eid, "expense", f"{name}: {', '.join(bought)}" if bought else name, data)
    more = currency.notes(data, first)
    if not seen["date"] and not dated:
        more.insert(0, lang.say("receipt_no_date"))
    if assumed:
        more.insert(0, lang.say("receipt_assumed", currency=currency.name(data["currency"])))
    reply = " ".join([lang.say("receipt_saved", amount=currency.told(data), shop=name, day=_day(at)), *more])
    tell = "Tell him the shop, the amount and its currency"
    if data.get("paid_currency"):
        tell += ", both amounts"
    if more:
        tell += ", and everything else the reply says"
    out = {"ok": True, "id": eid, "tell": tell, "shop": name, "lines": len(seen["lines"]), "category": category,
           "date_printed": bool(seen["date"]), "reply": f"{reply} {lang.say('undo_hint')}"}
    budget.after_expense(ctx, out)
    return out


HANDLERS = {"receipt_save": receipt_save}
