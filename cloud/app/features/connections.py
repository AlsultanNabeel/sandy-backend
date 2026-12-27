"""The outside services he connected to Sandy, each through the Model Context Protocol
(`integrations/mcp_client.py`), behind the `connections` switch.

`sandy_connections`, one row per service under its user (`scoped`):

  {key, name, url, era, status, tools, tools_at, auth, pending, connected_at}

`key` is a service of the list he picks from (`connections_list`), `CATALOGUE`'s among them (its
address, its sign-in and the tools we take from it are written here), or `x…` for one he typed the
address of. `auth` is his sign-in, {door, client,
tokens}, sealed with a key of its own for that account and that service (HKDF from
`SANDY_LTM_KEY`), so a row copied to another opens nothing; our own secret at a catalogue service
is never in it. `pending` is a sign-in he started and has not finished, `START_S` at most, sealed
the same way. Without the server's key nothing is connected.

A sign-in is finished only by the account that started it: the service sends his browser back to
the server, which hands the app the code, and the app gives it with his own session (`finish`):
a link someone else made can connect nothing to him, nor his service to them.

A service Sandy offered him has a row too, {key, offered_at, left?}, before he connects it and after
he disconnects it: she offers each once. `left` is one offered on a call, which waits for him in the app.

Which tools only read is ours to say for a catalogue service; for another, a tool is a read only
when the service marks it so, and everything else asks him first (`brain/tools_connections.py`).
Erased with the account and with a reset, the sign-ins ended at the services too.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote, urlsplit

from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from app import config
from app.brain.when import aware_utc
from app.db import get_db
from app.features import connections_list
from app.integrations import mcp_auth, mcp_client
from app.integrations.mcp_auth import Door
from app.integrations.mcp_client import McpError
from app.utils import flags
from app.utils.tenant_db import scoped, scoped_for
from app.utils.thread_pool import submit_background
from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

SWITCH = "connections"
COLLECTION = "sandy_connections"
ON, EXPIRED = "on", "expired"
READ, WRITE = "read", "write"
# The services he connects beside `CATALOGUE`'s, at most; a started sign-in's life; how old a kept tool list may be.
MAX_OWN = 20
START_S = 600
TOOLS_S = 24 * 3600
# A tool's own words and shape as kept, at most.
MAX_ABOUT = 1000
MAX_SHAPE = 16_000


class Service(NamedTuple):
    """A service that wants an app of ours: `setting` names its two values (`config.CONNECT_KEYS`)."""
    url: str
    setting: str
    door: Door
    reads: Tuple[str, ...]
    writes: Tuple[str, ...]
    headers: Dict[str, str] = {}
    page: Dict[str, str] = {}       # what its sign-in page wants beside the usual
    asks: bool = False              # it may ask him about a call itself
    links: Tuple[str, ...] = ()     # where a link to what a call made may lead
    named: Dict[str, str] = {}      # a field that holds an id, and the read that says whose it is


_GOOGLE = "https://www.googleapis.com/auth/calendar."
_GITHUB_READS = ("get_me", "list_issues", "issue_read", "search_issues", "list_pull_requests", "pull_request_read",
                 "search_pull_requests", "search_repositories", "get_file_contents", "list_commits")
_GITHUB_WRITES = ("issue_write", "add_issue_comment")

CATALOGUE: Dict[str, Service] = {
    "github": Service(
        url="https://api.githubcopilot.com/mcp/", setting="GITHUB",
        door=Door(issuer="https://github.com/login/oauth",
                  authorize="https://github.com/login/oauth/authorize",
                  trade="https://github.com/login/oauth/access_token", scopes=("offline_access",)),
        reads=_GITHUB_READS, writes=_GITHUB_WRITES,
        headers={"X-MCP-Tools": ",".join(_GITHUB_READS + _GITHUB_WRITES)}, links=("github.com",)),
    "google_calendar": Service(
        url="https://calendarmcp.googleapis.com/mcp/v1", setting="GOOGLE",
        door=Door(issuer="https://accounts.google.com",
                  authorize="https://accounts.google.com/o/oauth2/v2/auth",
                  trade="https://oauth2.googleapis.com/token", revoke="https://oauth2.googleapis.com/revoke",
                  scopes=(_GOOGLE + "events", _GOOGLE + "calendarlist.readonly", _GOOGLE + "events.freebusy")),
        reads=("list_calendars", "list_events", "search_events", "get_event", "suggest_time"),
        writes=("create_event", "update_event", "delete_event", "respond_to_event"),
        # Without both it gives no refresh token, and the sign-in ends within the hour.
        page={"access_type": "offline", "prompt": "consent"},
        asks=True, links=("google.com",), named={"eventId": "get_event"}),
    # A go-between: it posts to the Facebook, Instagram and other pages he linked there.
    "buffer": Service(
        url="https://mcp.buffer.com/mcp", setting="BUFFER",
        door=Door(issuer="https://auth.buffer.com", authorize="https://auth.buffer.com/auth",
                  trade="https://auth.buffer.com/token", resource="https://mcp.buffer.com/mcp",
                  scopes=("account:read", "posts:read", "posts:write", "assets:read", "assets:write",
                          mcp_auth.LASTING)),
        reads=("get_account", "list_channels", "get_channel", "list_posts", "get_post", "list_assets"),
        writes=("create_post", "edit_post", "delete_post", "upload_asset"),
        page={"prompt": "consent"},     # without it, no refresh token
        links=("buffer.com",), named={"channelId": "get_channel", "postId": "get_post"}),
}


def init_connections(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index([("user_id", 1), ("key", 1)], unique=True, background=True)
    except PyMongoError as exc:
        logger.warning("[connections] index skipped: %s", exc)


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def ready(key: str) -> bool:
    """Whether a service of the list can be connected on this server: our own app there set up,
    for one that needs it."""
    return (not _our_app(key) or all(config.CONNECT_KEYS[CATALOGUE[key].setting])) and bool(_base())


def _our_app(key: str) -> bool:
    """Whether a service is used as our own app there, whose id and secret are this server's."""
    return key in CATALOGUE


def _base() -> str:
    return config.SANDY_PUBLIC_URL.rstrip("/")


def back_url() -> str:
    return f"{_base()}/api/connections/callback"


def document_url() -> str:
    """The public document that says who we are to a service that has never met us."""
    return f"{_base()}/api/connections/client.json"


# ── The rows ──

def _coll():
    coll = scoped(get_db(), COLLECTION, bump=False)
    if coll is None:
        raise McpError("no_store")
    return coll


def _fernet(user_id: str, key: str):
    raw = os.getenv("SANDY_LTM_KEY", "").strip()
    if not raw or not user_id or not key:
        raise McpError("no_store")
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                   info=f"sandy-connection|{user_id}|{key}".encode()).derive(raw.encode())
    return Fernet(base64.urlsafe_b64encode(derived))


def _seal(value: Dict[str, Any], user_id: str, key: str) -> str:
    return _fernet(user_id, key).encrypt(json.dumps(value).encode()).decode()


def _open(sealed: Any, user_id: str, key: str) -> Dict[str, Any]:
    """What was sealed, or {} when it does not open (another key, another row's)."""
    from cryptography.fernet import InvalidToken
    try:
        found = json.loads(_fernet(user_id, key).decrypt(str(sealed or "").encode()))
    except (InvalidToken, ValueError):
        return {}
    return {**found, **({"door": Door(**found["door"])} if found.get("door") else {})}


def _kept(door: Door, client: Dict[str, str], **more: Any) -> Dict[str, Any]:
    return {"door": door._asdict(), "client": client, **more}


def _our(key: str, opened: Dict[str, Any]) -> Tuple[Door, Dict[str, str]]:
    """Where and as whom his sign-in is used: with our own app there, never what the row says."""
    if not _our_app(key):
        return opened["door"], opened["client"]
    service = CATALOGUE[key]
    client_id, secret = config.CONNECT_KEYS[service.setting]
    return service.door, {"id": client_id, "secret": secret, "how": "client_secret_post"}


def name_of(row: Dict[str, Any]) -> str:
    """The service's name as he reads it: the list's, or the host he typed."""
    return connections_list.name(row["key"]) if row["key"] in connections_list.by_key() else str(row.get("name") or "")


def rows() -> List[Dict[str, Any]]:
    """His connected services, whether their sign-in still works or not."""
    try:
        return list(_coll().find({"status": {"$in": [ON, EXPIRED]}}, {"auth": 0, "pending": 0})
                    .sort("connected_at", 1).limit(MAX_OWN + len(CATALOGUE)))
    except (PyMongoError, McpError):
        logger.warning("[connections] could not list the services", exc_info=True)
        return []


def find(service: str) -> Optional[Dict[str, Any]]:
    """The connected service he or the model named, by its key or its name."""
    wanted = str(service or "").strip().lower()
    known = connections_list.by_key()
    return next((r for r in rows() if wanted in (r["key"], name_of(r).lower(), *(
        connections_list.names(r["key"]) if r["key"] in known else ()))), None) if wanted else None


def shown(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"key": row["key"], "name": name_of(row), "status": row.get("status") or "", "own": row["key"] not in connections_list.by_key()}


def listed() -> List[Dict[str, Any]]:
    """His connected services."""
    mine = [shown(r) for r in rows()]
    for row in mine:
        if row["status"] == ON and pick_page(row["key"]):
            row["manage"] = pick_page(row["key"])
    return mine


# ── What she may see at GitHub: signing in gives her none of his private projects, nor writing in
# any, until he picks them on the app's own page there ──

PICK_CHECK_S = 3.0
# How long a sign-in with nothing picked is looked at again on each turn.
PICK_WAIT = timedelta(hours=1)


def pick_page(key: str) -> str:
    app = config.CONNECT_GITHUB_APP
    return f"https://github.com/apps/{app}/installations/new" if key == "github" and app else ""


def _nothing_picked(token: str) -> bool:
    """Whether he picked no project yet. False when GitHub does not say."""
    try:
        found = mcp_client.send("GET", "https://api.github.com/user/installations?per_page=1", within=PICK_CHECK_S,
                                headers={"Authorization": f"Bearer {token}",
                                         "Accept": "application/vnd.github+json"}).json()
    except McpError:
        return False
    return isinstance(found, dict) and found.get("total_count") == 0


def sees_project(row: Dict[str, Any], owner: str, repo: str) -> bool:
    """Whether GitHub lets her see this project at all: its «not found» says the same of a project
    she was not let into and of a wrong number in one she was."""
    try:
        return mcp_client.send("GET", f"https://api.github.com/repos/{quote(owner, safe='')}/{quote(repo, safe='')}",
                               within=PICK_CHECK_S, headers={
                                   "Authorization": f"Bearer {_tokens(row).get('access') or ''}",
                                   "Accept": "application/vnd.github+json"}).status == 200
    except McpError:
        return False


def waits_for_pick(row: Dict[str, Any]) -> bool:
    """Whether this service still waits for him to pick what she may see, looked at again for a while."""
    since = row.get("connected_at")
    if not row.get("pick") or not since or datetime.now(timezone.utc) - aware_utc(since) > PICK_WAIT:
        return False
    try:
        if _nothing_picked(_tokens(row).get("access") or ""):
            return True
        _write(row["key"], {"$unset": {"pick": ""}})
    except McpError:
        logger.warning("[connections] could not look at what he picked", exc_info=True)
    return False


def screen() -> Dict[str, Any]:
    """The app's screen: his connected services, those she offered on a call, and the whole list."""
    return {"services": listed(), "offered": [r["key"] for r in left()], "groups": [
        {**group, "services": [picked(key) for key in group["services"]]} for group in connections_list.groups()]}


def picked(key: str) -> Dict[str, Any]:
    """A service of the list as he picks it."""
    return {"key": key, "name": connections_list.name(key), "line": connections_list.line(key),
            "words": " ".join([*connections_list.names(key), connections_list.by_key()[key]["words"]]),
            "status": "off" if ready(key) else "not_ready"}


# ── Offering one ──

def offer(key: str, *, leave: bool = False) -> bool:
    """A service of the list offered to him; ``leave`` keeps it for him in the app. False when she
    offered it before, or he has it: once is all, whatever he said."""
    try:
        found = _coll().find_one({"key": key}, {"status": 1, "offered_at": 1}) or {}
    except PyMongoError as exc:
        raise McpError("no_store") from exc
    if found.get("status") or found.get("offered_at"):
        return False
    _write(key, {"$set": {"offered_at": datetime.now(timezone.utc), **({"left": True} if leave else {})}}, make=True)
    return True


def left() -> List[Dict[str, Any]]:
    """The services offered on a call that he has not answered."""
    try:
        found = list(_coll().find({"left": True}, {"key": 1, "offered_at": 1}).limit(MAX_OWN))
    except (PyMongoError, McpError):
        logger.warning("[connections] could not read the offers", exc_info=True)
        return []
    return [r for r in found if r["key"] in connections_list.by_key()]


def dismiss(key: str) -> None:
    """His no to one that waits in the app."""
    _write(str(key or ""), {"$unset": {"left": ""}})


# ── Connecting ──

def _own_key(url: str) -> str:
    return "x" + hashlib.sha256(url.encode()).hexdigest()[:16]


_OWN_KEY = re.compile(r"x[0-9a-f]{16}")


def _own_address(key: str) -> str:
    """Where a service he added by its address is; the key itself when he has none under it."""
    try:
        return str((_coll().find_one({"key": key}, {"url": 1}) or {}).get("url") or key)
    except PyMongoError as exc:
        raise McpError("no_store") from exc


def _hashed(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def _address(key: str) -> str:
    return CATALOGUE[key].url if key in CATALOGUE else connections_list.by_key()[key]["url"]


def start(wanted: str, language: str = "en") -> Dict[str, Any]:
    """A service connected (a key of the list, or the address of any other): {url} of the page
    he signs in on, or {connected} for one that asks no sign-in. McpError says why not."""
    wanted = str(wanted or "").strip()
    # One we know, whether he picked it or typed its address.
    wanted = next((k for k in connections_list.by_key() if _address(k).rstrip("/") == wanted.rstrip("/")), wanted)
    # His own by its key («sign in again»): its address.
    if _OWN_KEY.fullmatch(wanted):
        wanted = _own_address(wanted)
    era, name = "", ""
    if _our_app(wanted):
        key, url = wanted, CATALOGUE[wanted].url
        if not ready(key):
            raise McpError("not_ready")
        door, client = _our(key, {})
    else:
        known = wanted in connections_list.by_key()
        url = _address(wanted) if known else mcp_client.checked(wanted)
        key, name = (wanted, "") if known else (_own_key(url), urlsplit(url).hostname or "")
        if not _base():
            raise McpError("not_ready")
        _room_for(key)
        met = mcp_client.Client(url, language=language)
        try:
            era = met.meet()
            return {"connected": _connected(key, name, url, era, "", met.tools())}
        except McpError as exc:
            if exc.code != "sign_in":
                raise
            era = met.era
            door = mcp_auth.discover(url, exc.challenge)
            door = door._replace(scopes=connections_list.scopes(wanted) or door.scopes)
        client = mcp_auth.register(door, document_url(), back_url())
    state, verifier = mcp_auth.fresh()
    _keep_start(key, name, url, state, _kept(door, {} if _our_app(key) else client, verifier=verifier, era=era))
    # A door of OpenID gives a sign-in that lasts only when its page asks him for it.
    extra = CATALOGUE[key].page if _our_app(key) else (
        {"prompt": "consent"} if mcp_auth.LASTING in door.scopes else None)
    return {"url": mcp_auth.page(door, client, back=back_url(), state=state, verifier=verifier, extra=extra)}


def _write(key: str, update: Dict[str, Any], *, make: bool = False) -> None:
    """One change of the service's row. Only connecting makes one (``make``): a call that ends
    after he disconnected must not bring his sign-in back."""
    try:
        _coll().update_one({"key": key}, update, upsert=make)
    except PyMongoError as exc:
        raise McpError("no_store") from exc


def _room_for(key: str) -> None:
    """McpError(«too_many») for one more of his own services past `MAX_OWN`, after the sign-ins he
    left unfinished are cleared."""
    try:
        _coll().delete_many({"status": {"$exists": False}, "offered_at": {"$exists": False},
                             "pending.until": {"$lt": datetime.now(timezone.utc)}})
        if _coll().count_documents({"key": {"$nin": [key, *CATALOGUE]}, "$or": [
                {"status": {"$exists": True}}, {"pending": {"$exists": True}}]}) >= MAX_OWN:
            raise McpError("too_many")
    except PyMongoError as exc:
        raise McpError("no_store") from exc


def _keep_start(key: str, name: str, url: str, state: str, held: Dict[str, Any]) -> None:
    pending = {"state": _hashed(state), "until": datetime.now(timezone.utc) + timedelta(seconds=START_S),
               "held": _seal(held, current_user_id() or "", key)}
    # Its address too when the row is there: one she offered, or he let go, holds only its key.
    _write(key, {"$set": {"pending": pending, "name": name, "url": url}, "$setOnInsert": {"key": key}},
           make=True)


def _connected(key: str, name: str, url: str, era: str, auth: str, tools: List[Dict[str, Any]]) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    row = {"name": name, "url": url, "era": era, "status": ON, "auth": auth,
           "tools": _tools_kept(key, tools), "tools_at": now, "connected_at": now}
    _write(key, {"$set": row, "$unset": {"pending": "", "left": "", "pick": ""}, "$setOnInsert": {"key": key}},
           make=True)
    logger.info("[connections] %s connected, %d tools", key, len(row["tools"]))
    return shown({"key": key, **row})


def finish(state: str, code: str, issuer: str = "", language: str = "en") -> Dict[str, Any]:
    """His sign-in done, from his own session: the code for a token, and the service's tools."""
    try:
        row = _coll().find_one_and_update(
            {"pending.state": _hashed(str(state or "")), "pending.until": {"$gt": datetime.now(timezone.utc)}},
            {"$unset": {"pending": ""}}, return_document=ReturnDocument.BEFORE)
    except PyMongoError as exc:
        raise McpError("no_store") from exc
    if not row or not code:
        raise McpError("denied")
    key, user = row["key"], current_user_id() or ""
    held = _open(row["pending"].get("held"), user, key)
    if not held:
        raise McpError("denied")
    door, client = _our(key, held)
    if issuer != door.issuer if issuer else door.names_itself:
        # The answer came from another service than the one he was sent to.
        logger.warning("[connections] %s came back as another service", key)
        raise McpError("denied")
    tokens = mcp_auth.exchange(door, client, code=str(code), verifier=held["verifier"], back=back_url())
    auth = _seal(_kept(door, {} if _our_app(key) else client, tokens=tokens), user, key)
    met = _client(key, row["url"], tokens, held.get("era") or "", language)
    tools = met.tools()
    done = _connected(key, str(row.get("name") or ""), row["url"], met.era, auth, tools)
    if pick_page(key) and _nothing_picked(tokens["access"]):
        _write(key, {"$set": {"pick": True}})
        done["pick"] = pick_page(key)
    return done


def remove(key: str) -> bool:
    """The service disconnected: its row gone, and the sign-in ended there too, after he is
    answered. False when it was not connected."""
    try:
        row = _coll().find_one_and_delete({"key": str(key or "")})
    except PyMongoError as exc:
        raise McpError("no_store") from exc
    if row and row.get("auth"):
        submit_background(_end, row, current_user_id() or "", _label="connection-end")
    if row and row["key"] in connections_list.by_key():
        # He let it go: she does not offer it again.
        _write(row["key"], {"$set": {"offered_at": datetime.now(timezone.utc)}}, make=True)
    return bool(row and row.get("status"))


def end_for(user_id: str) -> None:
    """Every sign-in of the account ended at its service, as its rows are about to be erased."""
    his = scoped_for(get_db(), user_id, COLLECTION)
    if his is None:
        return
    # بلا سقف: a sign-in left out would stay open at its service.
    for row in his.find({"auth": {"$nin": ["", None]}}):
        submit_background(_end, row, user_id, _label="connection-end")


def _end(row: Dict[str, Any], user_id: str) -> None:
    try:
        opened = _open(row.get("auth"), user_id, row["key"])
        if not opened:
            return
        door, client = _our(row["key"], opened)
        if row["key"] == "github":
            # GitHub ends a sign-in on its own address, not the usual way.
            mcp_client.send("DELETE", f"https://api.github.com/applications/{client['id']}/grant",
                            within=mcp_auth.STEP_S, auth=(client["id"], client["secret"]),
                            json={"access_token": opened["tokens"]["access"]})
        else:
            mcp_auth.revoke(door, client, opened["tokens"])
    except McpError as exc:
        logger.warning("[connections] %s was not told the sign-in ended: %s", row["key"], exc)


# ── Its tools ──

# What a tool's fields are cut down by when they are too long to keep: words of a description,
# levels of fields inside fields.
_CUTS = ((300, 9), (80, 6), (0, 4), (0, 2))
_NOISE = {"pattern", "format", "additionalProperties", "minimum", "maximum", "minLength", "maxLength",
          "exclusiveMinimum", "exclusiveMaximum", "$schema", "examples"}


def _lighter(node: Any, words: int, deep: int) -> Any:
    """A tool's fields with less said of each; the names, the kinds and what is required stay."""
    if isinstance(node, list):
        return [_lighter(n, words, deep) for n in node]
    if not isinstance(node, dict):
        return node
    out: Dict[str, Any] = {}
    for name, value in node.items():
        if name == "properties" and isinstance(value, dict):
            if deep > 0:
                out[name] = {field: _lighter(spec, words, deep - 1) for field, spec in value.items()}
        elif name == "description":
            if words:
                out[name] = str(value)[:words]
        elif name not in _NOISE:
            out[name] = _lighter(value, words, deep)
    return out


def _shape(schema: Any) -> str:
    """A tool's fields as kept: whole when they fit in `MAX_SHAPE`, else lighter until they do."""
    text = json.dumps(schema or {}, ensure_ascii=False)
    for words, deep in _CUTS:
        if len(text) <= MAX_SHAPE:
            return text
        text = json.dumps(_lighter(schema, words, deep), ensure_ascii=False)
    return text if len(text) <= MAX_SHAPE else ""


def _tools_kept(key: str, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The tools as they are kept: ours to use of a catalogue service, and what is only a read."""
    service, out = CATALOGUE.get(key), []
    for t in tools:
        name, notes = t["name"], t.get("annotations")
        if service:
            if name not in service.reads + service.writes:
                continue
            reads = name in service.reads
        else:
            reads = isinstance(notes, dict) and notes.get("readOnlyHint") is True
        out.append({"name": name, "about": str(t.get("description") or "")[:MAX_ABOUT],
                    "does": READ if reads else WRITE, "shape": _shape(t.get("inputSchema"))})
    return out


def tools(row: Dict[str, Any], language: str = "en") -> List[Dict[str, Any]]:
    """The service's tools, asked for again once a day; the kept ones when it does not answer."""
    at = row.get("tools_at")
    if isinstance(at, datetime) and (datetime.now(timezone.utc) - aware_utc(at)).total_seconds() < TOOLS_S:
        return row.get("tools") or []
    try:
        found = _tools_kept(row["key"], _use(row, lambda c: c.tools(), language))
    except McpError as exc:
        if exc.code == "sign_in" or not row.get("tools"):
            raise
        logger.warning("[connections] %s did not list its tools: %s", row["key"], exc)
        return row["tools"]
    _write(row["key"], {"$set": {"tools": found, "tools_at": datetime.now(timezone.utc)}})
    return found


def call(row: Dict[str, Any], tool: Dict[str, Any], arguments: Dict[str, Any], *, language: str = "en",
         answered: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One tool of the service run, its result as it came (`mcp_client.Client.call`)."""
    shape = json.loads(tool.get("shape") or "{}")
    return _use(row, lambda c: c.call(tool["name"], arguments, schema=shape, answered=answered), language)


def _client(key: str, url: str, tokens: Dict[str, Any], era: str, language: str,
            within: float = mcp_client.CALL_S) -> mcp_client.Client:
    service = CATALOGUE.get(key)
    return mcp_client.Client(url, token=tokens.get("access") or "", era=era, language=language, within=within,
                             elicits=bool(service and service.asks), headers=dict(service.headers) if service else None)


def _use(row: Dict[str, Any], what, language: str) -> Any:
    """``what`` done with his sign-in, once more with a new one when the service says this one is
    over (it did nothing then). McpError(«sign_in») when he has to sign in again."""
    until = time.monotonic() + mcp_client.CALL_S
    tokens = _tokens(row)
    for last in (False, True):
        try:
            return what(_client(row["key"], row["url"], tokens, row.get("era") or "", language,
                                max(until - time.monotonic(), 1.0)))
        except McpError as exc:
            if exc.code != "sign_in":
                raise
            if last or not tokens:
                _expired(row["key"])
                raise
            tokens = _tokens(row, instead_of=tokens["access"])


def _expired(key: str) -> None:
    _write(key, {"$set": {"status": EXPIRED}})


_locks: Dict[Tuple[str, str], threading.Lock] = {}
_locks_lock = threading.Lock()


def _lock(user_id: str, key: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault((user_id, key), threading.Lock())


def _tokens(row: Dict[str, Any], instead_of: str = "") -> Dict[str, Any]:
    """The sign-in to use, renewed when it is ending or is the one the service refused
    (``instead_of``). {} for a service that asks none. One renewal at a time: a service that
    changes the refresh token with each use takes a second one for a theft and ends both."""
    user, key = current_user_id() or "", row["key"]
    with _lock(user, key):
        opened = _signed_in(user, key)
        if not opened:
            return {}
        tokens = opened["tokens"]
        if tokens["access"] != instead_of and not mcp_auth.ending(tokens):
            return tokens
        door, client = _our(key, opened)
        try:
            new = mcp_auth.refresh(door, client, tokens)
        except McpError as exc:
            if exc.code != "denied":
                raise
            # Another process may have renewed it a moment ago: its token is the one to use.
            kept = _signed_in(user, key).get("tokens") or tokens
            if kept["access"] != tokens["access"]:
                return kept
            _expired(key)
            raise McpError("sign_in") from exc
        _write(key, {"$set": {"auth": _seal(_kept(door, opened["client"], tokens=new), user, key)}})
        return new


def _signed_in(user: str, key: str) -> Dict[str, Any]:
    try:
        found = _coll().find_one({"key": key}, {"auth": 1, "status": 1}) or {}
    except PyMongoError as exc:
        raise McpError("no_store") from exc
    if found.get("status") != ON:
        raise McpError("sign_in")
    if not found.get("auth"):
        return {}
    opened = _open(found["auth"], user, key)
    if not opened:
        _expired(key)
        raise McpError("sign_in")
    return opened
