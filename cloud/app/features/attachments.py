"""Chat attachments: photos and documents the user sends, and images Sandy draws.

One doc per attachment in `sandy_attachments`, scoped to its owner:
{_id, user_id, kind: image|file, name, mime, size, data (bytes), text, source, created_at,
receipt (what was read of a receipt's photo)}.
A document's text is pulled out once, at upload, and that text is what Sandy reads;
an image goes to the model as itself. Bytes stay inline: the limits keep each doc far
from Mongo's 16 MB cap.
"""

from __future__ import annotations

import codecs
import hashlib
import html
import io
import re
import uuid
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from bson import Binary
from pymongo.errors import DuplicateKeyError

from app.brain import lang
from app.db import get_db
from app.features import storage_cap
from app.utils.tenant_db import scoped

COLL = "sandy_attachments"

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_FILE_BYTES = 5 * 1024 * 1024
# What Sandy reads of one document; the rest is cut with a note.
MAX_TEXT_CHARS = 20_000
MAX_PER_MESSAGE = 4
# Every attachment (uploads and the images Sandy draws) is deleted this long after it is
# saved, by the TTL index on `expire_at`.
KEEP_DAYS = 30
# The `source` of a picture she drew herself.
DRAWN = "generated"
# A Word file is a zip: five packed megabytes can unpack to gigabytes. Its text part is
# read only up to this, far above the MAX_TEXT_CHARS actually used.
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024
# A PDF is read page by page until there is enough text, and never past this many pages.
MAX_PDF_PAGES = 300

# What the model reads as an image. Not HEIC: the app sends JPEG, and a HEIC handed on
# would reach a model that cannot open it.
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
TEXT_TYPES = {"text/plain", "text/markdown", "text/csv", "application/json", "text/html"}
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"



class AttachmentError(ValueError):
    """Refused, with the line to show the user; `code` for the API."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _coll():
    db = get_db()
    return scoped(db, COLL) if db is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def kind_of(mime: str) -> str:
    if mime in IMAGE_TYPES:
        return "image"
    if mime in TEXT_TYPES or mime in (PDF, DOCX):
        return "file"
    raise AttachmentError("unsupported_type", lang.say("file_unsupported"), 415)


def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if z.getinfo("word/document.xml").file_size > MAX_DOCX_XML_BYTES:
            raise AttachmentError("too_big", lang.say("file_too_big_unpacked"), 413)
        # Read past the cap by one byte at most, whatever the header claims.
        with z.open("word/document.xml") as f:
            raw = f.read(MAX_DOCX_XML_BYTES + 1)
        if len(raw) > MAX_DOCX_XML_BYTES:
            raise AttachmentError("too_big", lang.say("file_too_big_unpacked"), 413)
        xml = raw.decode("utf-8", "ignore")
    xml = re.sub(r"</w:p>|<w:(?:br|cr)\b[^>]*>", "\n", xml)
    xml = re.sub(r"<w:tab\b[^>]*>", "\t", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def _html_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style)\b.*?</\1\s*>|<!--.*?-->", " ", page)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


def written(data: bytes) -> str:
    """A text file in the writing it was saved in: its mark (UTF-8, UTF-16), else UTF-8, else
    Windows Arabic, which is how Excel and Notepad save Arabic there."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", "ignore")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1256", "ignore")


def _pdf_text(data: bytes) -> str:
    """Pages in order until MAX_TEXT_CHARS are in hand (the rest would be cut anyway)."""
    from pypdf import PdfReader

    parts: List[str] = []
    size = 0
    for n, page in enumerate(PdfReader(io.BytesIO(data)).pages):
        if n >= MAX_PDF_PAGES or size > MAX_TEXT_CHARS:
            break
        text = page.extract_text() or ""
        parts.append(text)
        size += len(text) + 1
    return "\n".join(parts)


def extract_text(data: bytes, mime: str) -> str:
    """The document's words, cut at MAX_TEXT_CHARS with a note; raises when there are none."""
    from pypdf.errors import PyPdfError

    try:
        if mime == PDF:
            text = _pdf_text(data)
        elif mime == DOCX:
            text = _docx_text(data)
        else:
            text = written(data)
            if mime == "text/html":
                text = _html_text(text)
    except AttachmentError:
        raise
    except (ValueError, KeyError, zipfile.BadZipFile, zlib.error, OSError, PyPdfError) as exc:
        raise AttachmentError("unreadable", lang.say("file_unreadable"), 422) from exc
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        raise AttachmentError("unreadable", lang.say("file_unreadable"), 422)
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "\n" + lang.say("file_cut")
    return text


def _row_id(sent_as: str) -> str:
    """The row of the upload the app names ``sent_as``, this account's own."""
    return hashlib.sha256(f"{_coll().tenant}:{sent_as}".encode()).hexdigest()[:32]


def sent_before(sent_as: str) -> Optional[Dict[str, Any]]:
    """The attachment already kept from this upload (its answer was lost), as the app sees it."""
    doc = get(_row_id(sent_as)) if _coll() is not None else None
    return public(doc) if doc else None


def save(data: bytes, name: str, mime: str, *, source: str = "upload",
         sent_as: str = "", text: str = "") -> Dict[str, Any]:
    """Store one attachment for the current user; raises AttachmentError when refused.
    ``sent_as``: the app's id for this upload; sent again, it is the one kept. ``text``: the words
    of a document she wrote herself, known without reading them back out of it."""
    mime = (mime or "").lower().split(";")[0].strip()
    kind = kind_of(mime)
    limit, too_big = ((MAX_IMAGE_BYTES, lang.say("file_too_big_image")) if kind == "image"
                      else (MAX_FILE_BYTES, lang.say("file_too_big")))
    if len(data) > limit:
        raise AttachmentError("too_big", too_big, 413)
    coll = _coll()
    if coll is None:
        raise AttachmentError("not_saved", lang.say("attachment_not_saved"), 503)
    try:
        storage_cap.check(get_db(), coll.tenant, len(data))
    except storage_cap.StorageFull as exc:
        raise AttachmentError("storage_full", lang.say("storage_full"), 413) from exc
    doc = {
        "_id": _row_id(sent_as) if sent_as else uuid.uuid4().hex,
        "kind": kind,
        "name": (name or ("image" if kind == "image" else "file")).strip()[:120],
        "mime": mime,
        "size": len(data),
        "data": Binary(data),
        "text": (text[:MAX_TEXT_CHARS] or extract_text(data, mime)) if kind == "file" else "",
        "source": source,
    }
    doc["created_at"] = _now()
    doc["expire_at"] = doc["created_at"] + timedelta(days=KEEP_DAYS)
    try:
        coll.insert_one(doc)
    except DuplicateKeyError:
        pass        # the same upload, sent twice at once
    return public(doc)


def ensure_expiry(mongo_db) -> None:
    """The TTL index, and thirty days from now for rows saved before there was one, so
    turning the limit on does not delete every older attachment at once. Idempotent."""
    coll = mongo_db[COLL]
    coll.update_many({"expire_at": {"$exists": False}},
                     {"$set": {"expire_at": _now() + timedelta(days=KEEP_DAYS)}})
    coll.create_index("expire_at", expireAfterSeconds=0, background=True)


def public(doc: Dict[str, Any]) -> Dict[str, Any]:
    """What the app sees: no bytes, no text."""
    return {"id": doc["_id"], "kind": doc["kind"], "name": doc.get("name", ""),
            "mime": doc.get("mime", ""), "size": doc.get("size", 0)}


def get(attachment_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None or not attachment_id:
        return None
    return coll.find_one({"_id": attachment_id})


def last_drawn() -> List[str]:
    """The id of the last picture she drew for him, in a list; none when there is none."""
    coll = _coll()
    if coll is None:
        return []
    return [d["_id"] for d in coll.find({"source": DRAWN}, {"_id": 1}).sort("created_at", -1).limit(1)]


def keep_reading(attachment_id: str, reading: Dict[str, Any]) -> None:
    """What was read of a receipt's photo (`features/receipts`), kept and erased with the photo."""
    coll = _coll()
    if coll is not None:
        coll.update_one({"_id": attachment_id}, {"$set": {"receipt": reading}})


def for_message(ids: List[str]) -> List[Dict[str, Any]]:
    """The current user's attachments among `ids` (others' are skipped), in order."""
    out = []
    for attachment_id in [str(i) for i in (ids or [])][:MAX_PER_MESSAGE]:
        doc = get(attachment_id)
        if doc is not None:
            out.append(doc)
    return out
