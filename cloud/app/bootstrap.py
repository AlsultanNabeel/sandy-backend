"""One-time, idempotent startup: the runtime (Mongo, stores), then config
check, Sentry, indexes and the schedulers.

Nothing connects at *import* time, so the package imports in a test with no
credentials; the entrypoints call `init_runtime()` then `bootstrap()`.
"""

import logging

from app.utils.redact import redact

logger = logging.getLogger(__name__)

# Third-party loggers that are noisy by default
_QUIET_LOGGERS = (
    "pymongo",
    "pymongo.topology",
    "pymongo.serverSelection",
    "pymongo.connection",
    "pymongo.command",
    "httpx",
    "httpcore",
    "urllib3",
    # The browser's libraries: their INFO lines carry Steel's connect address (`browser_cdp`).
    "cdp_use",
    "browser_use",
    "bubus",
    # Logs every audio frame at DEBUG; pinned to WARNING.
    "websockets",
    "websockets.client",
    "websockets.protocol",
    "apscheduler",
    "openai",
    "openai._base_client",
    "google",
    "google.auth",
    "google.api_core",
    "asyncio",
)

_initialized = False

def _redacting_factory(make):
    """Every log record, from any library to any handler (the console, Sentry), made without what
    `utils/redact` hides: Steel's connect address has its key in it (`browser_cdp`)."""
    def factory(*args, **kwargs):
        record = make(*args, **kwargs)
        if getattr(record, "redacted", False):
            return record
        try:
            text = record.getMessage()
        except (TypeError, ValueError):
            return record
        clean = redact(text)
        if clean != text:
            record.msg, record.args = clean, ()
        record.redacted = True
        return record
    factory.redacting = True
    return factory


def install_redaction() -> None:
    """Once per process: every log record made from now on is redacted (`_redacting_factory`)."""
    if not getattr(logging.getLogRecordFactory(), "redacting", False):
        logging.setLogRecordFactory(_redacting_factory(logging.getLogRecordFactory()))


def configure_logging(log_level: str = "INFO") -> None:
    """Set up root logger. Safe to call multiple times."""
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    install_redaction()
    logger.debug("[Bootstrap] Logging configured at %s level", log_level)


def init_runtime() -> None:
    """Connect Mongo, register it on `app.db`, create the stores' indexes.
    Idempotent."""
    global _initialized
    if _initialized:
        return
    # Before any connection: a staging server wired to production (or the reverse) stops here.
    from app.utils import env_guard

    env_guard.check_settings()
    from app.config import MONGODB_DB_NAME, MONGODB_URI
    from app.db import configure
    from app.api.voice_ws.inbox import init_inbox
    from app.features.browser_store import init_browser_jobs
    from app.features.idle_life import init_idle_life
    from app.features.jobs import init_jobs
    from app.features.people_store import init_people_store
    from app.features.radio_store import init_radio_store
    from app.features.robot_events import init as init_robot_events
    from app.features.monitor import init as init_monitor
    from app.features.face_events import init_face_events
    from app.features.browser_forms import init_browser_forms
    from app.features.browser_sites import init_browser_sites
    from app.features.connections import init_connections
    from app.features.device_store import init_device_store
    from app.features.focus_store import init_focus_store
    from app.features.listen_store import init_listen_store
    from app.features.node_store import init_node_store
    from app.features.photo_album import init_photo_album
    from app.features.push_tokens_store import init_push_tokens_store
    from app.features.rules_store import init_rules_store
    from app.features.suggestions_store import init_suggestions_store
    from app.features.scene_store import init_scene_store
    from app.features.skill_store import init_skill_store
    from app.features.speaker_id import init_speaker_store
    from app.features.trace_store import init_trace_store
    from app.features.allowance import init_allowance
    from app.features.usage_store import init_usage_store
    from app.features.users_store import init_users_store
    from app.integrations.mongodb_store import init_mongo_connection

    _client, mongo_db = init_mongo_connection(MONGODB_URI, MONGODB_DB_NAME)
    # The database's own mark, before any store writes to it.
    env_guard.check(mongo_db)
    # Every store reads the one handle through app.db.get_db().
    configure(mongo_db)
    for init in (init_users_store, init_speaker_store, init_photo_album, init_focus_store,
                 init_scene_store, init_device_store, init_node_store, init_usage_store,
                 init_push_tokens_store, init_trace_store, init_browser_sites, init_connections, init_browser_forms,
                 init_browser_jobs, init_skill_store, init_rules_store, init_suggestions_store,
                 init_listen_store, init_jobs, init_inbox, init_people_store, init_face_events,
                 init_radio_store, init_robot_events, init_idle_life, init_monitor,
                 init_allowance):
        init(mongo_db)
    _initialized = True
    logger.debug("[Bootstrap] runtime initialized")


def _attachments_expiry(mongo_db) -> None:
    from app.features.attachments import ensure_expiry

    ensure_expiry(mongo_db)


def ensure_indexes() -> None:
    """Create every boot-time index independently (on the raw handle, before any tenant)."""
    import pymongo

    from app.db import get_db
    from app.features.focus_store import ensure_one_active

    mongo_db = get_db()
    if mongo_db is None:
        return

    # One failure must not skip the rest.
    index_jobs = [
        ("sandy_pending_state.updated_at_ttl", lambda: mongo_db.sandy_pending_state.create_index(
            "updated_at", expireAfterSeconds=60 * 60, background=True
        )),
        # صفّ لكل (مستأجر، نسخة) بيتراكم؛ القديم ما حدا بيسأل عنه.
        ("sandy_prompt_cache.created_at_ttl",
         lambda: mongo_db.sandy_prompt_cache.create_index(
             "created_at", expireAfterSeconds=60 * 60 * 24 * 30, background=True
         )),
        # Clips of a voice being learned: gone when the window ends, even if the robot
        # never speaks again to find it over.
        ("sandy_voice_enroll.until_ttl", lambda: mongo_db.sandy_voice_enroll.create_index(
            "until", expireAfterSeconds=0, background=True
        )),
        # A stop no turn took (it came after the reply ended) holds reply text; a day is
        # far past the ten minutes one is honoured for.
        ("turn_stops.at_ttl", lambda: mongo_db.turn_stops.create_index(
            "at", expireAfterSeconds=60 * 60 * 24, background=True
        )),
        # A download reads a release's chunks in order.
        ("sandy_firmware_chunks.version+n", lambda: mongo_db.sandy_firmware_chunks.create_index(
            [("version", 1), ("n", 1)], background=True
        )),
        # Attachments are kept thirty days (older rows get thirty from the first boot).
        ("sandy_attachments.expire_at_ttl", lambda: _attachments_expiry(mongo_db)),
        # What one account's files take, summed at every upload (`storage_cap`).
        ("sandy_attachments.user_id", lambda: mongo_db.sandy_attachments.create_index(
            [("user_id", 1)], background=True
        )),
        # The fill that holds a Steel session still open at boot (`browser_job`).
        ("sandy_browser_jobs.steel_id", lambda: mongo_db.sandy_browser_jobs.create_index(
            [("steel_id", 1)], background=True
        )),
        # رموز إثبات الحضور للربط — خمس دقايق وبتروح لحالها.
        ("node_pair_challenges.expires_at_ttl",
         lambda: mongo_db.node_pair_challenges.create_index(
             "expires_at", expireAfterSeconds=0, background=True
         )),
        ("node_pair_challenges.node_tenant",
         lambda: mongo_db.node_pair_challenges.create_index(
             [("node_id", 1), ("tenant", 1)], unique=True, background=True
         )),
        # The conversation list and search.
        ("conversations.user_id+updated_at", lambda: mongo_db.conversations.create_index(
            [("user_id", 1), ("updated_at", -1)], background=True
        )),
        # the active session and history
        ("sandy_focus.user_id+state+started_at", lambda: mongo_db.sandy_focus.create_index(
            [("user_id", 1), ("state", 1), ("started_at", -1)], background=True
        )),
        # A task's results: its own list, what he has not seen, what a channel still holds.
        ("sandy_task_results.user_id+task_id+at", lambda: mongo_db.sandy_task_results.create_index(
            [("user_id", 1), ("task_id", 1), ("at", -1)], background=True
        )),
        ("sandy_task_results.user_id+seen+at", lambda: mongo_db.sandy_task_results.create_index(
            [("user_id", 1), ("seen", 1), ("at", -1)], background=True
        )),
        ("sandy_task_results.held", lambda: mongo_db.sandy_task_results.create_index(
            [("email", 1), ("user_id", 1)], background=True,
            partialFilterExpression={"email": "held"}
        )),
        # one active session per user (a double tap made two)
        ("sandy_focus.one_active", lambda: ensure_one_active(mongo_db)),
        # the minute's sweep for phases that are over, across accounts
        ("sandy_focus.state+phase_ends_at", lambda: mongo_db.sandy_focus.create_index(
            [("state", 1), ("phase_ends_at", 1)], background=True
        )),
        # focus stats by day
        ("sandy_focus.user_id+state+ended_at", lambda: mongo_db.sandy_focus.create_index(
            [("user_id", 1), ("state", 1), ("ended_at", 1)], background=True
        )),
    ]
    for label, job in index_jobs:
        try:
            # Longer than a request's call: an index on a grown collection is built whole.
            with pymongo.timeout(120):
                job()
        except Exception as exc:  # noqa: BLE001 — external call edge (Mongo)
            logger.warning("[Bootstrap] create_index %s failed: %s", label, exc)


def bootstrap(app_env: str = "prod") -> None:
    """Run all one-time startup tasks (app_env: 'dev'|'prod')."""
    from app.config import LOG_LEVEL, validate_config

    configure_logging(LOG_LEVEL)

    fatal, warnings = validate_config()
    for msg in warnings:
        logger.warning("[Bootstrap] config warning: %s", msg)
    if fatal:
        for msg in fatal:
            logger.error("[Bootstrap] config error: %s", msg)
        raise RuntimeError("Sandy cannot start: " + "; ".join(fatal))

    # First, so the first failure is reported. No-op without SENTRY_DSN.
    try:
        from app.integrations.error_tracking import init_error_tracking

        init_error_tracking()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[Bootstrap] error tracking failed to start: %s", exc)

    try:
        ensure_indexes()
    except Exception as exc:
        logger.warning("[Bootstrap] Mongo index setup failed: %s", exc)

    # The Atlas vector index is made on Atlas's time, never boot's.
    from app.blocks import vector_index
    from app.db import get_db

    if get_db() is not None:
        vector_index.ensure_in_background(get_db())

    # ── Periodic jobs: one worker per machine (kernel file lock) ─────────────
    # Per-day / per-timer claims still make them safe across dynos.
    from app.utils.process_leader import claim_leadership

    if claim_leadership("schedulers"):
        # Daily push nudge — stays idle until APNs is configured (paid Apple keys).
        try:
            from app.db import get_db
            from app.services.nudge_scheduler import start_nudge_scheduler
            start_nudge_scheduler(get_db())
        except Exception as exc:
            logger.warning("[Bootstrap] nudge scheduler start failed: %s", exc)

        # sandy_schedules — reminders, scene reverts, nudges — once a minute.
        try:
            from app.blocks import init_blocks
            from app.db import get_db
            from app.services.schedule_runner import start_schedule_runner
            init_blocks(get_db())
            if not start_schedule_runner(get_db()):
                logger.error("[Bootstrap] the schedule runner did not start: no reminder will ring")
        except Exception:
            logger.exception("[Bootstrap] schedule runner start failed: no reminder will ring")

    # Every worker: the Steel sessions it holds are closed before it ends (a restart, a deploy),
    # and as it boots those no live process of ours holds are closed at once.
    from app.features.browser_sessions import close_on_exit, close_orphans
    from app.utils.thread_pool import submit_background

    close_on_exit()
    submit_background(close_orphans, _label="browser_orphans")
    # And every robot's socket it holds is told `restart` before the graceful timeout.
    from app.utils.stopping import watch_signals
    watch_signals()

    logger.debug("[Bootstrap] Startup complete (env=%s)", app_env)
