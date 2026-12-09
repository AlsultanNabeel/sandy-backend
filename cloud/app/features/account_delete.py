"""Erase a person completely (Apple requires in-app account deletion).

The collection list is written out on purpose: a new collection must be added
here, or its data survives deletion. It still names the pre-blocks collections
nothing writes any more, until they are dropped: their rows are still someone's.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)

# Deleted by `$or` on user_id and chat_id: some stores scope on chat_id.
_BY_USER: List[str] = [
    "sandy_nodes",
    "sandy_devices",
    "sandy_tasks",
    "sandy_reminders",
    "sandy_shopping",
    "sandy_habits",
    "sandy_expenses",
    "sandy_journal",
    "sandy_reading",
    "sandy_focus",
    "sandy_scenes",
    "sandy_scene_timers",
    "sandy_goals",
    "sandy_brainstorms",
    "sandy_memories",
    "sandy_voiceprints",
    "sandy_push_tokens",
    "sandy_future_messages",
    "sandy_shared_content",
    "sandy_daily_nudge",
    "sandy_session_state",
    "sandy_pending_state",
    "sandy_activity",
    "sandy_usage",
    "memory",
    "sandy_facts",
    "sandy_conversations",
    "sandy_context_metadata",
    "sandy_vector_index",
    "sandy_books",
    "sandy_reading_sessions",
    "sandy_reading_meta",
    "sandy_habit_log",
    "sandy_focus_meta",
    "sandy_photos",
    "sandy_gifts",
    "sandy_bs_pending",
    "sandy_evals",
    "sandy_state",
    "sandy_nudge_locks",
    "sandy_usage_daily",
    "sandy_usage_rl",
    "sandy_traces",
    "sandy_active_user_profile",
    # Cached voice prompt: holds the user's name and lists verbatim.
    "sandy_prompt_cache",
    # Chat threads (no `sandy_` prefix).
    "conversations",
    # The blocks (§2.12); the app writes them since /api/entries|items|schedules.
    "sandy_entries",
    "sandy_items",
    "sandy_schedules",
    # A task's memory of what it saw, and what it found (`blocks/tasks.py`, `notify`).
    "sandy_task_state",
    "sandy_task_results",
    # The sites Sandy may open, his level and sealed sign-in on each (`features/browser_sites.py`).
    "sandy_browser_sites",
    # His fills, a day each (`features/browser_job.py`).
    "sandy_browser_jobs",
    # Each site's form map, for his next fill there (`features/browser_forms.py`).
    "sandy_browser_forms",
    # His skills notebook and every version of each skill (`features/skill_store.py`).
    "sandy_skills", "sandy_skill_versions",
    # What was deleted or changed in the blocks, kept seven days for undo.
    "sandy_changes",
    # The log of what happened to his data, and his count in it (`blocks/events.py`).
    "sandy_events", "sandy_event_seq",
    # His rules, phase five (`features/rules_store.py`).
    "sandy_rules",
    # What she offers to do on her own, and the day's offer count (`features/suggestions_store.py`).
    "sandy_suggestions",
    # His tables and their rows (`blocks/tables.py`).
    "sandy_tables", "sandy_table_rows",
    # His pages, their versions and his presses of their buttons (`blocks/boards.py`).
    "sandy_boards", "sandy_board_versions", "sandy_board_presses",
    # What she heard in listening mode, as text (`features/listen_store.py`).
    "sandy_listen",
    # His background work and what waits to be said of it on his call (phase nine).
    "sandy_jobs", "sandy_call_inbox",
    # The people he talks about (`features/people_store.py`).
    "sandy_people",
    # His radio: what plays, where, his favourite station (`features/radio_store.py`).
    "sandy_radio",
    # Chat attachments and the images Sandy drew (bytes inline).
    "sandy_attachments",
    # Notes sent from Profile › Support.
    "sandy_feedback",
    # The chat send ledger: a reply kept ten minutes against a resend.
    "agent_turns",
]

# What «Reset my data» keeps: the counters (a reset is not a new daily allowance) and the
# push tokens (notifications would stop until the app registered again). The robot and its
# devices stay unless asked (`keep_nodes`).
_KEPT_ON_RESET = frozenset({"sandy_push_tokens", "sandy_usage", "sandy_usage_daily",
                            "sandy_usage_rl"})

# Every field of a `sandy_users` row, and what a reset does with it. A field in neither
# fails `tests/test_reset_keeps_the_account.py`.
USER_ROW_KEPT = frozenset({
    "_id", "provider", "provider_sub", "email", "password_hash",   # how they sign in
    "name", "picture",          # the sign-in provider's, never read by Sandy
    "locale", "timezone", "language", "created_at", "last_seen_at",
    "subscription", "token_gen",
    "notify_links",     # when confirmation links went: a reset does not lift their daily limit
})
USER_ROW_FORGOTTEN = frozenset({
    "onboarding",       # preferred name, interests, notes, daily-question answers
    "persona", "budget", "city", "notifications",
    "notify_email",     # where a task's results are emailed (`notify/mail.py`)
    "stopped_at",       # the emergency stop (`features/stop_all.py`)
    "skills_auto",      # a draft skill may turn on by itself (`features/skill_store.py`)
    "routine_scanned",  # the night his routines were last read (`features/routines.py`)
    "listen_consent_at",  # she told him once that others should know she listens (phase eight)
    "brief_told",       # when his day's brief was last given (`features/day_brief.py`)
})

# Keyed by `_id` = the user's id, with no user field.
_BY_ID: List[str] = [
    # Raw clips of the owner's voice while «صوتي» learns it.
    "sandy_voice_enroll",
]

# Keyed by `_id` = "<user>:<thread>", with no user field.
_BY_ID_PREFIX: List[str] = [
    # A reply stopped midway, with the text shown so far.
    "turn_stops",
]

# STM docs are keyed "<thread>:<user>" and also carry user_id; both are cleared.
_STM = "sandy_stm"


# Collections no account deletion touches, each with why. Every collection the code opens
# is erased or named here (`tests/test_every_collection_is_erased_or_excused.py`).
NOT_ERASED: Dict[str, str] = {
    "sandy_auth": "sign-in attempt counters keyed by email and address, gone in their window",
    "sandy_device_keys": "a board's own key, keyed by device; unpairing (done first) revokes it",
    "node_pair_challenges": "pairing proofs keyed by node, five minutes then TTL",
    "sandy_env": "the server's own environment mark (prod or staging), not a person's",
    "node_sightings": "boards nobody paired, keyed by board, a day then TTL; no person in it",
    "broker_logins_to_revoke": "released boards' broker logins, keyed by board, for the "
                               "owner to revoke; goes when the login leaves the table",
    "node_pending_erase": "a released board's erase it still owes, keyed by board; it must "
                          "outlive the account that released it, thirty days then TTL",
    "sandy_firmware": "firmware releases, the same for every board",
    "sandy_firmware_chunks": "firmware release bytes, the same for every board",
    "sandy_runtime": "process settings (the live voice model), no person in it",
    "sandy_voice_hellos": "signed voice hellos seen, keyed by board, kept for their replay "
                          "window then TTL; no person in it",
    "sandy_voice_calls": "an account's live call lease, renewed by the call's heartbeat and "
                         "gone by TTL within 30 s of the call ending",
    "sandy_radio_health": "whether each curated radio station plays, keyed by station; public "
                          "stations' health, nobody's data",
}


def _id_forms(user_id: str) -> List[Any]:
    """Every type this id appears in; legacy docs store the owner's id as an int."""
    forms: List[Any] = [user_id]
    if user_id.isdigit():
        forms.append(int(user_id))
    return forms


# GridFS photo bytes have no user field; removed via each sandy_photos row's grid_id.
_PHOTO_BUCKET = "sandy_photo_files"


def _erase_photo_blobs(db, forms: List[Any]) -> int:
    """Delete this user's GridFS photo files (chunks first); returns how many."""
    # بلا سقف: a capped read would leave photos behind.
    ids = [row["grid_id"] for row in db["sandy_photos"].find(
        {"$or": [{"user_id": {"$in": forms}}, {"chat_id": {"$in": forms}}]},
        {"grid_id": 1}) if row.get("grid_id") is not None]
    if not ids:
        return 0
    db[f"{_PHOTO_BUCKET}.chunks"].delete_many({"files_id": {"$in": ids}})
    return db[f"{_PHOTO_BUCKET}.files"].delete_many({"_id": {"$in": ids}}).deleted_count


def _erase(user_id: str, names: List[str]) -> Dict[str, Any]:
    """Clear `names` plus STM for one user. Shared by wipe and delete so they can't drift."""
    from app.db import get_db

    user_id = (user_id or "").strip()
    if not user_id:
        return {"ok": False, "error": "no_user"}
    db = get_db()
    if db is None:
        return {"ok": False, "error": "no_store"}

    # His browser's sessions close before their rows go (Steel would keep them a quarter hour).
    from app.features import browser_job
    try:
        browser_job.stop_for(user_id)
    except (PyMongoError, RuntimeError, OSError):
        logger.warning("[delete] the browser's sessions were not closed for %s", user_id, exc_info=True)

    forms = _id_forms(user_id)
    removed: Dict[str, int] = {}
    names = list(names)
    if "sandy_photos" in names:
        try:
            n = _erase_photo_blobs(db, forms)
            if n:
                removed[_PHOTO_BUCKET] = n
        except PyMongoError as exc:
            logger.warning("[erase] photo files failed for %s: %s", user_id, exc)
            removed[_PHOTO_BUCKET] = -1
            # The rows are the only way back to the bytes: kept, the next try finishes.
            names.remove("sandy_photos")
    for name in names:
        try:
            r = db[name].delete_many(
                {"$or": [{"user_id": {"$in": forms}},
                         {"chat_id": {"$in": forms}}]})
            if r.deleted_count:
                removed[name] = r.deleted_count
        except PyMongoError as exc:
            logger.warning("[erase] %s failed for %s: %s", name, user_id, exc)
            removed[name] = -1

    for name in _BY_ID:
        try:
            r = db[name].delete_many({"_id": {"$in": [str(f) for f in forms]}})
            if r.deleted_count:
                removed[name] = r.deleted_count
        except PyMongoError as exc:
            logger.warning("[erase] %s failed for %s: %s", name, user_id, exc)
            removed[name] = -1

    for name in _BY_ID_PREFIX:
        try:
            r = db[name].delete_many({"_id": {"$regex": f"^{re.escape(user_id)}:"}})
            if r.deleted_count:
                removed[name] = r.deleted_count
        except PyMongoError as exc:
            logger.warning("[erase] %s failed for %s: %s", name, user_id, exc)
            removed[name] = -1

    try:
        r = db[_STM].delete_many({"user_id": {"$in": forms}})
        n = r.deleted_count
        r2 = db[_STM].delete_many(
            {"key": {"$regex": f":{re.escape(user_id)}$"}})
        n += r2.deleted_count
        if n:
            removed[_STM] = n
    except PyMongoError as exc:
        logger.warning("[erase] stm failed for %s: %s", user_id, exc)
        removed[_STM] = -1

    # Web chat transcript is keyed by `_id` only.
    try:
        r = db["web_chat_history"].delete_one({"_id": f"web_chat_{user_id}"})
        if r.deleted_count:
            removed["web_chat_history"] = r.deleted_count
    except PyMongoError as exc:
        logger.warning("[erase] web chat history failed for %s: %s", user_id, exc)
        removed["web_chat_history"] = -1

    logger.info("[erase] %s cleared: %s", user_id, removed)
    # A partial erase is not ok: the caller must not then delete the account row.
    if any(n < 0 for n in removed.values()):
        return {"ok": False, "error": "partial", "removed": removed}
    return {"ok": True, "removed": removed}


def _forget_profile(user_id: str, result: Dict[str, Any]) -> None:
    """The person on the account row goes; the account stays. Marks `result` partial on failure."""
    from app.db import get_db
    from app.features.users_store import fresh_onboarding

    db = get_db()
    if db is None or result.get("error") in ("no_user", "no_store"):
        return
    try:
        db["sandy_users"].update_one({"_id": user_id}, {
            "$set": {"onboarding": fresh_onboarding()},
            "$unset": {f: "" for f in USER_ROW_FORGOTTEN if f != "onboarding"}})
    except PyMongoError as exc:
        logger.warning("[erase] profile not forgotten for %s: %s", user_id, exc)
        result.setdefault("removed", {})["sandy_users"] = -1
        result.update(ok=False, error="partial")


def wipe_account_data(user_id: str, keep_nodes: bool = True) -> Dict[str, Any]:
    """Clear everything the account holds but keep the account (and, by default, its robot)."""
    names = [n for n in _BY_USER if n not in _KEPT_ON_RESET
             and not (keep_nodes and n in ("sandy_nodes", "sandy_devices"))]
    r = _erase(user_id, names)
    _forget_profile(user_id, r)
    # The rows went around the scoped stores, so nothing moved the voice instruction's
    # version: every worker would keep the cached one with the erased facts in it.
    from app.utils.tenant_version import bump_for, mark_corrected

    mark_corrected(user_id)
    bump_for(user_id)
    return r


def revoke_sessions(user_id: str) -> bool:
    """A delete's first step: every token of the account dies now, on this worker at
    once and on the others within the minute their kept answer lives."""
    from app.api.auth_handlers import forget_generation
    from app.features.users_store import move_token_generation

    moved = move_token_generation(user_id)
    forget_generation(user_id)
    return moved


def delete_account(user_id: str) -> Dict[str, Any]:
    """Remove every trace of one person; returns per-collection counts."""
    r = _erase(user_id, _BY_USER)
    if not r.get("ok"):
        return r
    removed: Dict[str, int] = r["removed"]

    from app.db import get_db
    db = get_db()

    # Account row last, so a failure above leaves a user who can retry.
    try:
        db["sandy_users"].delete_one({"_id": user_id})
        removed["sandy_users"] = 1
    except PyMongoError as exc:
        logger.warning("[delete] user row failed for %s: %s", user_id, exc)
        return {"ok": False, "error": "partial", "removed": removed}

    # The cache stamp is keyed by id, not a scope field.
    from app.utils.tenant_version import forget

    forget(user_id)
    # Its tokens stop at once on this worker, within a minute on the others.
    from app.api.auth_handlers import forget_generation

    forget_generation(user_id)
    try:
        from app.api.voice_ws.tools import clear_instruction_cache

        clear_instruction_cache()
    except Exception:  # noqa: BLE001
        logger.debug("[delete] voice instruction cache not cleared", exc_info=True)

    logger.info("[delete] account %s erased: %s", user_id, removed)
    return {"ok": True, "removed": removed}
