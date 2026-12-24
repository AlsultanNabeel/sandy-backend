"""Light text cleanup before the LLM sees a message; parsing is left to the model."""

import re

# «٠١٢» and «۰۱۲» as 012, for whoever reads a number he wrote.
LATIN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_user_message(text: str) -> str:
    text = str(text or "").strip()
    if not text:
        return ""

    normalized = text.translate(LATIN_DIGITS)
    normalized = normalized.replace("،", ",").replace("؟", "?").replace("ـ", "")
    return re.sub(r"\s+", " ", normalized).strip()
