"""Guard: a person's rows are reached through their account's scope, and nowhere else unnoticed.

Per-tenant data goes through ``app.utils.tenant_db`` (``scoped``, or ``scoped_for`` when the
caller names the account; ``test_tenant_isolation.py`` runs every such store through the isolation
contract). A few functions open such a collection raw: they act on every account (a sweep, a
robot's own link, the owner's page), or key on something that is the account already. Each is
named below, by function, with the reason.

The whole of ``cloud/app`` is read (``collections_in_code``), so a NEW raw access, in a new file or
in one named here, fails until somebody decides: route it through the scope (the common case), or
name it here with a line saying why. Collections with no person in them
(``account_delete.NOT_ERASED``) and index creation are free.
"""
from collections_in_code import opened

from app.features.account_delete import NOT_ERASED

# file -> (the functions that may, why)
ALLOWED_RAW = {
    # ── Keyed on the account itself, on every call ──
    "features/users_store.py": ("collection", "the account table itself"),
    "features/usage_store.py": ("_counted within_minute_limit _add_seconds take_browser_call refund "
                                "_seconds_today check_and_record", "counters, _id '<user>:<date>'"),
    "features/allowance.py": ("set_limit everyone add _row notice",
                              "counters, _id '<user>:<month>'; the owner's page reads all"),
    "features/speaker_id.py": ("start_enrollment enrollment_progress add_enrollment_clip _save_profile "
                               "_verification_on _print_row get_profile_vector", "a voiceprint, _id = the user"),
    "brain/pending.py": ("save claim load waiting", "_id '<user>:<thread>' and a chat_id filter"),
    "brain/stm.py": ("_stm_collection", "key '<thread>:<user>', or a user_id filter"),
    "brain/stops.py": ("request take _poll", "_id '<user>:<thread>'"),
    "api/voice_ws/tools.py": ("_shared_get _shared_put _shared_latest tenant_uses_voice",
                              "the cached instruction, _id and user_id the account's"),
    "utils/tenant_version.py": ("_coll", "cache stamps, _id = the user"),
    "features/push_tokens_store.py": ("_coll", "_id = the phone's token, which moves between accounts; "
                                      "reads are by user_id"),
    "api/voice_ws/inbox.py": ("_coll", "a line for his call: taken by user_id, and swept for everyone"),
    "features/storage_cap.py": ("used", "file sizes, by the ids his own photo rows hold"),
    "features/account_delete.py": ("_erase _erase_photo_blobs", "erases one account by its id"),
    "services/nudge_scheduler.py": ("_claim_daily_lock", "_id 'send:<user>:<day>'"),
    # ── The robot speaks for itself, before any account is known: keyed on its id ──
    "features/node_store.py": ("pair_precheck pair_node get_node_any_tenant owner_of ingest_status set_last_ir "
                               "_keep_erase", "a robot's row, by node_id"),
    "features/device_keys.py": ("register_factory_key reopen_enrolment", "whose robot this is, by node_id"),
    "features/ir_learn.py": ("captured", "a robot's captured code, by node_id, then as its owner"),
    "features/robot_events.py": ("record", "a robot's event, written with its owner's id"),
    # ── Work over every account: finds whose turn it is, then goes on in that account's scope ──
    "features/idle_life.py": ("tick", "the robots that are on"),
    "features/ota_night.py": ("tick", "the robots that are on"),
    "features/monitor.py": ("_open _close _told_now _backup_at _robot_state robots_gone report tick",
                            "the server's own alerts, and the robots gone quiet"),
    "features/focus_store.py": ("users_with_phase_over ensure_one_active", "whose phase ended; doubles closed before the index"),
    "features/radio_store.py": ("sweep", "radios left playing"),
    "features/listen_store.py": ("finish_stale init_listen_store", "listening left open; the indexes"),
    "features/jobs.py": ("sweep", "jobs whose worker is gone"),
    "features/browser_job.py": ("_admitted", "how many fills run on the whole server"),
    "features/browser_sessions.py": ("_release _cut close_orphans sweep", "sessions whose holder is gone, by job id"),
    "features/routines.py": ("_claim accounts_to_scan", "whose routines to read tonight: ids only"),
    "features/trace_store.py": ("_raw", "the owner's traces and cost pages"),
    "notify/__init__.py": ("users_with_held", "who has a result waiting"),
    "services/schedule_runner.py": ("users_with_due", "who has something due"),
    # ── At boot, or for indexes ──
    "api/conversations_api.py": ("_coll _turns", "makes the indexes, then the account's scope"),
    "features/chat_lines.py": ("_lines", "makes the indexes, then the account's scope"),
    "blocks/changes.py": ("init_changes_store", "makes the indexes"),
    "blocks/vector_index.py": ("ensure", "makes the search index"),
    "features/attachments.py": ("ensure_expiry", "dates the rows that have no expiry"),
    "features/photo_album.py": ("init_photo_album", "opens the files' bucket"),
}


def _allowed():
    return {(file, function) for file, (functions, _why) in ALLOWED_RAW.items()
            for function in functions.split()}


def _raw():
    return {(o.file, o.function): (o.name, o.line) for o in opened()
            if o.raw and not o.index_only and o.name not in NOT_ERASED
            and not o.file.startswith("utils/tenant_db")}


def test_no_new_raw_access_to_a_person_s_rows():
    new = {f"{file}:{line} {function}": name for (file, function), (name, line) in _raw().items()
           if (file, function) not in _allowed()}
    assert not new, (
        f"raw (non-scoped) access to collections that hold people's rows: {new}. Go through "
        "app.utils.tenant_db (scoped, scoped_for), or name the function in ALLOWED_RAW with why.")


def test_every_allowance_is_still_used():
    stale = _allowed() - set(_raw())
    assert not stale, f"ALLOWED_RAW names functions that no longer open anything raw: {sorted(stale)}"


def test_the_reader_tells_raw_from_scoped():
    """Or the guard would pass by seeing nothing."""
    ways = {}
    for o in opened():
        ways.setdefault(o.name, set()).add(o.raw)
    assert ways["sandy_rules"] >= {False} and ways["sandy_photos"] >= {False, True}
    assert ways["sandy_users"] == {True}
