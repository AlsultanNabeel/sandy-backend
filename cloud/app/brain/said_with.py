"""His message as the model and her memory get it: his words with what he attached to them, and the
picture he sent earlier in the conversation when he asks about it again. And what went out with her
own reply beside its words, which her memory keeps with it.
"""

from __future__ import annotations

import base64
import re
from typing import Any, Dict, List, Mapping, Tuple

from app.brain import lang
from app.features import attachments as files
from app.features import web_page

# A picture sent before, as memory keeps it (`remembered_line`).
_SENT = re.compile(r"\[صورة: [^\]]*\] \(id=([^)\s]+)\)")
# He speaks of one he sent («بالفاتورة», "that photo"), not of one to be made.
_ABOUT_ONE = re.compile(r"(?<!\w)(?:[وف]?(?:ب|ل|ع|من )?(?:هال|ال|لل)|هاي ال|نفس ال)(?:صور[ةه]|فاتور[ةه]|وصل|سكرين\w*|لقط[ةه])(?!\w)"
                        r"|\b(?:the|that|this|my|same|last|previous) (?:\w+ )?(?:photo|picture|image|pic|receipt|invoice|screenshot|bill)\b", re.I)
# Or points at it with no name for it: «كم سعر القهوة فيها؟», "how much is on it?".
_OF_IT = re.compile(r"(?<!\w)[وف]?(?:في|من|علي|بي|ب|عن|ل|ال)(?:ها|ه)(?!\w)|(?<!\w)(?:هاي|هاد|هي|هو)(?!\w)|\b(?:in|on|from|of|about) (?:it|this|that)\b", re.I)
_MAKE_ONE = re.compile(r"(?<!\w)(?:ارسم\w*|ول[ّ]?د\w*|صم[ّ]?م\w*|draw|generate|create)(?!\w)", re.I)


def last_user_line(history: List[Dict[str, Any]]) -> str:
    return next((str(m.get("content") or "") for m in reversed(history or [])
                 if m.get("role") == "user"), "")


def _just_sent(history: List[Dict[str, Any]]) -> bool:
    """Whether the message before this one came with a picture: «كم سعر القهوة فيها؟» right after a
    receipt names no picture, and she asked him to send it again (27 Dec 2026)."""
    return bool(_SENT.search(last_user_line(history)))


def earlier(message: str, history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The last picture he sent before, when this message asks about it or points at it by
    a pronoun right after it came: the model is given it again, since what is remembered of it is its name alone. Nothing when it is gone."""
    if _MAKE_ONE.search(message or "") or not (
            _ABOUT_ONE.search(message or "") or (_OF_IT.search(message or "") and _just_sent(history))):
        return []
    for turn in reversed(history or []):
        sent = _SENT.findall(str(turn.get("content") or "")) if turn.get("role") == "user" else []
        if sent:
            doc = files.get(sent[-1])
            return [doc] if doc and doc.get("kind") == "image" and doc.get("data") else []
    return []


def _without_orders(text: str) -> Tuple[str, bool]:
    """A document's words without the sentences that give an assistant orders, and whether there were
    any: it is read for him, and what somebody hid in it for a machine is not."""
    said = re.split(r"(?<=[.!?؟\n])", text)
    kept = [s for s in said if not web_page.warned({"text": s})]
    return "".join(kept), len(kept) < len(said)


def user_content(message: str, attachments: List[Dict[str, Any]], again: bool = False, notices: Any = None) -> Any:
    """The user's turn for the model: plain text, or text with the photos to look at and the
    documents' words to read. ``again``: he sent them before, not now. Words in a document that
    give an assistant orders are left out of it, and he is told in ``notices``."""
    if not attachments:
        return message
    text = message or "شوفي المرفق."
    for a in attachments:
        if a.get("kind") == "file":
            words, orders = _without_orders(str(a.get("text") or ""))
            text += f"\n\n[مرفق «{a.get('name', '')}»]:\n{words}"
            if orders and notices is not None:
                notices.append(lang.say("file_warning", name=str(a.get("name") or "")))
        elif a.get("kind") == "image" and a.get("_id"):
            # Its id, for `photo_keep` and `photo_group_save` to put it in his album.
            text += f"\n[صورة{' بعتها قبل' if again else ''} «{a.get('name', '')}» id={a['_id']}]"
    parts: List[Dict[str, Any]] = [{"type": "text", "text": text}]
    for a in attachments:
        if a.get("kind") == "image":
            data = base64.b64encode(bytes(a.get("data") or b"")).decode()
            parts.append({"type": "image_url",
                          "image_url": {"url": f"data:{a.get('mime') or 'image/jpeg'};base64,{data}"}})
    return parts if len(parts) > 1 else text


def remembered_line(message: str, attachments: List[Dict[str, Any]]) -> str:
    """The user's line as memory keeps it: the words, and which attachments came with them (a
    photo with its id, so a later turn can still keep it in his album, or look at it again)."""
    marks = " ".join(f"[{'صورة' if a.get('kind') == 'image' else 'ملف'}: {a.get('name', '')}]"
                     + (f" (id={a['_id']})" if a.get("kind") == "image" and a.get("_id") else "")
                     for a in attachments)
    return (message + " " + marks).strip()


# ── what went out with her reply ─────────────────────────────────────────────

_SENT_AS = {"file": "ملف", "image": "صورة", "page": "زر يفتح صفحة"}


def sent_with(artifacts: Mapping[str, Any]) -> List[Dict[str, str]]:
    """What the turn put under her reply (a file, a picture, a page's button), as memory keeps it
    on that reply. Without it a later turn had her words alone: she said a file was attached, saw
    no sign of one, and apologised for a file he had opened (27 Dec 2026)."""
    return [*({"kind": "file", "name": str(f.get("name") or "")} for f in artifacts.get("files") or []),
            *([{"kind": "image", "name": ""}] if artifacts.get("image_bytes") else []),
            *({"kind": "page", "name": str(b.get("title") or "")} for b in artifacts.get("boards") or [])]


def sent_with_line(line: Mapping[str, Any]) -> List[Dict[str, str]]:
    """The same, of a reply as its conversation keeps it (`conversations_api.keep_line`)."""
    return [*({"kind": "image" if f.get("kind") == "image" else "file",
               "name": "" if f.get("kind") == "image" else str(f.get("name") or "")}
              for f in line.get("attachments") or []),
            *({"kind": "page", "name": str(b.get("title") or "")} for b in line.get("boards") or [])]


def sent_note(turn: Mapping[str, Any]) -> str:
    """The server's own word on what reached him with this reply of hers; "" when it was words
    alone. Never put inside her words: a model writes on in the shape of its own turns, and would
    write the note itself with no file behind it."""
    sent = [_SENT_AS[s["kind"]] + (f" «{s['name']}»" if s.get("name") else "")
            for s in turn.get("sent") or [] if s.get("kind") in _SENT_AS]
    return f"[سجلّ النظام: مع هالرد وصله فعلاً {'، '.join(sent)}]" if sent else ""
