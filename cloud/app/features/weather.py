"""Current weather from wttr.in, cached per city for 10 minutes."""

import logging
import threading
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

import requests

from app.brain import lang
from app.utils.circuit_breaker import CircuitBreaker, CircuitOpenError

logger = logging.getLogger(__name__)

_cb = CircuitBreaker(name="weather", failure_threshold=5, recovery_timeout=60.0)
_RETRY_ATTEMPTS = 2
_RETRY_DELAY = 1.0

# Only successful answers are cached.
_CACHE_TTL_S = 600
# Any city anyone types is a key: each write drops the expired ones, and past this many the
# oldest go, so the dict never grows with the life of the worker.
_CACHE_MAX = 256
_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_cache_lock = threading.Lock()


def _keep(key: str, result: Dict[str, Any]) -> None:
    """Caller holds `_cache_lock`."""
    now = time.monotonic()
    for k in [k for k, (at, _) in _cache.items() if now - at >= _CACHE_TTL_S]:
        del _cache[k]
    _cache.pop(key, None)
    while len(_cache) >= _CACHE_MAX:
        del _cache[next(iter(_cache))]   # insertion order: the oldest first
    _cache[key] = (now, result)


def _fetch_weather(url: str) -> Dict[str, Any]:
    response = requests.get(url, timeout=5)
    response.raise_for_status()
    return response.json()


def home_city(user_id: Optional[str]) -> str:
    """Where «شو الطقس؟» is asked about: the city the app last showed weather for, or ""
    when there is none (then she asks; there is no default or guessed city)."""
    from app.features import users_store

    if not user_id:
        return ""
    return str((users_store.get_user(user_id) or {}).get("city") or "").strip()


def cached(city: str) -> Optional[Dict[str, Any]]:
    """The weather already fetched for ``city`` in the last `_CACHE_TTL_S`, else None; never
    goes out (her idle face reads it on the minute runner, which must not wait on the net)."""
    with _cache_lock:
        hit = _cache.get(city.strip().lower())
    return dict(hit[1]) if hit and time.monotonic() - hit[0] < _CACHE_TTL_S else None


def get_weather(city: str, **kwargs) -> Optional[Dict[str, Any]]:
    key = city.strip().lower()
    with _cache_lock:
        hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL_S:
        return dict(hit[1])
    result = _get_weather_uncached(city)
    if result:
        with _cache_lock:
            _keep(key, dict(result))
    return result


def _get_weather_uncached(city: str) -> Optional[Dict[str, Any]]:
    url = f"https://wttr.in/{quote(city)}?format=j1"

    last_error: Exception = Exception("unknown")
    for attempt in range(1, _RETRY_ATTEMPTS + 1):
        try:
            data = _cb.call(_fetch_weather, url)
            break
        except CircuitOpenError:
            logger.warning("[Weather] circuit open, skipping weather fetch")
            return None
        except Exception as e:
            last_error = e
            if attempt < _RETRY_ATTEMPTS:
                time.sleep(_RETRY_DELAY)
    else:
        logger.warning(f"[Weather] failed after {_RETRY_ATTEMPTS} attempts: {last_error}")
        return None

    try:
        current = data["current_condition"][0]
        today = data["weather"][0]
        astronomy = today["astronomy"][0]

        return {
            "temp_c": current.get("temp_C", ""),
            "feels_like_c": current.get("FeelsLikeC", ""),
            "humidity": current.get("humidity", ""),
            "description": current["weatherDesc"][0].get("value", ""),
            "max_temp_c": today.get("maxtempC", ""),
            "min_temp_c": today.get("mintempC", ""),
            "sunset": astronomy.get("sunset", ""),
            "city": city,
        }
    except Exception as e:
        logger.warning(f"[Weather] parse failed: {e}")
        return None


def format_weather_for_prompt(weather: Optional[Dict[str, Any]]) -> str:
    if not weather:
        return lang.say("weather_unavailable")
    return lang.say("weather_report", city=weather["city"], description=weather["description"],
                    temp=weather["temp_c"], feels=weather["feels_like_c"],
                    high=weather["max_temp_c"], low=weather["min_temp_c"],
                    humidity=weather["humidity"], sunset=weather["sunset"])
