"""His photo album as brain tools (`features/photo_album`): find photos and groups by what
they show, are called or what he told about them (`photos_find`), look at one to answer about
it (`photo_look`), keep photos he sent in the chat in his album (`photo_keep`), and put photos
that belong together in a group with their story (`photo_group_save`, `photo_group_delete`).
The album was the app's alone until 15 Dec 2026: a photo he added there never reached her, and
«شو في بسجل الصور» read a log kind nothing ever wrote. Offered in every chat and call.

A photo he sends in the chat is an attachment, kept thirty days (`features/attachments`); its
id is in his turn's text and in the conversation's memory (`said_with.user_content`), and
`photo_keep` copies it into the album, where it stays.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_key
from app.features import attachments as AT
from app.features import photo_album as PA
from app.features.storage_cap import StorageFull
from app.utils.time_awareness import parse_ts

_S = {"type": "string"}
_IDS = {"type": "array", "items": _S}
# Rows handed to the model in one answer.
MAX_PHOTOS = 30
# Shown when none has the words he said.
CLOSEST = 8

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "photos_find",
     "description": ("دوّري بألبوم صوره (الصور اللي ضافها بالتطبيق أو حفظتيها إلك): بالكلمات "
                     "(شو فيها، اسمها، وصفها) أو بألبوم، وبمجموعاته (رحلة، مكان، مناسبة، شخص، يوم، "
                     "مشروع) مع قصتها والناس فيها. بلا شي = آخر الصور ومجموعاته. «شو في عندي صور؟»، "
                     "«وين صورة البحر؟»، «شو صار بالمؤتمر؟»، «find my beach photos»."),
     "parameters": {"type": "object", "properties": {
         "query": {**_S, "description": "كلمات من اللي بالصورة أو اسمها أو من قصة مجموعة"},
         "album": {**_S, "description": "اسم ألبوم (اختياري)"},
         "group": {**_S, "description": "id مجموعة: صورها كلها"}}, "required": []}},
    {"name": "photo_look",
     "description": ("اتطلّعي على صورة من ألبومه بالـ id (من photos_find) عشان تجاوبي عنها: مين "
                     "فيها، شو مكتوب، شو لابس. «شو في بهالصورة؟»، «what's written in that photo?»."),
     "parameters": {"type": "object", "properties": {
         "id": _S,
         "question": {**_S, "description": "شو بدّك تعرفي من الصورة"}}, "required": ["id"]}},
    {"name": "photo_keep",
     "description": ("احفظي بألبومه صور بعتها بالشات (الـ id من «[صورة … id=…]» برسالته أو بالمحادثة)، "
                     "أو آخر صورة رسمتيها إنتي (بلا ids)، لما يطلب يحفظها أو يضيفها للألبوم. لصور بتنحكى عنها قصة مع بعض استعملي "
                     "photo_group_save بدالها. بتنحفظ فوراً."),
     "parameters": {"type": "object", "properties": {
         "attachment_ids": {**_IDS, "description": "ids الصور من الشات؛ بلاها: آخر صورة رسمتيها"},
         "name": {**_S, "description": "اسم للصورة (اختياري)"},
         "album": {**_S, "description": "بس إذا سمّى ألبوم بهالرسالة"}}, "required": []}},
    {"name": "photo_group_save",
     "description": ("اجمعي صور بتنتمي لبعض بمجموعة بألبومه مع القصة اللي حكاها: رحلة، مكان، "
                     "مناسبة، مؤتمر، شخص، مشروع، يوم، أي إشي بيسمّيه («هدول صور المؤتمر، كل وحدة "
                     "مع حدا»، «put these in our Amman trip»). صور الشات بـ attachment_ids (بتنحفظ "
                     "بالألبوم كمان)، وصور الألبوم بـ photo_ids. بلا id بتنعمل مجموعة جديدة؛ مع id "
                     "بتتعدّل (القصة، الناس، الصور). قبل ما تعملي جديدة دوّري بـ photos_find إذا في "
                     "وحدة إلها. الصورة ممكن تكون بأكتر من مجموعة. بتنحفظ فوراً."),
     "parameters": {"type": "object", "properties": {
         "id": {**_S, "description": "id المجموعة لتعديلها (فاضي = جديدة)"},
         "title": {**_S, "description": "اسمها («مؤتمر عمّان»)"},
         "kind": {**_S, "description": "نوعها بكلمة: رحلة، مكان، مناسبة، شخص، مشروع، يوم..."},
         "story": {**_S, "description": "القصة متل ما حكاها، بكلامه"},
         "people": {**_IDS, "description": "الناس اللي بالصور"},
         "place": _S, "date": {**_S, "description": "YYYY-MM-DD إذا معروف"},
         "photo_ids": {**_IDS, "description": "صور من الألبوم تنضاف"},
         "attachment_ids": {**_IDS, "description": "صور من الشات تنحفظ وتنضاف"},
         "remove_photo_ids": {**_IDS, "description": "صور تطلع من المجموعة (بتضل بالألبوم)"}},
         "required": []}},
    {"name": "photo_group_delete",
     "description": "شيلي مجموعة صور لما يطلب؛ الصور نفسها بتضل بالألبوم.",
     "parameters": {"type": "object", "properties": {"id": _S}, "required": ["id"]}},
    {"name": "photo_change",
     "description": ("غيّري صورة من ألبومه بالـ id (من photos_find): rename «سمّي صورة البحر رحلة دهب»، "
                     "move لألبوم تاني («حطّيها بألبوم السفر»، album فاضي = بلا ألبوم)، delete «امسحي "
                     "هالصورة» (بتستنى موافقته، ما بترجع). Rename, move or delete one photo."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["rename", "move", "delete"]},
         "id": _S,
         "name": {**_S, "description": "الاسم الجديد (rename)"},
         "album": {**_S, "description": "الألبوم الجديد (move)، فاضي = بلا ألبوم"}},
         "required": ["action", "id"]}},
]
NAMES = tuple(s["name"] for s in SCHEMAS)


def offered(user_id: str) -> bool:
    return bool(user_id) and PA.is_available()


def _date(doc: Dict[str, Any]) -> str:
    """The day it was added, on his clock; "" when it is not known."""
    at = parse_ts(doc.get("created_at"))
    return at.strftime("%Y-%m-%d") if at else ""


def photo_row(doc: Dict[str, Any]) -> Dict[str, Any]:
    """A photo as the model reads it."""
    return {"id": str(doc["_id"]), "name": doc.get("name") or "",
            "caption": doc.get("ai_caption") or doc.get("user_caption") or "",
            "albums": list(doc.get("albums") or []), "tags": list(doc.get("tags") or []),
            "date": _date(doc)}


def group_row(doc: Dict[str, Any], counts: Dict[str, Any]) -> Dict[str, Any]:
    """A group as the model reads it."""
    gid = str(doc["_id"])
    return {"id": gid, "title": doc.get("title") or "", "kind": doc.get("kind") or "",
            "story": doc.get("story") or "", "people": list(doc.get("people") or []),
            "place": doc.get("place") or "", "date": doc.get("date") or "",
            "photos": counts.get(gid, (0, None))[0]}


def _titles(rows: List[Dict[str, Any]], groups: Dict[str, str]) -> List[Dict[str, Any]]:
    """Each photo with the titles of its groups, which the model reads where an id says nothing."""
    return [{**r, "groups": [groups.get(g, g) for g in r.get("groups", [])]} for r in rows]


def photos_find(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    uid = ctx.user_id
    query = str(args.get("query") or "").strip() or None
    album = str(args.get("album") or "").strip() or None
    group = str(args.get("group") or "").strip() or None
    found = PA.find_photos(uid, query=query, tag=album, group=group, limit=MAX_PHOTOS)
    if not found and query and album is None and group is None:
        # A word of his may be an album's name, not something in the photo («صور العرس»).
        found = PA.find_photos(uid, tag=query, limit=MAX_PHOTOS)
    groups = [] if (album or group) else PA.find_groups(uid, query=query, limit=10)
    seen = {str(d["_id"]) for d in found}
    for g in groups[:3]:
        # A group his words name brings its photos, whatever they show.
        found += [d for d in PA.find_photos(uid, group=str(g["_id"]), limit=MAX_PHOTOS)
                  if str(d["_id"]) not in seen and not seen.add(str(d["_id"]))]
    counts = PA.group_counts(uid)
    titles = {str(g["_id"]): g.get("title") or "" for g in PA.find_groups(uid, limit=500)}
    def named(docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return _titles([{**photo_row(d), "groups": list(d.get("groups") or [])} for d in docs], titles)

    out = {"ok": True, "count": len(found[:MAX_PHOTOS]), "photos": named(found[:MAX_PHOTOS]),
           "groups": [group_row(g, counts) for g in groups]}
    if query and not found:
        near = PA.find_photos(uid, query=query, any_word=True, limit=CLOSEST) or PA.find_photos(uid, limit=CLOSEST)
        if near:
            out |= {"closest": named(near), "note": (
                "no photo has all his words; `closest` are his nearest or newest ones. If one is clearly what he "
                "means, use its id; else tell him what is there and ask which. Never ask him to send it again")}
    return out


def _kept(ctx: TurnCtx, attachment_ids: List[Any], *, name: str = "", album: str = "",
          group: str = "") -> List[str]:
    """His chat photos ``attachment_ids`` copied into the album (once each), their album ids."""
    out = []
    for aid in [str(a) for a in attachment_ids or []][:12]:
        doc = AT.get(aid)
        if not doc or doc.get("kind") != "image" or not doc.get("data"):
            continue
        data = bytes(doc["data"])
        saved = PA.save_photo(ctx.user_id, data, file_unique_id=f"attachment:{aid}",
                              name=name or None, user_caption=name or "",
                              albums=[album] if album else None, groups=[group] if group else None)
        if saved is None:
            continue
        if group:
            PA.group_photos(ctx.user_id, group, add=[saved["_id"]])
        if not saved.get("ai_caption"):
            PA.tag_in_background(saved["_id"], data)
        out.append(str(saved["_id"]))
    return out


def _full() -> Dict[str, Any]:
    return refused("his space for photos is full", reply=lang.say("storage_full"))


def photo_keep(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    ids = args.get("attachment_ids") or AT.last_drawn() or []
    album = str(args.get("album") or "").strip()
    said = f" {match_key(ctx.message)} "
    unnamed = bool(album and ctx.message and match_key(album) not in said)
    try:
        kept = _kept(ctx, ids if isinstance(ids, list) else [ids],
                     name=str(args.get("name") or "").strip(), album="" if unnamed else album)
    except StorageFull:
        return _full()
    if not kept:
        return refused("no photo of his chat with those ids (sent in the last 30 days)")
    out: Dict[str, Any] = {"ok": True, "kept": kept}
    if unnamed:
        out["note"] = "kept in no album: his message names none. If he did mean one, photo_change with move"
    return out


def _list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else ([value] if value else [])


def photo_group_save(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    uid = ctx.user_id
    gid = str(args.get("id") or "").strip()
    fields = {k: args[k] for k in (*PA.GROUP_TEXT, "people") if args.get(k) not in (None, "")}
    group = PA.save_group(uid, fields, group_id=gid or None)
    if group is None:
        return refused("no such group of his" if gid else "a new group needs a title")
    gid = str(group["_id"])
    try:
        added = _kept(ctx, _list(args.get("attachment_ids")), group=gid)
    except StorageFull:
        return _full()
    asked = _list(args.get("photo_ids"))
    there = [i for i in asked if PA.get_photo(uid, i) is not None]
    PA.group_photos(uid, gid, add=there,
                    remove=_list(args.get("remove_photo_ids")))
    if _list(args.get("attachment_ids")) and not added:
        return refused("the group is saved, but no chat photo with those ids was found",
                       group=group_row(group, PA.group_counts(uid)))
    if len(there) < len(asked):
        return refused("the group is saved, but some of those photo_ids are not in his album: find them with "
                       "photos_find", not_found=[i for i in asked if i not in there],
                       group=group_row(PA.get_group(uid, gid), PA.group_counts(uid)))
    return {"ok": True, "group": group_row(PA.get_group(uid, gid), PA.group_counts(uid)),
            "kept": added}


def photo_group_delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    group = PA.get_group(ctx.user_id, str(args.get("id") or ""))
    if group is not None and not ctx.confirmed:
        return needs_confirmation(lang.say("photo_group_held_delete", name=group.get("title") or "…"))
    if not PA.delete_group(ctx.user_id, str(args.get("id") or "")):
        return refused("no such group of his")
    return {"ok": True}


def photo_change(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """The viewer's rename, move and delete, from talk; a delete waits for his yes."""
    action = str(args.get("action") or "").strip()
    doc = PA.get_photo(ctx.user_id, args.get("id"))
    if doc is None:
        return refused("no such photo in his album: find it with photos_find first")
    if action == "rename":
        name = str(args.get("name") or "").strip()
        if not name:
            return refused("say the new name")
        return {"ok": True, **photo_row(PA.update_photo(ctx.user_id, doc["_id"], name=name))}
    if action == "move":
        album = str(args.get("album") or "").strip()
        return {"ok": True, **photo_row(PA.update_photo(ctx.user_id, doc["_id"],
                                                         albums=[album] if album else []))}
    if action != "delete":
        return refused(f"unknown action {action!r}")
    if not ctx.confirmed:
        return needs_confirmation(lang.say("photo_held_delete", name=doc.get("name") or "…"))
    if not PA.delete_photo(ctx.user_id, doc["_id"]):
        return refused("the photo was not deleted")
    return {"ok": True, "deleted": str(doc["_id"])}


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


HANDLERS = {"photo_change": photo_change, "photos_find": photos_find, "photo_look": photo_look, "photo_keep": photo_keep,
            "photo_group_save": photo_group_save, "photo_group_delete": photo_group_delete}
