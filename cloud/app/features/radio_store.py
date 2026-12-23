"""The radio (phase six, `ARCHITECTURE_MAP.md` §2.4f): his one station, the curated list, the open
directory, and the links that are never played.

``sandy_radio``, one row per account (`ScopedCollection`), the truth between workers::

    {user_id, rev, now: {station: {uuid, name, url, backups, mood?, query?}, where: phone|robot,
     node_id?, started_at, stop_at?, relay_at?, gain, tried: [uuid..], state: playing|stopped},
     favorite: {uuid, name, url}?, last_talk_at}

``rev`` goes up with every change (a station, «غيّري», the volume, a stop, the sleep timer), so
the worker holding the robot's radio socket sees it on its next read. A second station replaces
the first, phone or robot: one station per account.

``sandy_radio_health`` (`radio_health`), keyed by station uuid, holds no person: whether each
curated station plays, benched after two fails in a row, and the link it plays from now.

The curated list is a file (`data/radio_stations.json`): seven moods, five stations each, every
one with a backup outside the five, all https; and `phone_only`, stations found by name whose own
link is plain http, which the phone plays (its media-only transport exception) and the robot
never does. It is reviewed in a commit and the same for everyone.

Where a link plays: the phone takes http and https, the robot https only (`for_robot`).

Radio Browser (`api.radio-browser.info`) is the open directory: free, no key, no account. We
ask it under a generic name (`SandyRadio/1.0`) and never send anything of his; a play is
counted there (`/json/url/<uuid>`), as its documentation asks.
"""
from __future__ import annotations

import json
import logging
import random
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import requests
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from app.db import get_db
from app.utils import flags
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

SWITCH = "radio"
COLLECTION = "sandy_radio"
HEALTH = "sandy_radio_health"
MOODS = ("arabic_calm", "arabic_upbeat", "tarab", "focus", "sleep", "quran", "news")
PER_MOOD = 5
PHONE, ROBOT = "phone", "robot"
PLAYING, STOPPED = "playing", "stopped"
GAIN_DEFAULT = 50
GAIN_STEP = 15
GAIN_MIN, GAIN_MAX = 10, 100
SLEEP_MIN, SLEEP_MAX = 1, 720
TRIED_KEPT = 5
BENCH_AFTER = 2
# The robot's stream says it runs every `BEAT_S`; silent for `GONE_S`, past the robot's own
# retries (3, 10 and 30 s), the robot has dropped it.
BEAT_S = 20.0
GONE_S = 90.0
OPENING_S = 10.0
# The robot plays the radio from this firmware on, and only when its heartbeat says `radio`.
CAPABILITY = "radio"
RADIO_FROM = "0.13.0"
ADDRESS = "{node_id}/radio"

# Never played, whatever the directory says: video sites and the paid or closed services.
BLOCKED_HOSTS = ("youtube.com", "youtu.be", "googlevideo.com", "youtube-nocookie.com",
                 "spotify.com", "scdn.co", "anghami.com", "deezer.com", "dzcdn.net",
                 "soundcloud.com", "sndcdn.com", "music.apple.com", "itunes.apple.com",
                 "tidal.com", "music.amazon.com", "amazonmusic.com")
_CODECS = ("MP3", "AAC", "AAC+")

_FILE = Path(__file__).resolve().parent.parent / "data" / "radio_stations.json"
_curated: Optional[Dict[str, Any]] = None
_curated_lock = threading.Lock()


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def init_radio_store(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index("user_id", unique=True, background=True)
    except PyMongoError as exc:
        logger.warning("[radio] index skipped: %s", exc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(at: Any) -> Optional[datetime]:
    """A stored time (Mongo hands them back without their zone), or None."""
    if not isinstance(at, datetime):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def allowed_url(url: str) -> bool:
    """False for a link of a video site or a paid service, by its host or any host above it."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme not in ("http", "https") or not host:
        return False
    return not any(host == b or host.endswith("." + b) for b in BLOCKED_HOSTS)


# ── The curated list ──

def curated() -> Dict[str, List[Dict[str, Any]]]:
    """``{mood: [station]}`` from the file, read once."""
    global _curated
    with _curated_lock:
        if _curated is None:
            _curated = json.loads(_FILE.read_text(encoding="utf-8"))
    return _curated["moods"]


def phone_only() -> List[Dict[str, Any]]:
    """The curated stations found by name only, whose own link is http: the phone's alone."""
    curated()
    return list((_curated or {}).get("phone_only") or [])


def all_curated() -> List[Dict[str, Any]]:
    return [*(s for mood in MOODS for s in curated().get(mood, [])), *phone_only()]


def for_robot(url: str) -> bool:
    """The robot plays https links only; the phone takes http too."""
    return str(url or "").lower().startswith("https://")


def mood_of(uuid: str) -> str:
    for mood in MOODS:
        if any(uuid in (s["uuid"], s.get("backup_uuid")) for s in curated().get(mood, [])):
            return mood
    return ""


def name_of(station: Dict[str, Any], language: str, backup: bool = False) -> str:
    key = ("backup_name_" if backup else "name_") + ("en" if language == "en" else "ar")
    return str(station.get(key) or station.get("name", ""))


# Words that say «a radio» or what kind, and name no station.
_NOT_A_NAME = ("راديو", "إذاعة", "محطة", "صوت", "إف", "إم", "أغاني", "موسيقى", "أخبار", "قرآن", "عربي",
               "عربية", "radio", "station", "fm", "am", "music", "news", "quran", "arabic", "songs")


def _name_words(text: str) -> str:
    """``text``'s words that can name a station, spelling aside, between spaces."""
    from app.brain.matching import match_key
    plain = {match_key(w) for w in _NOT_A_NAME}
    words = [w for w in match_key(text).split() if w not in plain]
    return f" {' '.join(words)} " if words else ""


def names_nothing(said: str) -> bool:
    """He said only «a radio» («راديو», "a radio station"): no station's name."""
    return bool(str(said or "").strip()) and not _name_words(said)


def find_name(said: str) -> Optional[Dict[str, Any]]:
    """The curated station his words name (its names and aliases, spelling aside), or None: its
    whole name first, else a name whose words his hold, or that holds his."""
    from app.brain.matching import match_key
    key, words = match_key(said), _name_words(said)
    if not key:
        return None
    named = [(s, [n for n in (s.get("name_ar", ""), s.get("name_en", ""), *s.get("aliases", [])) if n])
             for s in all_curated()]
    for station, names in named:
        if key in [match_key(n) for n in names]:
            return station
    if not words:
        return None
    for station, names in named:
        theirs = [w for w in map(_name_words, names) if w]
        # A short word of his («أي») sits in many names: it finds none.
        if any(w in words or (len(words) > 4 and words in w) for w in theirs):
            return station
    return None


def health_rows(uuids: List[str]) -> Dict[str, Dict[str, Any]]:
    db = get_db()
    if db is None or not uuids:
        return {}
    try:
        return {r["_id"]: r for r in db[HEALTH].find({"_id": {"$in": list(uuids)}}).limit(len(uuids))}
    except PyMongoError as exc:
        logger.warning("[radio] health not read: %s", exc)
        return {}


def playable(station: Dict[str, Any], health: Dict[str, Dict[str, Any]],
             language: str) -> Optional[Dict[str, Any]]:
    """What a curated station plays as ``{uuid, name, url, backups}``: its own link (or the one
    the health check found it moved to), its backup when it is benched; None when both are."""
    own = health.get(station["uuid"]) or {}
    spare = health.get(station.get("backup_uuid") or "") or {}
    primary = (station["uuid"], own.get("url_now") or station["url"]) if not own.get("benched") else None
    backup = ((station["backup_uuid"], spare.get("url_now") or station["backup_url"])
              if station.get("backup_uuid") and not spare.get("benched") else None)
    first = primary or backup
    if first is None:
        return None
    return {"uuid": first[0], "name": name_of(station, language, backup=primary is None), "url": first[1],
            "backups": [backup[1]] if primary and backup else []}


def mood_stations(mood: str, language: str) -> List[Dict[str, Any]]:
    """The mood's stations that can play now, in the file's order."""
    stations = curated().get(mood, [])
    health = health_rows([u for s in stations for u in (s["uuid"], s.get("backup_uuid")) if u])
    out = []
    for s in stations:
        p = playable(s, health, language)
        if p:
            out.append({**p, "mood": mood})
    return out


# ── The directory ──

_DIRECTORY = "https://all.api.radio-browser.info/json/servers"
_DIR_TIMEOUT = (3, 4)
_SEARCH_KEPT_S = 3600.0
_servers: List[str] = []
_servers_at = 0.0
_searches: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
# Any name anyone asks for is a key: each write drops the expired ones, and past this many
# the oldest go, so the dict never grows with the life of the worker.
_SEARCHES_MAX = 256
_dir_lock = threading.Lock()


def _keep_search(key: str, found: List[Dict[str, Any]]) -> None:
    """Caller holds `_dir_lock`."""
    now = time.monotonic()
    for k in [k for k, (at, _) in _searches.items() if now - at >= _SEARCH_KEPT_S]:
        del _searches[k]
    _searches.pop(key, None)
    while len(_searches) >= _SEARCHES_MAX:
        del _searches[next(iter(_searches))]   # insertion order: the oldest first
    _searches[key] = (now, found)


class DirectoryDown(Exception):
    """No directory server answered."""


def _server_list() -> List[str]:
    global _servers, _servers_at
    with _dir_lock:
        if _servers and time.monotonic() - _servers_at < _SEARCH_KEPT_S:
            return list(_servers)
    try:
        resp = requests.get(_DIRECTORY, headers={"User-Agent": "SandyRadio/1.0"}, timeout=_DIR_TIMEOUT)
        names = sorted({str(s.get("name") or "") for s in resp.json() if isinstance(s, dict)} - {""})
    except (requests.RequestException, ValueError, AttributeError):
        names = []
    random.shuffle(names)
    with _dir_lock:
        if names:
            _servers, _servers_at = names, time.monotonic()
        return list(_servers)


def directory(path: str, params: Optional[Dict[str, Any]] = None) -> Any:
    """One directory call, on one server then the next. DirectoryDown when none answered."""
    for name in _server_list()[:3]:
        try:
            resp = requests.get(f"https://{name}{path}", params=params or {},
                                headers={"User-Agent": "SandyRadio/1.0"}, timeout=_DIR_TIMEOUT)
            if resp.status_code < 400:
                return resp.json()
        except (requests.RequestException, ValueError):
            continue
    raise DirectoryDown()


def _station(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A directory row as ours, or None when it is never played (HLS, another codec, a link
    we refuse, nothing that checks fine lately)."""
    url = str(row.get("url_resolved") or row.get("url") or "")
    if row.get("hls") or str(row.get("codec") or "").upper() not in _CODECS or not allowed_url(url):
        return None
    if str(row.get("lastcheckok", 1)) in ("0", "False", "false"):
        return None
    return {"uuid": str(row.get("stationuuid") or ""), "name": str(row.get("name") or "").strip()[:80],
            "url": url, "country": str(row.get("countrycode") or ""), "tags": str(row.get("tags") or "")[:120]}


def search(name: str = "", country: str = "", genre: str = "") -> List[Dict[str, Any]]:
    """At most ten playable stations by name, country code or tag, the most played first; kept
    an hour in this worker. DirectoryDown when the directory is not there."""
    params: Dict[str, Any] = {"hidebroken": "true", "order": "clickcount", "reverse": "true", "limit": 25}
    if name:
        params["name"] = name[:60]
    if country:
        params["countrycode"] = country.upper()[:2]
    if genre:
        params["tag"] = genre.lower()[:40]
    key = json.dumps(params, sort_keys=True)
    with _dir_lock:
        hit = _searches.get(key)
        if hit and time.monotonic() - hit[0] < _SEARCH_KEPT_S:
            return list(hit[1])
    rows = directory("/json/stations/search", params)
    found = [s for s in (_station(r) for r in rows if isinstance(r, dict)) if s and s["uuid"]][:10]
    with _dir_lock:
        _keep_search(key, found)
    return list(found)


def directory_link(uuid: str) -> str:
    """The link the directory holds for ``uuid`` now ("" when none, or not one we play)."""
    try:
        rows = directory(f"/json/stations/byuuid/{uuid}")
    except DirectoryDown:
        return ""
    station = _station(rows[0]) if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
    return station["url"] if station else ""


def count_play(uuid: str) -> None:
    """Tell the directory a station was played (its own request); never fails anything."""
    if not uuid:
        return
    try:
        directory(f"/json/url/{uuid}")
    except DirectoryDown:
        pass


# ── His row ──

def _coll():
    return scoped(get_db(), COLLECTION, bump=False)


def read() -> Dict[str, Any]:
    """His row, {} when he has none. PyMongoError passes through: a row that could not be read
    is not a radio that was stopped (`radio_relay`)."""
    coll = _coll()
    return {} if coll is None else coll.find_one({}) or {}


def row() -> Dict[str, Any]:
    """`read`, with a failed one as no row."""
    try:
        return read()
    except PyMongoError as exc:
        logger.warning("[radio] row not read: %s", exc)
        return {}


def playing(r: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """His station now, or None when nothing plays."""
    r = row() if r is None else r
    now = r.get("now") or {}
    return now if now.get("state") == PLAYING and now.get("station") else None


def just_started(now: Optional[Dict[str, Any]]) -> bool:
    """Asked for so lately that its robot may still be opening its socket."""
    at = _aware((now or {}).get("started_at"))
    return at is not None and _now() - at < timedelta(seconds=OPENING_S)


def _write(update: Dict[str, Any], at_rev: Optional[int] = None) -> Dict[str, Any]:
    """The row after ``update``; with ``at_rev``, {} when it changed since that ``rev``."""
    coll = _coll()
    if coll is None:
        return {}
    update = {**update, "$inc": {**update.get("$inc", {}), "rev": 1}}
    where = {} if at_rev is None else {"rev": at_rev}
    return coll.find_one_and_update(where, update, upsert=at_rev is None,
                                    return_document=ReturnDocument.AFTER) or {}


def start(station: Dict[str, Any], where: str, *, node_id: str = "", gain: Optional[int] = None,
          tried: Optional[List[str]] = None) -> Dict[str, Any]:
    """A station plays now, in place of anything that played: the row after it. The volume
    stays, and so does a sleep timer still running over what played."""
    old = row()
    keep_gain = (old.get("now") or {}).get("gain")
    timer = _aware((playing(old) or {}).get("stop_at"))
    now = {"station": station, "where": where, "node_id": node_id, "started_at": _now(),
           "stop_at": timer if timer and timer > _now() else None,
           "gain": int(gain if gain is not None else keep_gain or GAIN_DEFAULT),
           "tried": (tried or [])[-TRIED_KEPT:], "state": PLAYING}
    after = _write({"$set": {"now": now, "last_talk_at": _now()}})
    _on_her_face()
    return after


def change(at_rev: Optional[int] = None, **fields: Any) -> Dict[str, Any]:
    """Some of the playing station's fields changed (``gain``, ``stop_at``, ``state``…); with
    ``at_rev``, only when nothing changed it since, else {}."""
    after = _write({"$set": {**{f"now.{k}": v for k, v in fields.items()}, "last_talk_at": _now()}}, at_rev)
    if not after:
        return {}
    if "state" in fields or "station" in fields:
        _on_her_face()
    return after


def _on_her_face() -> None:
    """A station that starts, changes or stops shows on his robots' faces (`robot_busy`), and she
    hums along or is still (`idle_life`)."""
    from app.features import idle_life, robot_busy
    from app.utils.thread_pool import submit_latest
    from app.utils.user_profiles import current_user_id
    robot_busy.show_soon()
    submit_latest(("hum", current_user_id()), idle_life.radio_changed, "radio_hum")


def stop() -> Dict[str, Any]:
    return change(state=STOPPED, stop_at=None)


def beat() -> None:
    """The robot's stream is running (`radio_relay`, every `BEAT_S`): `sweep` stops one that no
    longer says so. No ``rev``: nothing changed for the player."""
    coll = _coll()
    if coll is not None:
        coll.update_one({"now.state": PLAYING}, {"$set": {"now.relay_at": _now()}})


def sweep() -> int:
    """Each minute: a radio whose robot dropped it (its Wi-Fi went and its retries ran out) is
    stopped on the row too, or she would say it plays, hum along and refuse to start it again.
    A robot on a call has its radio's socket closed and opens it after: not dropped."""
    from app.api.voice_ws import calls
    from app.utils.user_profiles import active_user_profile_context
    db = get_db()
    if db is None:
        return 0
    old, stopped = _now() - timedelta(seconds=GONE_S), 0
    # بلا سقف: صف واحد لكل حساب، واللي عم يشغّل روبوت بس؛ واحد مقصوص بيضل شغّال
    for r in list(db[COLLECTION].find({"now.state": PLAYING, "now.where": ROBOT,
                                       "now.started_at": {"$lt": old},
                                       "now.relay_at": {"$not": {"$gte": old}}})):
        user_id, now = str(r.get("user_id") or ""), r["now"]
        with active_user_profile_context({"chat_id": user_id, "user_id": user_id,
                                          "permissions": "all", "relation": "user"}):
            on_call = calls.device_on_call(user_id)
            if on_call and on_call == now.get("node_id"):
                beat()
            elif change(at_rev=r.get("rev"), state=STOPPED, stop_at=None):
                logger.info("[radio] %s dropped its radio: stopped", now.get("node_id"))
                stopped += 1
    return stopped


def kill() -> Dict[str, Any]:
    """The owner's test of a station dying: the robot's stream drops it as dead."""
    return _write({"$inc": {"now.kill": 1}})


def save_favorite(station: Dict[str, Any]) -> Dict[str, Any]:
    fav = {k: station.get(k) for k in ("uuid", "name", "url", "backups")}
    return _write({"$set": {"favorite": fav, "last_talk_at": _now()}})


def note_talk() -> None:
    """He spoke to her (a radio tool, any turn): the four quiet hours start again."""
    coll = _coll()
    if coll is not None:
        try:
            coll.update_one({}, {"$set": {"last_talk_at": _now()}})
        except PyMongoError:
            pass


# ── The robot ──

def robot_for(nodes: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], str]:
    """``(his robot that can play, "")`` or ``(None, why)``: ``none`` (no robot), ``old`` (no
    radio in its firmware), ``offline``."""
    from app.features.firmware_store import version_key
    if not nodes:
        return None, "none"
    able = []
    for n in nodes:
        version = str(n.get("firmware_version") or "")
        try:
            new_enough = bool(version) and version_key(version) >= version_key(RADIO_FROM)
        except ValueError:
            new_enough = False
        if CAPABILITY in (n.get("capabilities") or []) and new_enough:
            able.append(n)
    if not able:
        return None, "old"
    online = [n for n in able if n.get("online")]
    return (online[0], "") if online else (None, "offline")


def open_on_robot(node_id: str) -> bool:
    """Ask the robot to open its radio socket: no link, no station (the server decides what it
    plays)."""
    from app.integrations.robot_link import get_robot_link
    return get_robot_link().send_service(ADDRESS.format(node_id=node_id), "open")
