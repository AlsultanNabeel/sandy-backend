"""One currency's worth in another on a day, from the central banks' published rates (Frankfurter:
free, no key, past days too). Only the two codes and the day leave here.

A rate is never guessed: None when the service does not answer, or knows none near that day; the
caller keeps the original amount and asks again later (`features/money.settle`)."""

from __future__ import annotations

import logging
import threading
from datetime import date, timedelta
from typing import Dict, Optional, Tuple

import requests

from app.utils import http_read

logger = logging.getLogger(__name__)

URL = "https://api.frankfurter.dev/v2/rate"
WITHIN_S = 4.0
# Banks publish none on a weekend or a holiday: the last one before the day stands for it.
_OLDEST = timedelta(days=10)
_KEEP = 2000
_known: Dict[Tuple[str, str, date], float] = {}
_lock = threading.Lock()


def rate(base: str, quote: str, day: date) -> Optional[float]:
    """How much of ``quote`` one ``base`` was worth on ``day``."""
    if base == quote:
        return 1.0
    key = (base, quote, day)
    if key in _known:
        return _known[key]
    try:
        answer = http_read.call("GET", f"{URL}/{base}/{quote}", within=WITHIN_S, max_bytes=20_000,
                                params={"date": day.isoformat()}, allow_redirects=False)
        if answer.status_code != 200:
            logger.warning("[rates] no rate: HTTP %s", answer.status_code)
            return None
        body = answer.json()
        found, of = float(body["rate"]), date.fromisoformat(str(body["date"])[:10])
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        logger.warning("[rates] no rate: %s", type(exc).__name__)
        return None
    if (body.get("base"), body.get("quote")) != (base, quote) or not 0 < found < 1e9 \
            or not day - _OLDEST <= of <= day + timedelta(days=1):
        logger.warning("[rates] an answer for something else")
        return None
    with _lock:
        if len(_known) >= _KEEP:
            _known.clear()
        _known[key] = found
    return found
