"""His photo album as brain tools (`features/photo_album`): find photos by what they show or
are called (`photos_find`) and look at one to answer about it (`photo_look`). The album was
the app's alone until 15 Dec 2026: a photo he added there never reached her, and «شو في بسجل
الصور» read a log kind nothing ever wrote. Offered in every chat and call.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain.ctx import TurnCtx, refused
from app.features import photo_album as PA

_S = {"type": "string"}
# Rows handed to the model in one answer.
MAX_PHOTOS = 30

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "photos_find",
     "description": ("دوّري بألبوم صوره (الصور اللي ضافها بالتطبيق أو حفظتيها إلك): بالكلمات "
                     "(شو فيها، اسمها، وصفها) أو بألبوم. بلا شي = آخر الصور. «شو في عندي صور؟»، "
                     "«وين صورة البحر؟»، «find my beach photos»."),
     "parameters": {"type": "object", "properties": {
         "query": {**_S, "description": "كلمات من اللي بالصورة أو اسمها"},
         "album": {**_S, "description": "اسم ألبوم (اختياري)"}}, "required": []}},
    {"name": "photo_look",
     "description": ("اتطلّعي على صورة من ألبومه بالـ id (من photos_find) عشان تجاوبي عنها: مين "
                     "فيها، شو مكتوب، شو لابس. «شو في بهالصورة؟»، «what's written in that photo?»."),
     "parameters": {"type": "object", "properties": {
         "id": _S,
         "question": {**_S, "description": "شو بدّك تعرفي من الصورة"}}, "required": ["id"]}},
]
NAMES = tuple(s["name"] for s in SCHEMAS)


def offered(user_id: str) -> bool:
    return bool(user_id) and PA.is_available()


def _date(doc: Dict[str, Any]) -> str:
    at = doc.get("created_at")
    return (at.isoformat() if hasattr(at, "isoformat") else str(at or ""))[:10]


def photo_row(doc: Dict[str, Any]) -> Dict[str, Any]:
    """A photo as the model reads it."""
    return {"id": str(doc["_id"]), "name": doc.get("name") or "",
            "caption": doc.get("ai_caption") or doc.get("user_caption") or "",
            "albums": list(doc.get("albums") or []), "tags": list(doc.get("tags") or []),
            "date": _date(doc)}


def photos_find(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    query = str(args.get("query") or "").strip() or None
    album = str(args.get("album") or "").strip() or None
    found = PA.find_photos(ctx.user_id, query=query, tag=album, limit=MAX_PHOTOS)
    if not found and query and album is None:
        # A word of his may be an album's name, not something in the photo («صور العرس»).
        found = PA.find_photos(ctx.user_id, tag=query, limit=MAX_PHOTOS)
    return {"ok": True, "count": len(found), "photos": [photo_row(d) for d in found]}


def photo_look(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    doc = PA.get_photo(ctx.user_id, args.get("id"))
    if doc is None:
        return refused("no such photo in his album: find it with photos_find first")
    data = PA.photo_bytes(doc)
    if not data:
        return refused("the photo's file could not be read")
    seen = PA.look(data, str(args.get("question") or ""), ctx.user_id)
    if not seen:
        return refused("looking at the photo did not work")
    return {"ok": True, **photo_row(doc), "seen": seen}


HANDLERS = {"photos_find": photos_find, "photo_look": photo_look}
