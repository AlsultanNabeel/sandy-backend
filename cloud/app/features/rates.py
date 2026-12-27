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
# Every currency there is (ISO 4217), so a slip is not kept as one no rate can come for.
CODES = frozenset("""AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD
CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL
HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD
MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR
SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV
WST XAF XCD XOF XPF YER ZAR ZMW ZWL""".split())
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
        got = http_read.call("GET", f"{URL}/{base}/{quote}", within=WITHIN_S, max_bytes=20_000,
                             params={"date": day.isoformat()}, allow_redirects=False)
        if got.status_code != 200:
            logger.warning("[rates] no rate: HTTP %s", got.status_code)
            return None
        body = got.json()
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
