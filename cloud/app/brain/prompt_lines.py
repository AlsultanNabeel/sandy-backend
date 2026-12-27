"""How one row of his is written for the model: its text, its time in his zone, one line each."""

from __future__ import annotations

import re
from datetime import timezone
from typing import Any, Dict

from app.utils.ltm_crypto import decrypt_field
from app.utils.time import USER_TZ


def one_line(text: Any) -> str:
    return " ".join(str(text or "").split())[:600]


def plain(e: Dict[str, Any]) -> str:
    """The row's text, decrypted; "" when it is still ciphertext (no key, wrong key)."""
    text = decrypt_field(e.get("text") or "")
    return "" if text.startswith("enc:") else text.strip()


def key_of(text: str) -> str:
    return re.sub(r"\W+", " ", text).strip().lower()


def when_of(value: Any) -> str:
    """In his time zone, the same clock as «الآن» at the end of the prompt."""
    if not hasattr(value, "astimezone"):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(USER_TZ).strftime("%Y-%m-%d %H:%M")
