"""ألبوم الصور: البايتات في GridFS (sandy_photo_files) والميتاداتا في sandy_photos.

وصف ووسوم ذكية عبر Vision؛ الاسترجاع بالاسم أو الوسم أو الوصف.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from bson import ObjectId
from gridfs.errors import GridFSError
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.brain import lang
from app.brain.when import local_text
from app.db import configure, get_db
from app.features import storage_cap
from app.utils.one_at_a_time import in_turn
from app.utils.tenant_db import ScopedCollection, scoped_for
from app.utils.text_query import each_word

logger = logging.getLogger(__name__)

_META = "sandy_photos"
_FILES_COLLECTION = "sandy_photo_files"
# Photos that belong together (a trip, a place, an event, a person, a project, a day, anything
# he names), with what he told about them. A photo lists its groups' ids in `groups` and may
# be in several. {_id, chat_id, title, kind, story, people[], place, date, created_at, updated_at}
_GROUPS = "sandy_photo_groups"
# The fields of a group he or Sandy may set, and the text ones a search reads.
GROUP_TEXT = ("title", "kind", "story", "place", "date")

_gridfs = None


def init_photo_album(mongo_db) -> None:
    global _gridfs
    configure(mongo_db)
    if mongo_db is None:
        return
    try:
        from gridfs import GridFS
        _gridfs = GridFS(mongo_db, collection=_FILES_COLLECTION)
        mongo_db[_META].create_index([("chat_id", 1), ("created_at", -1)], background=True)
        mongo_db[_META].create_index([("chat_id", 1), ("file_unique_id", 1)], background=True)
        mongo_db[_META].create_index([("chat_id", 1), ("groups", 1)], background=True)
        mongo_db[_GROUPS].create_index([("chat_id", 1), ("updated_at", -1)], background=True)
        logger.info("[photo_album] ready")
    except Exception as e:  # noqa: BLE001
        logger.warning("[photo_album] init failed: %s", e)
        _gridfs = None


def is_available() -> bool:
    return get_db() is not None and _gridfs is not None


def _photos(chat_id: Any) -> ScopedCollection:
    """His photos' rows, no one else's."""
    return scoped_for(get_db(), chat_id, _META, field="chat_id")


def _groups(chat_id: Any) -> ScopedCollection:
    return scoped_for(get_db(), chat_id, _GROUPS, field="chat_id")


def by_file_id(chat_id: Any, file_unique_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """His photo saved under this file's id, or None."""
    if not file_unique_id or not is_available():
        return None
    return _photos(chat_id).find_one({"file_unique_id": file_unique_id})


def save_photo(
    chat_id: Any,
    image_bytes: bytes,
    *,
    file_unique_id: Optional[str] = None,
    name: Optional[str] = None,
    user_caption: Optional[str] = None,
    albums: Optional[List[str]] = None,
    groups: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """يخزّن صورة؛ بيرجّع الموجودة لو نفس file_unique_id، أو None لو فشل. Raises
    `storage_cap.StorageFull` when his share of the database is used up.

    ``albums`` are the albums he chose. They are tags from the first moment, so the photo is
    in its album as soon as it is saved, not once the background tagging has run."""
    if not is_available() or not image_bytes:
        return None
    cid = str(chat_id)

    existing = by_file_id(cid, file_unique_id)
    if existing:
        return existing

    storage_cap.check(get_db(), cid, len(image_bytes))
    try:
        # His id on the file itself too: its row lost, erasing the account still finds it.
        grid_id = _gridfs.put(image_bytes, filename=f"{cid}_{file_unique_id or 'photo'}",
                              metadata={"user_id": cid})
    except Exception as e:  # noqa: BLE001
        logger.warning("[photo_album] gridfs put failed: %s", e)
        return None

    caption = (user_caption or "").strip()
    chosen = _clean(albums or [])
    doc = {
        "chat_id": cid,
        "name": (name or "").strip() or _default_name(caption),
        "grid_id": grid_id,
        "file_unique_id": file_unique_id,
        "user_caption": caption,
        "ai_caption": "",
        "albums": chosen,
        "tags": list(chosen),
        "groups": [g for g in _clean(groups or []) if get_group(cid, g)],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if file_unique_id:
        # One row for one file's id, however many times it comes at once.
        doc["_id"] = ObjectId(hashlib.sha256(f"{cid}:{file_unique_id}".encode()).hexdigest()[:24])
    try:
        doc["_id"] = _photos(cid).insert_one(doc).inserted_id
    except DuplicateKeyError:
        _delete_file(grid_id)
        return by_file_id(cid, file_unique_id)
    except PyMongoError:
        _delete_file(grid_id)   # with no row nobody would see it or delete it
        raise
    return doc


def _delete_file(grid_id: Any) -> bool:
    """A photo's bytes gone; False when they may still be there."""
    try:
        _gridfs.delete(grid_id)
        return True
    except (GridFSError, PyMongoError, OSError) as exc:
        logger.warning("[photo_album] a photo's file was not deleted: %s", exc)
        return False


def _default_name(caption: str) -> str:
    if caption:
        return caption[:40]
    return lang.say("photo_title", when=local_text(datetime.now(timezone.utc)))


def _clean(names: List[str]) -> List[str]:
    """Names trimmed, empty ones dropped, each once, in order."""
    return list(dict.fromkeys(str(n).strip() for n in names if n and str(n).strip()))


def set_ai_metadata(chat_id: Any, photo_id: Any, caption: str, tags: List[str]) -> None:
    """يحدّث الوصف + الوسوم الذكية (ممكن من الخلفية).

    The albums he chose stay first among the tags: the model's tags are added after them,
    never in their place (they replaced them, and a photo left its album once tagged)."""
    if not is_available():
        return
    update: Dict[str, Any] = {}
    if caption:
        update["ai_caption"] = caption.strip()
    if tags:
        doc = _photos(chat_id).find_one({"_id": photo_id}, {"albums": 1}) or {}
        update["tags"] = _clean(list(doc.get("albums") or []) + list(tags))[:12]
    if not update:
        return
    try:
        _photos(chat_id).update_one({"_id": photo_id}, {"$set": update})
    except Exception as e:  # noqa: BLE001
        logger.debug("[photo_album] set_ai_metadata failed: %s", e)


def generate_tags(image_bytes: bytes, user_id: str) -> Tuple[str, List[str]]:
    """Vision → (وصف قصير بالعربي، قائمة وسوم). يرجّع ("", []) لو فشل."""
    if not image_bytes:
        return "", []
    import base64

    from app.brain import background

    try:
        b64 = base64.b64encode(image_bytes).decode("utf-8")
        data_url = f"data:image/jpeg;base64,{b64}"
        prompt = (
            "حلّلي الصورة وأرجعي JSON فقط بهذا الشكل بدون أي نص إضافي:\n"
            '{"caption": "وصف قصير بالعربية بجملة واحدة", '
            '"tags": ["وسم1", "وسم2", "..."]}\n'
            "الوسوم كلمات مفتاحية عربية مفردة (أشخاص، مكان، مناسبة، ألوان، أشياء بارزة) — من 3 لـ 8 وسوم."
        )
        response = background.call("photo_tags", [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }], priority=background.BACKGROUND, user_id=user_id, temperature=0.4,
            max_tokens=300)
        raw = (response.choices[0].message.content or "").strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        data = json.loads(raw)
        caption = str(data.get("caption", "")).strip()
        tags = [str(t).strip() for t in (data.get("tags") or []) if str(t).strip()]
        return caption, tags
    except Exception as e:  # noqa: BLE001
        logger.info("[photo_album] generate_tags failed (no tags saved): %s", e)
        return "", []


# The short side a photo is named at.
TAG_SIDE = 768


def tag_in_background(photo_id: Any, image_bytes: bytes) -> None:
    """Caption + tag the photo off the request path (the chosen album is already a tag)."""
    from app.utils.user_profiles import current_user_id

    uid = current_user_id()
    # Made before it waits its turn: an album sent at once would hold every photo whole.
    image_bytes = smaller(image_bytes, TAG_SIDE)

    def _bg():
        try:
            caption, tags = generate_tags(image_bytes, uid)
            if not (caption or tags):
                # One more try: with no caption the photo is found by no word he would say.
                caption, tags = generate_tags(image_bytes, uid)
            if caption or tags:
                set_ai_metadata(uid, photo_id, caption, tags)
            else:
                logger.warning("[photo_album] photo %s kept with no caption or tags", photo_id)
        except Exception:  # noqa: BLE001 — a background thread
            logger.exception("[photo_album] background tagging failed")

    from app.utils.thread_pool import submit_background
    submit_background(_bg, _label="photo-tags")


# What a photo is searched by, and the words that only say it is a photo.
_PHOTO_TEXT = ("name", "user_caption", "ai_caption", "tags")
_PHOTO_WORDS = ("صورة", "صور", "صورتي", "ألبوم", "اللي", "فيها", "عن", "من", "في", "على", "هاي", "هديك", "تبعت", "تاع",
                "photo", "photos", "picture", "pictures", "image", "album", "the", "of", "my", "with", "in")


def find_photos(
    chat_id: Any,
    query: Optional[str] = None,
    tag: Optional[str] = None,
    limit: int = 20,
    before: Optional[Tuple[str, str]] = None,
    group: Optional[str] = None,
    any_word: bool = False,
) -> List[Dict[str, Any]]:
    """يرجّع ميتاداتا الصور المطابقة (الأحدث أولاً). بدون query/tag → كل الصور.

    Every word of ``query`` is in the photo's words, however it is spelled; with ``any_word`` one
    is enough. A page: ``before`` is the last photo of the page before, as ``(created_at, id)``."""
    if not is_available():
        return []
    clauses: List[Dict[str, Any]] = []
    if tag:
        clauses.append({"tags": tag.strip()})
    if group:
        clauses.append({"groups": str(group)})
    if query and query.strip():
        words = each_word(_PHOTO_TEXT, query, unsaid=_PHOTO_WORDS)
        clauses += [{"$or": words}] if any_word and words else words
    if before is not None:
        # `save_photo` keeps `created_at` as ISO text in UTC (text order is time order), an
        # older photo may have a datetime: the cursor's time is tried as both. The id is an
        # ObjectId; as text it matched nothing, so photos sharing a time were skipped.
        at, last_id = before
        last = _oid(last_id) or last_id
        times: List[Any] = [at]
        try:
            when = datetime.fromisoformat(at)
            times.append(when if when.tzinfo else when.replace(tzinfo=timezone.utc))
        except (TypeError, ValueError):
            pass
        clauses.append({"$or": [c for t in times for c in (
            {"created_at": {"$lt": t}}, {"created_at": t, "_id": {"$lt": last}})]})
    try:
        return list(_photos(chat_id).find({"$and": clauses} if clauses else {})
                    .sort([("created_at", -1), ("_id", -1)]).limit(max(1, limit)))
    except Exception as e:  # noqa: BLE001
        logger.warning("[photo_album] find failed: %s", e)
        return []


def get_photo(chat_id: Any, photo_id: Any) -> Optional[Dict[str, Any]]:
    """One of his photos by its id; None for another user's or one that is not there."""
    if not is_available():
        return None
    from bson import ObjectId
    from bson.errors import InvalidId

    try:
        oid = ObjectId(str(photo_id))
    except (InvalidId, TypeError):
        return None
    return _photos(chat_id).find_one({"_id": oid})


def update_photo(chat_id: Any, photo_id: Any, *, name: Optional[str] = None,
                 albums: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """Rename one of his photos or move it to other albums; the photo as saved, or None
    when it is not his. A field not given stays. Moving swaps the old albums out of the
    tags for the new ones and keeps the model's tags after them."""
    doc = get_photo(chat_id, photo_id)
    if doc is None:
        return None
    update: Dict[str, Any] = {}
    if name is not None and name.strip():
        update["name"] = name.strip()[:200]
    if albums is not None:
        chosen = _clean(albums)
        old = set(doc.get("albums") or [])
        rest = [t for t in (doc.get("tags") or []) if t not in old]
        update["albums"] = chosen
        update["tags"] = _clean(chosen + rest)[:12]
    if update:
        _photos(chat_id).update_one({"_id": doc["_id"]}, {"$set": update})
        doc.update(update)
    return doc


def delete_photo(chat_id: Any, photo_id: Any) -> bool:
    """Delete one of his photos and its file; False when it is not his or was not deleted: the
    row is the only way back to the bytes, so it stays until they are gone."""
    doc = get_photo(chat_id, photo_id)
    if doc is None:
        return False
    if doc.get("grid_id") is not None and not (is_available() and _delete_file(doc["grid_id"])):
        return False
    res = _photos(chat_id).delete_one({"_id": doc["_id"]})
    return res.deleted_count > 0


def smaller(image: bytes, side: int) -> bytes:
    """The photo with its short side at most ``side`` pixels, as a JPEG; the photo as it is when
    it is that small already or cannot be read."""
    return sized(image, side, enlarge=False)


def sized(image: bytes, side: int, *, enlarge: bool = True) -> bytes:
    """The photo with its short side ``side`` pixels, as a JPEG; as it is when it is that size
    already (or smaller, unless ``enlarge``) or cannot be read."""
    from PIL import Image, ImageOps  # noqa: PLC0415 (heavy, only needed here)
    try:
        with Image.open(io.BytesIO(image)) as opened:
            short = min(opened.size)
            # A strip too long for its width grows only as far as its long side allows.
            side = side if short >= side else max(short, min(side, side * 4 * short // max(opened.size)))
            if short == side or (short < side and not enlarge):
                return image
            opened.draft("RGB", (side, side))   # a JPEG is decoded near the size asked, not whole
            photo = ImageOps.exif_transpose(opened).convert("RGB")
            scale = side / min(photo.size)
            photo = photo.resize((round(photo.width * scale), round(photo.height * scale)))
        out = io.BytesIO()
        photo.save(out, "JPEG", quality=80)
        return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        logger.warning("[photo_album] no small copy: %s", type(exc).__name__)
        return image


def photo_bytes(doc: Dict[str, Any]) -> Optional[bytes]:
    """The photo's bytes from GridFS; None when they cannot be read."""
    if not doc or doc.get("grid_id") is None or _gridfs is None:
        return None
    from gridfs.errors import GridFSError
    from pymongo.errors import PyMongoError

    try:
        return _gridfs.get(doc["grid_id"]).read()
    except (GridFSError, PyMongoError, OSError) as e:
        logger.warning("[photo_album] photo bytes not read: %s", e)
        return None


# What the model reads when Sandy looks at one of his photos: plain facts for her to answer
# from, not an answer in her voice (that is the reply's job).
_LOOK_PROMPT = ("Describe this photo factually for an assistant who will answer the user. "
                "Say who and what is in it, the place, any visible text, and anything that "
                "answers the question. Be short. Question: ")


def look(image_bytes: bytes, question: str, user_id: str) -> Optional[str]:
    """What a vision model sees in the photo, for ``question``; None when it did not work."""
    if not image_bytes:
        return None
    import base64

    from openai import OpenAIError

    from app.brain import background
    from app.errors import SandyError

    data_url = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("utf-8")
    try:
        response = background.call("vision", [{
            "role": "user",
            "content": [
                {"type": "text", "text": _LOOK_PROMPT + (question or "-")},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }], priority=background.DIRECT, user_id=user_id, temperature=0.2, max_tokens=300)
        return (response.choices[0].message.content or "").strip() or None
    except (OpenAIError, SandyError, OSError, RuntimeError, ValueError, AttributeError,
            IndexError) as e:
        logger.warning("[photo_album] look failed: %s", e)
        return None


def tag_counts(chat_id: Any) -> Dict[str, int]:
    """Per-tag counts over all the user's photos, computed in the database."""
    if not is_available():
        return {}
    try:
        rows = _photos(chat_id).aggregate([
            {"$unwind": "$tags"},
            {"$group": {"_id": "$tags", "n": {"$sum": 1}}},
        ])
        counts: Dict[str, int] = {}
        for r in rows:
            tag = str(r.get("_id") or "").strip()
            if tag:
                counts[tag] = counts.get(tag, 0) + int(r.get("n") or 0)
        return counts
    except Exception as e:  # noqa: BLE001
        logger.warning("[photo_album] tag count failed: %s", e)
        return {}


# ── Groups ────────────────────────────────────────────────────────────────────

def _oid(value: Any):
    from bson import ObjectId
    from bson.errors import InvalidId

    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


def _group_fields(fields: Dict[str, Any]) -> Dict[str, Any]:
    """The settable fields among ``fields``, cleaned; a field not given is left out."""
    out: Dict[str, Any] = {}
    for key in GROUP_TEXT:
        if key in fields and fields[key] is not None:
            out[key] = str(fields[key]).strip()[:4000 if key == "story" else 200]
    if fields.get("people") is not None:
        people = fields["people"]
        out["people"] = _clean(people if isinstance(people, list) else [people])[:30]
    return out


def get_group(chat_id: Any, group_id: Any) -> Optional[Dict[str, Any]]:
    """One of his groups by its id; None for another user's or one that is not there."""
    oid = _oid(group_id)
    if oid is None or get_db() is None:
        return None
    return _groups(chat_id).find_one({"_id": oid})


def is_picture(data: bytes) -> bool:
    """Whether these bytes open as a picture."""
    from PIL import Image  # noqa: PLC0415 (heavy, only needed here)
    try:
        with Image.open(io.BytesIO(data)) as opened:
            return min(opened.size) > 0
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return False


# The same new group sent again this soon is the one just made.
_SAME_GROUP_S = 30


@in_turn(_GROUPS)
def save_group(chat_id: Any, fields: Dict[str, Any],
               group_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Make a group (no ``group_id``) or change one of his; the group as saved, or None when
    there is no store, no such group, or a new group with no title."""
    if get_db() is None:
        return None
    cid = str(chat_id)
    now = datetime.now(timezone.utc)
    values = _group_fields(fields)
    if group_id:
        found = get_group(cid, group_id)
        if found is None:
            return None
        if values:
            _groups(cid).update_one({"_id": found["_id"]}, {"$set": {**values, "updated_at": now}})
        return get_group(cid, group_id)
    if not values.get("title"):
        return None
    just_made = _groups(cid).find_one({"title": values["title"], "story": values.get("story", ""),
                                       "created_at": {"$gte": now - timedelta(seconds=_SAME_GROUP_S)}})
    if just_made:
        return just_made
    doc = {"chat_id": cid, "title": "", "kind": "", "story": "", "people": [], "place": "",
           "date": "", **values, "created_at": now, "updated_at": now}
    doc["_id"] = _groups(cid).insert_one(doc).inserted_id
    return doc


def group_photos(chat_id: Any, group_id: str, add: List[Any] = (), remove: List[Any] = ()) -> int:
    """Put his photos ``add`` in the group and take ``remove`` out of it; how many changed.
    Only his own photos move, and only into his own group."""
    group = get_group(chat_id, group_id)
    if group is None:
        return 0
    gid, changed = str(group["_id"]), 0
    for ids, op in ((add, "$addToSet"), (remove, "$pull")):
        oids = [o for o in (_oid(i) for i in ids or []) if o is not None]
        if oids:
            changed += _photos(chat_id).update_many(
                {"_id": {"$in": oids}}, {op: {"groups": gid}}).modified_count
    if changed:
        _groups(chat_id).update_one({"_id": group["_id"]},
                                    {"$set": {"updated_at": datetime.now(timezone.utc)}})
    return changed


def delete_group(chat_id: Any, group_id: str) -> bool:
    """The group goes; its photos stay in the album."""
    group = get_group(chat_id, group_id)
    if group is None:
        return False
    _photos(chat_id).update_many({"groups": str(group["_id"])}, {"$pull": {"groups": str(group["_id"])}})
    return _groups(chat_id).delete_one({"_id": group["_id"]}).deleted_count > 0


def find_groups(chat_id: Any, query: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """His groups, newest changed first; with ``query``, those whose every word is in the
    title, kind, story, place, date or a person's name."""
    if get_db() is None:
        return []
    clauses: List[Dict[str, Any]] = []
    if query and query.strip():
        clauses += each_word((*GROUP_TEXT, "people"), query, unsaid=_PHOTO_WORDS)
    from pymongo.errors import PyMongoError

    try:
        return list(_groups(chat_id).find({"$and": clauses} if clauses else {})
                    .sort([("updated_at", -1), ("_id", -1)]).limit(max(1, limit)))
    except PyMongoError as e:
        logger.warning("[photo_album] group find failed: %s", e)
        return []


def group_counts(chat_id: Any) -> Dict[str, Tuple[int, Optional[str]]]:
    """{group id: (how many photos, the newest photo's id for its cover)}."""
    if get_db() is None:
        return {}
    out: Dict[str, Tuple[int, Optional[str]]] = {}
    # بلا سقف: this counts every photo in his groups (only ids and dates are read); a cap
    # would show a group with fewer photos than it has.
    for doc in _photos(chat_id).find({"groups": {"$exists": True, "$ne": []}},
                                      {"groups": 1, "created_at": 1}).sort([("created_at", -1), ("_id", -1)]):
        for gid in doc.get("groups") or []:
            n, cover = out.get(gid, (0, None))
            out[gid] = (n + 1, cover or str(doc["_id"]))
    return out
