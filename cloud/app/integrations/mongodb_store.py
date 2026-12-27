"""MongoDB connection setup."""

import logging
import time
from typing import Any, Optional, Tuple

import certifi
from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError
from pymongo.monitoring import TopologyListener

from app.config import APP_ENV

logger = logging.getLogger(__name__)

# Without a db every store returns empty defaults. Fine locally; in prod refuse to boot.
_NO_DB_IN_PROD = (
    "No database connection in prod. Refusing to start: the app would serve "
    "empty reads and silently discard every write. See the error above."
)

# A database address and no name: there is no right name to guess, and a wrong one is a
# database that answers, empty or someone else's.
_NO_DB_NAME = (
    "MONGODB_DB_NAME is not set. Refusing to start: it names the database to use "
    "(on Heroku a config var, the same as MONGODB_URI), and there is no default."
)


SERVER_SELECTION_MS = 5000
CALL_MS = 20000
# The boot's first ping is tried this many times: a cold cluster can take longer than one wait.
_BOOT_PINGS = 3
# With every server gone this long, a call waits only this: enough to see one that came back.
_GONE_WAIT_S = 0.3


class _Watch(TopologyListener):
    """How long a call may wait for a server. `timeoutMS` would let each wait its whole 20 s
    (the driver then ignores `serverSelectionTimeoutMS`), and a request asks several times: so
    with every server gone, all of them share one SERVER_SELECTION_MS from when it went."""

    def __init__(self) -> None:
        self.gone_since: Optional[float] = None

    def opened(self, event) -> None:
        pass

    def closed(self, event) -> None:
        pass

    def description_changed(self, event) -> None:
        servers = event.new_description.server_descriptions().values()
        if any(s.server_type_name != "Unknown" for s in servers):
            self.gone_since = None
        elif self.gone_since is None:
            self.gone_since = time.monotonic()

    def wait_s(self) -> float:
        whole = SERVER_SELECTION_MS / 1000
        if self.gone_since is None:
            return whole
        return max(_GONE_WAIT_S, whole - (time.monotonic() - self.gone_since))

    def holds(self, client: Any) -> None:
        """From now on ``client`` waits no longer than this says, nor past a call's own time."""
        topology = getattr(client, "_topology", None)
        if not hasattr(topology, "get_server_selection_timeout"):
            logger.error("[MongoDB] this driver has no wait to shorten: a call waits its whole time")
            return
        its_own = topology.get_server_selection_timeout
        topology.get_server_selection_timeout = lambda: min(its_own(), self.wait_s())


def _connect_mongo(uri: str) -> Any:
    base_kwargs = {
        # Every request waits this long for a server when the cluster is unreachable (`_Watch`):
        # short, so it fails in time instead of holding its thread past Heroku's 30 s.
        "serverSelectionTimeoutMS": SERVER_SELECTION_MS,
        "connectTimeoutMS": 20000,
        # The whole of one call: the wait for a free connection, the answer, and its retries. The
        # socket's own limit bounded each try alone, so a slow spell queued requests for ever.
        "timeoutMS": CALL_MS,
        "retryWrites": True,
        # Held for one call at a time, never for a request: the 48 gunicorn threads (half of them
        # sockets), the turns' own, the pools and the schedulers share them; one that finds none
        # free waits inside `timeoutMS`.
        "maxPoolSize": 50,
        # Kept open so a call's first reads (several side by side) do not each wait on a new
        # TLS handshake (1.6 s seen with 1). The cost: the pool is per server, so 4 x each
        # replica-set member x 2 workers stay open, each a socket and its TLS buffers (well
        # under 1 MB together a worker), and they count against the cluster's connection cap.
        "minPoolSize": 4,
        "appname": "sandy-heroku-agent",
    }
    watch = _Watch()
    client = MongoClient(uri, tls=True, tlsCAFile=certifi.where(), event_listeners=[watch],
                         **base_kwargs)
    for attempt in range(1, _BOOT_PINGS):
        try:
            client.admin.command("ping")
            break
        except ServerSelectionTimeoutError:
            logger.warning("[MongoDB] no server yet (try %d of %d)", attempt, _BOOT_PINGS)
    else:
        client.admin.command("ping")
    watch.holds(client)
    return client


def init_mongo_connection(
    mongodb_uri: str, mongodb_db_name: str
) -> Tuple[Optional[Any], Optional[Any]]:
    """(mongo_client, mongo_db), or (None, None) outside prod."""
    if not mongodb_uri:
        logger.error("[MongoDB] MONGODB_URI is not set")
        if APP_ENV == "prod":
            raise RuntimeError(_NO_DB_IN_PROD)
        logger.warning("[MongoDB] APP_ENV=%s — starting with no database", APP_ENV)
        return None, None
    if not (mongodb_db_name or "").strip():
        logger.error("[MongoDB] MONGODB_DB_NAME is not set")
        raise RuntimeError(_NO_DB_NAME)

    try:
        mongo_client = _connect_mongo(mongodb_uri)
        mongo_db = mongo_client[mongodb_db_name]
        logger.info("[MongoDB] connected (db=%s)", mongodb_db_name)
        return mongo_client, mongo_db

    except Exception as connect_error:
        # Never retry without certificate validation.
        logger.error("[MongoDB] connection failed: %s", connect_error)
        logger.error(
            "[MongoDB] Hint: check Atlas Network Access allowlist and URI credentials"
        )
        if APP_ENV == "prod":
            # Crash the worker; Heroku's restart is the retry.
            raise RuntimeError(_NO_DB_IN_PROD) from connect_error
        logger.warning("[MongoDB] APP_ENV=%s — starting with no database", APP_ENV)
        return None, None
