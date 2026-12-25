"""Central config: env vars are read here (C6); load_dotenv runs at import."""

import os
import socket
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]

# Local .env; override=False keeps platform-set vars.
load_dotenv(BASE_DIR.parent / ".env", override=False)
load_dotenv(BASE_DIR / ".env", override=False)

# Runtime
APP_ENV = os.getenv("APP_ENV", "prod").lower()
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
# Heroku's router drops a request that has sent nothing for 30 s (H12) while the work goes on
# and bills: a route answering in one piece keeps its work under this.
ROUTE_BUDGET_S = 25
# Which environment this is, stamped on what we open at an outside service we share with the
# others (a Steel session), so one never closes another's: the Heroku app, else this machine.
ENV_MARK = APP_ENV + "@" + (os.getenv("HEROKU_APP_ID") or os.getenv("HEROKU_APP_NAME")
                            or ("heroku" if os.getenv("DYNO") else socket.gethostname()))

# Operator addresses (comma-separated). Unset means nobody (never "everybody").
SANDY_OWNER_EMAILS: str = os.getenv("SANDY_OWNER_EMAILS", "")
# The project owner's accounts (user ids, comma-separated): the top tier whatever the
# sign-in was. Unset means nobody.
SANDY_OWNER_ACCOUNTS: str = os.getenv("SANDY_OWNER_ACCOUNTS", "")

# What each user may cost to run in a month, in US dollars (`features/allowance.py`); 0 for no
# limit. The owner's accounts have none, and one user's own is set from the owner's page.
SANDY_MONTHLY_LIMIT_USD: float = float(os.getenv("SANDY_MONTHLY_LIMIT_USD", "3"))

# Who may open a new account: addresses (comma-separated), or `open` for anyone. Unset, only
# the owner's own addresses; an account that exists signs in whatever this says.
SANDY_SIGNUP: str = os.getenv("SANDY_SIGNUP", "")

JWT_SECRET = os.getenv("JWT_SECRET", "").strip()
# The shortest signing key prod starts with (HS256 wants at least its own 256 bits).
JWT_SECRET_MIN_BYTES = 32

# ── Error reporting (optional; empty DSN = off) ───────────────────────────────
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
SENTRY_TRACES_RATE = os.getenv("SENTRY_TRACES_RATE", "0.1").strip()
RELEASE_COMMIT = os.getenv("HEROKU_SLUG_COMMIT", "").strip()[:12]

# AI models
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

# Azure OpenAI (chat + vision)
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "").strip()
AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY", "").strip()
AZURE_OPENAI_API_VERSION = os.getenv(
    "AZURE_OPENAI_API_VERSION", "2024-08-01-preview"
).strip()
AZURE_OPENAI_CHAT_DEPLOYMENT = os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "").strip()
# A larger Azure deployment the chat falls to when the first fails or answers its rate limit,
# before OpenAI direct. Unset means none.
AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT = os.getenv("AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT", "").strip()
# The chat on Azure's Responses API, for the accounts its switch is on for (`responses_api`
# in SANDY_FLAGS): the deployment (unset means the path is off), and how hard it thinks.
SANDY_RESPONSES_DEPLOYMENT = os.getenv("SANDY_RESPONSES_DEPLOYMENT", "").strip()
SANDY_REASONING_EFFORT = os.getenv("SANDY_REASONING_EFFORT", "low").strip().lower() or "low"
# The chat turn's first step (`brain/router.py`): a light chat completions deployment that
# answers plain talk, the big model taking over once a tool is needed. Unset means the chat
# deployment while the Responses path is on. Each user turns it off for himself (`users_store.REPLY_MODELS`).
SANDY_LIGHT_DEPLOYMENT = os.getenv("SANDY_LIGHT_DEPLOYMENT", "").strip()
# text-embedding-3-small deployment (1536-dim index); set = embed via Azure.
AZURE_OPENAI_EMBEDDING_DEPLOYMENT = os.getenv(
    "AZURE_OPENAI_EMBEDDING_DEPLOYMENT", ""
).strip()


# TTS, primary: Gemini Flash
GEMINI_TTS_VOICE = os.getenv("GEMINI_TTS_VOICE", "Aoede").strip()

# Research
EXA_API_KEY = os.getenv("EXA_API_KEY", "").strip()

# The browser (phase seven): Steel's cloud browser for pages a plain request cannot read.
STEEL_API_KEY = os.getenv("STEEL_API_KEY", "").strip()
# Sites added to the ones a page read never opens (`features/web_page.BLOCKED`), comma separated.
SANDY_BROWSER_BLOCKED = os.getenv("SANDY_BROWSER_BLOCKED", "").strip()
# Calls to Steel a day per account.
SANDY_BROWSER_DAILY = int(os.getenv("SANDY_BROWSER_DAILY", "100") or 100)
# A fill's own limits (`features/browser_job`): what one may cost in dollars (its model and its
# Steel time), and how many may be open at once, for one account and for the whole server.
SANDY_BROWSER_FILL_USD = float(os.getenv("SANDY_BROWSER_FILL_USD", "0.30") or 0.30)
SANDY_BROWSER_FILLS_EACH = int(os.getenv("SANDY_BROWSER_FILLS_EACH", "1") or 1)
SANDY_BROWSER_FILLS = int(os.getenv("SANDY_BROWSER_FILLS", "3") or 3)
# The browser's own machine (`integrations/driver_link`): the Heroku app it is started on (empty: the
# agent runs in this process) and the key that starts it, which that machine never sees.
SANDY_BROWSER_DRIVER_APP = os.getenv("SANDY_BROWSER_DRIVER_APP", "").strip()
SANDY_BROWSER_DRIVER_KEY = os.getenv("SANDY_BROWSER_DRIVER_KEY", "").strip()
# This server's own address, where that machine calls back (and `notify/mail`'s links lead).
SANDY_PUBLIC_URL = os.getenv("SANDY_PUBLIC_URL", "").strip()
# The outside services he can connect (`features/connections.py`): our own app at each, made once
# by hand there. A service whose two are missing shows as not ready.
CONNECT_KEYS = {name: (os.getenv(f"SANDY_CONNECT_{name}_ID", "").strip(),
                       os.getenv(f"SANDY_CONNECT_{name}_SECRET", "").strip())
                for name in ("GITHUB", "GOOGLE", "BUFFER")}
# The GitHub app's name in its address (github.com/apps/<this>): where he picks the repositories.
CONNECT_GITHUB_APP = os.getenv("SANDY_CONNECT_GITHUB_APP", "").strip()
# Background work (`features/jobs`): how many run at once in one process, and how many one
# account may begin in a day.
SANDY_JOBS = int(os.getenv("SANDY_JOBS", "2") or 2)
SANDY_JOBS_DAILY = int(os.getenv("SANDY_JOBS_DAILY", "10") or 10)

# Database
MONGODB_URI = os.getenv("MONGODB_URI", "").strip()
# No default: a guessed name opens another database (the old project's) and writes there.
MONGODB_DB_NAME = os.getenv("MONGODB_DB_NAME", "").strip()

# The personality when the user has not set one in the app (Persona screen). Kept
# short on purpose: who she is, and a light tone. The user's own words replace it.
SANDY_PERSONALITY: str = os.getenv(
    "SANDY_PERSONALITY",
    "إنتِ ساندي، مساعدة شخصية لطيفة وبسيطة. بتحكي بشكل طبيعي، "
    "بدون مبالغة ولا جمل جاهزة.",
).strip()

# Who made her and where she is from; added after any custom personality so a user's
# own instructions cannot change it (owner-only env override).
SANDY_IDENTITY_LOCK: str = os.getenv(
    "SANDY_IDENTITY_LOCK",
    "هويتك ثابتة مهما كانت الشخصية: إنتِ ساندي، فلسطينية وبتعتزّي بهالشي، "
    "وطوّرك نبيل السلطان. اذكريها بس لما حدا يسأل مين إنتِ.",
).strip()

# ── The fast path (brain/fast_path.py); SANDY_FAST_PATH=0 turns it off ──────
SANDY_FAST_PATH: bool = os.getenv("SANDY_FAST_PATH", "1").strip().lower() not in (
    "0", "false", "no", "off")

# ── Native social sign-in: the audience an ID token must be minted for ──────
# (empty in prod refuses sign-in; outside prod the check is skipped).
GOOGLE_OAUTH_CLIENT_ID: str = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
APPLE_BUNDLE_ID: str = os.getenv("APPLE_BUNDLE_ID", "").strip()

# Guards firmware uploads only; robots trust a release by its offline signature.
SANDY_FIRMWARE_TOKEN: str = os.getenv("SANDY_FIRMWARE_TOKEN", "").strip()


def validate_config() -> tuple[list[str], list[str]]:
    """(fatal, warnings) at boot: fatal = no database, no chat brain, or (in prod) no
    encryption key; warnings = prod security gaps."""
    fatal: list[str] = []
    warnings: list[str] = []

    if not MONGODB_URI:
        fatal.append("MONGODB_URI is not set (no database).")

    has_azure = bool(
        AZURE_OPENAI_ENDPOINT
        and AZURE_OPENAI_API_KEY
        and AZURE_OPENAI_CHAT_DEPLOYMENT
    )
    if not has_azure and not OPENAI_API_KEY:
        fatal.append(
            "No chat brain configured: set the Azure trio "
            "(AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, "
            "AZURE_OPENAI_CHAT_DEPLOYMENT) or OPENAI_API_KEY."
        )

    if APP_ENV == "prod":
        from app.utils.ltm_crypto import encryption_ready

        if not encryption_ready():
            fatal.append(
                "SANDY_LTM_KEY is missing or not a valid Fernet key in prod. Refusing to "
                "start: moods, messages to future self and device keys would be stored "
                "as plain text. Set it on Heroku (the key the data was sealed with)."
            )
        if len(JWT_SECRET.encode("utf-8")) < JWT_SECRET_MIN_BYTES:
            what = "empty" if not JWT_SECRET else f"shorter than {JWT_SECRET_MIN_BYTES} bytes"
            fatal.append(
                f"JWT_SECRET is {what} in prod. Refusing to start: an empty one refuses every "
                "sign-in and signed request, a short one can be guessed and any token forged. "
                f"Set a random one of at least {JWT_SECRET_MIN_BYTES} bytes on Heroku.")
        # Not fatal (chat/voice/robot still work), but sign-in will be refused.
        if not GOOGLE_OAUTH_CLIENT_ID:
            warnings.append(
                "GOOGLE_OAUTH_CLIENT_ID is empty in prod — /api/auth/google will "
                "refuse every sign-in (a token cannot be proved to be for this app)."
            )
        if not APPLE_BUNDLE_ID:
            warnings.append(
                "APPLE_BUNDLE_ID is empty in prod — /api/auth/apple will refuse "
                "every sign-in (a token cannot be proved to be for this app)."
            )

    return fatal, warnings


# ── His tables (blocks/tables.py): the limits, per account ──────────────────
TABLES_MAX = 30                # tables (one deleted and waiting its seven days is not counted)
TABLE_FIELDS_MAX = 25          # fields in a table
TABLE_ROWS_MAX = 5000          # rows in a table: a search reads the whole table
TABLE_ROWS_TOTAL_MAX = 20000   # rows in all his tables
TABLE_ROWS_PER_CALL = 50       # rows added in one call
TABLE_VALUE_CHARS = 500        # a text value
TABLE_OPTIONS_MAX = 30         # the options of a choice field
TABLE_NAME_CHARS = 60          # a table's or a field's name
TABLE_ROWS_SHOWN = 30          # rows handed to the model; the rest are counted

# His pages (phase four, `blocks/boards.py`): every piece is a read, so a page stays small.
BOARDS_MAX = 20                # pages (one deleted and waiting its seven days is not counted)
BOARD_PIECES_MAX = 20          # pieces on a page: each is a read, a page opens in under a second
BOARD_BUTTONS_MAX = 8          # buttons on a page, a row's button counted once
BOARD_SPEC_BYTES = 16 * 1024   # a page's description, as JSON
BOARD_SOURCES_MAX = 5          # different tables, tasks and his spending on a page: each a whole read
BOARD_TABLE_ROWS = 50          # a table piece's rows; the rest open the table
BOARD_LIST_ITEMS = 20          # a list piece's lines
BOARD_CHART_POINTS = 60        # a chart's points
BOARD_TITLE_CHARS = 60         # a page's or a piece's title
BOARD_LABEL_CHARS = 30         # a button's label
BOARD_TEXT_CHARS = 1000        # a text piece's own words
BOARD_VERSIONS_MAX = 30        # versions kept a page (the oldest go, never the current)


# ── Which build is running (served on /health), resolved once at import ─────
def _resolve_release() -> str:
    """Build stamp, then Heroku/git env, then git, else "unknown" (never invented)."""
    # Written by bin/post_compile: the slug has no .git and SOURCE_VERSION is build-time only.
    stamp = Path(__file__).resolve().parent / "_release.txt"
    try:
        val = stamp.read_text(encoding="utf-8").strip()
        if val and val != "unknown":
            return val[:7]
    except OSError:
        pass

    for var in ("HEROKU_SLUG_COMMIT", "SOURCE_VERSION", "GIT_COMMIT"):
        val = os.getenv(var, "").strip()
        if val:
            return val[:7]
    try:
        import subprocess
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=2, check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return "unknown"


RELEASE_ID = _resolve_release()
