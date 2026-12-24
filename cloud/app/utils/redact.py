"""What no log line and no error report may carry, taken out of any text (24 Dec 2026).

One place for it: the log record factory (`bootstrap.install_redaction`, every line from any
library to any handler) and Sentry's `before_send` (an exception's own text, a log line's
format) both call `redact`. It hides what can be told by its shape: a secret an address
carries, an email address, a bearer token, a signed token (a JWT), a phone's push token and a
phone number written with its country. A person's words have no shape: those are kept out
at the line that would log them, and the gate's log check holds every line to it.
"""
from __future__ import annotations

import re

# A query field whose name says key, token, secret, password or signature.
_SECRET_IN_ADDRESS = re.compile(
    r"([?&;][\w.-]*(?:key|token|secret|password|passwd|pwd|sig|signature|auth)[\w.-]*=)[^&\s'\"<>]+", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_BEARER = re.compile(r"(\bBearer\s+)[\w.~+/=-]+", re.I)
_JWT = re.compile(r"\beyJ[\w-]{6,}\.[\w-]{6,}\.[\w-]+")
# An APNs device token: 64 hex characters.
_PUSH_TOKEN = re.compile(r"\b[0-9a-fA-F]{64}\b")
_PHONE = re.compile(r"\+\d[\d -]{7,16}\d")


def redact(text: str) -> str:
    text = _SECRET_IN_ADDRESS.sub(r"\1***", text)
    text = _BEARER.sub(r"\1***", text)
    text = _JWT.sub("<jwt>", text)
    text = _EMAIL.sub("<email>", text)
    text = _PUSH_TOKEN.sub("<push token>", text)
    return _PHONE.sub("<phone>", text)
