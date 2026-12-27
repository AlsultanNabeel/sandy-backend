"""`pdf_make`: a tidy PDF he can send, an offer, an invoice, a letter or one of his tables.

The words are hers to write from what he said. The numbers are not: a table of his is read from the
table itself, and an offer's lines are multiplied and added here (`_items`), never by the model.
`features/pdf_file` draws it, and it goes out under the reply as his table's CSV does.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import attachments, pdf_file
from app.utils.nlp_normalizer import LATIN_DIGITS

_S = {"type": "string"}
_N = {"type": "number"}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "pdf_make",
     "description": (
         "اعملي ملف بي دي إف مرتب بيوصله تحت ردّك: عرض سعر، فاتورة، رسالة، تقرير، أو جدول من جداوله («اعمليلي "
         "ملف بي دي إف فيه جدول العروض»، «حوّليه لبي دي إف»). جدول من جداوله → table باسمه وبس، وما تكتبي "
         "صفوفه إنتِ. بنود بأسعار → items، والأداة بتضرب وبتجمع: ما تكتبي مجموع. الكلام اللي قبل الجدول text واللي "
         "بعده closing. الملف باسمه هو وبيروح لغيره: رسمي ومرتب، بلا إيموجي ولا كلام منك، وبلا معلومة ما حكاها "
         "(ناقص اسم أو سعر؟ اسأليه). Make a PDF to send: an offer, an invoice, a letter, one of his tables."),
     "parameters": {"type": "object", "properties": {
         "title": {**_S, "description": "العنوان بأول الصفحة، وهو اسم الملف"},
         "text": {**_S, "description": "الكلام: فقرات، «# عنوان»، «- نقطة»، **bold**"},
         "table": {**_S, "description": "اسم جدول من جداوله أو الـ id"},
         "where": {"type": "array", "description": "بس صفوف معيّنة من table", "items": {
             "type": "object", "properties": {
                 "field": _S, "op": {**_S, "description": "eq ne lt lte gt gte contains"}, "value": _S},
             "required": ["field", "op"]}},
         "items": {"type": "array", "description": "بنود العرض أو الفاتورة؛ خصم = بند بسعر سالب", "items": {
             "type": "object", "properties": {"name": _S, "qty": {**_N, "description": "افتراضي ١"}, "price": {
                 **_N, "description": "سعر الوحدة"}}, "required": ["name", "price"]}},
         "currency": {**_S, "description": "عملة items بكلامه («دولار»، «شيكل»، USD)"},
         "closing": {**_S, "description": "بعد الجدول: شروط، مدة العرض، توقيعه"}},
         "required": ["title"]}},
]


def _said(value: Any, unit: str = "") -> str:
    """A cell as it is read: a number whole when it is, its thousands apart, its unit beside it."""
    if value is None or value == "":
        return ""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return str(value)
    n = f"{Decimal(str(value)):,f}"
    n = n.rstrip("0").rstrip(".") if "." in n else n
    return f"{n} {unit}".strip()


def _table(ref: Any, where: Any, user_id: str) -> Tuple[Dict[str, Any], pdf_file.Grid]:
    from app.blocks import table_query, tables
    from app.blocks.table_fields import TableError
    from app.brain import tools_tables

    if not tools_tables.offered(user_id):
        raise TableError("not_on")
    t = tables.find(ref)
    fields = t.get("fields") or []
    rows = table_query.select(t, {"where": where or []})["rows"]
    return t, pdf_file.Grid([f["name"] for f in fields],
                            [[_said(r["values"].get(f["id"]), f.get("unit") or "") for f in fields] for r in rows])


class _BadLine(ValueError):
    """An offer's line whose quantity or price is no number."""


def _number(value: Any, name: str) -> Decimal:
    try:
        n = Decimal(str(value).translate(LATIN_DIGITS).replace(",", "").strip())
    except InvalidOperation as exc:
        raise _BadLine(name) from exc
    if not n.is_finite():
        raise _BadLine(name)
    return n


def _items(lines: List[Dict[str, Any]], currency: str) -> Tuple[pdf_file.Grid, Tuple[str, str]]:
    """The lines of an offer or an invoice with each one's sum, and the sum of them all."""
    rows, total = [], Decimal(0)
    for line in lines:
        name = str(line.get("name") or "").strip()
        qty = _number(1 if line.get("qty") is None else line["qty"], name)
        price = _number(line.get("price"), name)
        total += qty * price
        rows.append([name, _said(qty), _said(price, currency), _said(qty * price, currency)])
    head = [lang.say(k) for k in ("pdf_item", "pdf_qty", "pdf_price", "pdf_sum")]
    return pdf_file.Grid(head, rows), (lang.say("pdf_sum"), _said(total, currency))


def _plain(title: str, text: str, grid: Optional[pdf_file.Grid], total: Optional[Tuple[str, str]],
           closing: str) -> str:
    """The file's words, for a later message that asks about it (`attachments.save`)."""
    rows = [" | ".join(r) for r in ([grid.head, *grid.rows] if grid else [])]
    return "\n".join(t for t in (title, text, *rows, ": ".join(total) if total else "", closing) if t)


def pdf_make(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.blocks.table_fields import TableError

    if ctx.source == "voice":
        return refused("no file on a call", reply=lang.say("pdf_voice"))
    title, text, closing = (str(args.get(k) or "").strip() for k in ("title", "text", "closing"))
    lines = [i for i in args.get("items") or [] if isinstance(i, dict)]
    grid, total = None, None
    try:
        if args.get("table"):
            t, grid = _table(args["table"], args.get("where"), ctx.user_id)
            title = title or t["name"]
        elif lines:
            # «البند، السعر» are printed in the file's own language, not the chat's.
            words = " ".join([title, text, closing, *(str(i.get("name") or "") for i in lines)])
            with lang.using(lang.AR if pdf_file.reads_right_to_left(words) else lang.EN):
                grid, total = _items(lines, str(args.get("currency") or "").strip())
    except TableError as exc:
        return refused(exc.code, refused=exc.kind, reply=exc.message())
    except _BadLine as exc:
        return refused("a quantity or a price is no number", reply=lang.say("pdf_bad_line", name=str(exc)))
    if not title or not (text or closing or grid):
        return refused("nothing to write", reply=lang.say("pdf_empty"))
    try:
        data = pdf_file.make(title, text, grid, total=total, closing=closing)
    except pdf_file.CannotWrite as exc:
        return refused(f"not made: {exc.why}", reply=lang.say(f"pdf_{exc.why}", letters=" ".join(exc.letters)))
    try:
        item = attachments.save(data, f"{title}.pdf", attachments.PDF, source="export",
                                text=_plain(title, text, grid, total, closing))
    except attachments.AttachmentError:
        return refused("not saved", reply=lang.say("pdf_failed", name=title))
    ctx.artifacts.setdefault("files", []).append(item)
    return {"ok": True, "file": item["id"], "name": item["name"], "rows": len(grid.rows) if grid else 0,
            **({"total": total[1]} if total else {}), "reply": lang.say("pdf_ready", name=title)}


HANDLERS = {"pdf_make": pdf_make}
