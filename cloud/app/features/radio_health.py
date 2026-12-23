"""Whether each curated station plays (phase six): every `SANDY_RADIO_CHECK_HOURS` (6) on the
elected worker (`services/schedule_runner`), and at once from the owner's page.

Each station and its backup: the link checked like any link (`radio_stream.open_stream`: public
addresses only, every hop), then one real second decoded by the same decoder the robot's stream
uses (`radio_stream.probe`), so a station the server cannot decode fails here too. A link that
fails is asked of the directory again by its uuid; a new link that plays is kept here
(``url_now``) and the file stays as it is. Two fails in a row bench a station (never deleted);
one success brings it back. Playing passes a benched station for its backup.

Rows of ``sandy_radio_health`` hold no person (`account_delete.NOT_ERASED`)::

    {_id: uuid, ok, fails_in_row, benched, ms_first_audio, codec, bitrate, url_now,
     checked_at, phone_dead}
"""
from __future__ import annotations

import concurrent.futures as cf
import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.db import get_db
from app.features import radio_store as R
from app.features import radio_stream

logger = logging.getLogger(__name__)

CHECK_HOURS = max(1, int(os.getenv("SANDY_RADIO_CHECK_HOURS", "6") or 6))
_PARALLEL = 6


def _targets() -> List[Dict[str, str]]:
    out = []
    for s in R.all_curated():
        out.append({"uuid": s["uuid"], "url": s["url"]})
        if s.get("backup_uuid"):
            out.append({"uuid": s["backup_uuid"], "url": s["backup_url"]})
    return out


def check_one(target: Dict[str, str], probe: Optional[Callable[[str], Dict[str, Any]]] = None,
              moved: Optional[Callable[[str], str]] = None) -> Dict[str, Any]:
    """One station checked and its row written: the row."""
    probe = probe or radio_stream.probe
    moved = moved or R.directory_link
    db = get_db()
    old = (db[R.HEALTH].find_one({"_id": target["uuid"]}) if db is not None else None) or {}
    url = old.get("url_now") or target["url"]
    got = probe(url)
    if not got.get("ok"):
        # Asked again by its uuid: a station that moved is played from where it is now. The
        # link kept is the directory's, never where it redirected to (those carry tokens).
        fresh = moved(target["uuid"])
        for again_url in (fresh, target["url"]):
            if again_url and again_url != url:
                again = probe(again_url)
                if again.get("ok"):
                    got, url = again, again_url
                    break
    fails = 0 if got.get("ok") else int(old.get("fails_in_row") or 0) + 1
    row = {"ok": bool(got.get("ok")), "fails_in_row": fails, "benched": fails >= R.BENCH_AFTER,
           "checked_at": datetime.now(timezone.utc)}
    if got.get("ok"):
        row.update({"ms_first_audio": got["ms_first_audio"], "codec": got.get("codec", ""),
                    "bitrate": got.get("bitrate", 0),
                    "url_now": url if url != target["url"] else None})
    else:
        row["error"] = got.get("error", "dead")
    if db is not None:
        try:
            db[R.HEALTH].update_one({"_id": target["uuid"]}, {"$set": row}, upsert=True)
        except PyMongoError as exc:
            logger.warning("[radio] health of %s not kept: %s", target["uuid"], exc)
    return {"_id": target["uuid"], **row}


def check_all(**kw: Any) -> Dict[str, int]:
    """Every curated station and backup checked: ``{checked, ok, benched}``."""
    targets = _targets()
    with cf.ThreadPoolExecutor(_PARALLEL) as pool:
        rows = list(pool.map(lambda t: check_one(t, **kw), targets))
    summary = {"checked": len(rows), "ok": sum(1 for r in rows if r["ok"]),
               "benched": sum(1 for r in rows if r["benched"])}
    logger.info("[radio] health: %s", summary)
    return summary


def note_phone_dead(uuid: str) -> None:
    """The phone found a curated station dead: counted on its row (each has one from its first
    check), for the owner's page. The check alone benches it."""
    db = get_db()
    if db is None or not uuid:
        return
    try:
        db[R.HEALTH].update_one({"_id": str(uuid)[:64]}, {"$inc": {"phone_dead": 1}})
    except PyMongoError as exc:
        logger.warning("[radio] phone's dead mark not kept: %s", exc)


def report() -> List[Dict[str, Any]]:
    """The owner's page: each curated station with its backup's health."""
    stations = R.all_curated()
    health = R.health_rows([u for s in stations for u in (s["uuid"], s.get("backup_uuid")) if u])

    def one(uuid: str) -> Dict[str, Any]:
        h = health.get(uuid) or {}
        at = h.get("checked_at")
        return {"ok": h.get("ok"), "benched": bool(h.get("benched")), "fails_in_row": h.get("fails_in_row", 0),
                "ms_first_audio": h.get("ms_first_audio"), "codec": h.get("codec", ""),
                "bitrate": h.get("bitrate", 0), "moved": bool(h.get("url_now")),
                "phone_dead": h.get("phone_dead", 0),
                "checked_at": at.isoformat() if isinstance(at, datetime) else ""}

    return [{"uuid": s["uuid"], "mood": R.mood_of(s["uuid"]), "name": s.get("name_en", ""),
             "name_ar": s.get("name_ar", ""), **one(s["uuid"]),
             "backup": {"uuid": s.get("backup_uuid", ""), **one(s.get("backup_uuid", ""))}}
            for s in stations]
