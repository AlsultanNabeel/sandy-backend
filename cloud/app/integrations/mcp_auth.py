"""The sign-in to an outside service that speaks the Model Context Protocol: OAuth 2.1, as the
protocol asks for it (2026-07-28). `features/connections.py` keeps what this returns, sealed.

  discover   where the service signs people in, read from the service itself (`Door`)
  register   who we are there: an id kept in the server's settings, else our own public document,
             else asked for on the spot
  page       the page he signs in on, with PKCE, the service named (`resource`) and a state
  exchange   the code he came back with, for a token; `refresh` for a new one; `revoke` ends it

Everything read here comes from an outside address, so each one goes through `mcp_client.send`
(https, public, no redirect), and what comes back is checked before it is used.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import time
from typing import Any, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote, urlencode, urlsplit

from app.integrations.mcp_client import Answer, McpError, checked, send

# One request of the sign-in; a token about to end is refreshed this long before.
STEP_S = 7.0
EARLY_S = 120
# The scope that brings a refresh token.
LASTING = "offline_access"
_PARAM = re.compile(r'([a-z_]+)\s*=\s*(?:"([^"]*)"|([^\s,]+))', re.I)


class Door(NamedTuple):
    """Where a service signs people in."""
    issuer: str
    authorize: str
    trade: str                      # where a code, or a refresh token, is traded for a token
    revoke: str = ""
    register: str = ""
    by_document: bool = False       # it takes our public document's address as our id
    names_itself: bool = False      # it always says who it is on the way back (`iss`)
    scopes: Tuple[str, ...] = ()
    resource: str = ""
    how: str = "none"               # how an app says who it is there, when it registers


def _get(url: str) -> Any:
    try:
        answer = send("GET", url, within=STEP_S, headers={"Accept": "application/json"})
    except McpError as exc:
        if exc.code == "bad_url":
            raise
        return None
    found = answer.json() if answer.status == 200 else None
    return found if isinstance(found, dict) else None


def _challenged(challenge: str) -> Dict[str, str]:
    return {k.lower(): a or b for k, a, b in _PARAM.findall(challenge or "")}


def _covers(resource: str, url: str) -> bool:
    """Whether the service a document speaks for is the one at ``url``: the same host, and the
    same path or one above it."""
    a, b = urlsplit(resource), urlsplit(url)
    above, path = a.path.rstrip("/"), b.path.rstrip("/")
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower()) and (
        path == above or path.startswith(above + "/"))


def _metadata(issuer: str) -> Optional[Dict[str, Any]]:
    parts = urlsplit(issuer)
    root, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    places = [f"{root}/.well-known/oauth-authorization-server{path}",
              f"{root}/.well-known/openid-configuration{path}"]
    if path:
        places.append(f"{root}{path}/.well-known/openid-configuration")
    for place in places:
        found = _get(place)
        # A document that speaks for another issuer is not this one's.
        if found and str(found.get("issuer") or "").rstrip("/") == issuer.rstrip("/"):
            return found
    return None


def _strings(value: Any) -> List[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def discover(url: str, challenge: str = "") -> Door:
    """The door of the service at ``url``; McpError(«no_door») when it says none we can use."""
    said = _challenged(challenge)
    parts = urlsplit(url)
    root, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    places = [said["resource_metadata"]] if said.get("resource_metadata") else []
    places += [f"{root}/.well-known/oauth-protected-resource{path}", f"{root}/.well-known/oauth-protected-resource"]
    about = next((d for d in (_get(p) for p in dict.fromkeys(places)) if d), None) or {}
    resource = str(about.get("resource") or "")
    if resource and not _covers(resource, url):
        raise McpError("no_door")
    # A service of the older protocol signs people in itself.
    issuer = (_strings(about.get("authorization_servers")) or [root])[0]
    found = _metadata(issuer)
    if not found or "S256" not in _strings(found.get("code_challenge_methods_supported")):
        raise McpError("no_door")
    scopes = said["scope"].split() if said.get("scope") else _strings(about.get("scopes_supported"))
    if LASTING in _strings(found.get("scopes_supported")) and LASTING not in scopes:
        # The service asks only for what it needs; without this one the sign-in ends within the hour.
        scopes = [*scopes, LASTING]
    optional = {name: str(found.get(key) or "") for name, key in (
        ("revoke", "revocation_endpoint"), ("register", "registration_endpoint"))}
    hows = _strings(found.get("token_endpoint_auth_methods_supported"))
    how = next((h for h in ("none", "client_secret_post", "client_secret_basic") if h in hows or not hows), "")
    if not how:
        raise McpError("no_door")
    return Door(issuer=str(found["issuer"]),
                authorize=checked(str(found.get("authorization_endpoint") or "")),
                trade=checked(str(found.get("token_endpoint") or "")),
                **{name: checked(at) if at else "" for name, at in optional.items()},
                by_document=how == "none" and found.get("client_id_metadata_document_supported") is True, how=how,
                names_itself=found.get("authorization_response_iss_parameter_supported") is True,
                scopes=tuple(scopes), resource=resource or url)


def about_us(document_url: str, back: str) -> Dict[str, Any]:
    """What we say of ourselves to a service that has never met us: our public document."""
    return {"client_id": document_url, "client_name": "Sandy", "redirect_uris": [back],
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "token_endpoint_auth_method": "none"}


def register(door: Door, document_url: str, back: str) -> Dict[str, str]:
    """Our id there: {id, secret, how}; McpError(«no_door») when it takes no one new."""
    if not door.register:
        if door.by_document:
            return {"id": document_url, "secret": "", "how": "none"}
        raise McpError("no_door")
    asked = {k: v for k, v in about_us(document_url, back).items() if k != "client_id"}
    asked["token_endpoint_auth_method"] = door.how
    found = send("POST", door.register, within=STEP_S, json=asked,
                 headers={"Accept": "application/json"}).json()
    if not isinstance(found, dict) or not isinstance(found.get("client_id"), str):
        # Some take our document but register only the apps they know.
        return register(door._replace(register=""), document_url, back)
    secret = str(found.get("client_secret") or "")
    how = str(found.get("token_endpoint_auth_method") or ("client_secret_basic" if secret else "none"))
    return {"id": found["client_id"], "secret": secret, "how": how}


def fresh() -> Tuple[str, str]:
    """(state, verifier) of one sign-in."""
    return secrets.token_urlsafe(32), secrets.token_urlsafe(48)


def page(door: Door, client: Dict[str, str], *, back: str, state: str, verifier: str,
         extra: Optional[Dict[str, str]] = None) -> str:
    """The address of the page he signs in on."""
    hashed = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    asked = {"response_type": "code", "client_id": client["id"], "redirect_uri": back, "state": state,
             "code_challenge": hashed, "code_challenge_method": "S256"}
    if door.scopes:
        asked["scope"] = " ".join(door.scopes)
    if door.resource:
        asked["resource"] = door.resource
    return f"{door.authorize}{'&' if '?' in door.authorize else '?'}{urlencode({**asked, **(extra or {})})}"


def _tokens(answer: Answer, before: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """{access, refresh, until} of a token answer; McpError(«denied») for a no (the code or the
    refresh token is not good any more), «busy» for one that may pass."""
    found = answer.json()
    if not isinstance(found, dict) or answer.status >= 500 or answer.status == 429:
        raise McpError("busy")
    access = found.get("access_token")
    if answer.status >= 400 or not isinstance(access, str) or not access:
        raise McpError("denied", said=str(found.get("error") or ""))
    if str(found.get("token_type") or "bearer").lower() != "bearer":
        raise McpError("denied")
    try:
        lasts = float(found.get("expires_in") or 0)
    except (TypeError, ValueError):
        lasts = 0.0
    return {"access": access, "refresh": str(found.get("refresh_token") or (before or {}).get("refresh") or ""),
            "until": time.time() + lasts if lasts else 0.0}


def _post(url: str, client: Dict[str, str], form: Dict[str, str]) -> Answer:
    kwargs: Dict[str, Any] = {"data": {**form, "client_id": client["id"]}}
    if client.get("how") == "client_secret_basic":
            kwargs = {"data": form, "auth": (quote(client["id"], safe=""), quote(client["secret"], safe=""))}
    elif client.get("secret"):
        kwargs["data"]["client_secret"] = client["secret"]
    try:
        return send("POST", url, within=STEP_S, headers={"Accept": "application/json"}, **kwargs)
    except McpError as exc:
        raise McpError("unreachable") if exc.code == "unsure" else exc


def _named(door: Door) -> Dict[str, str]:
    return {"resource": door.resource} if door.resource else {}


def exchange(door: Door, client: Dict[str, str], *, code: str, verifier: str, back: str) -> Dict[str, Any]:
    return _tokens(_post(door.trade, client, {"grant_type": "authorization_code", "code": code,
                                              "redirect_uri": back, "code_verifier": verifier, **_named(door)}))


def refresh(door: Door, client: Dict[str, str], tokens: Dict[str, Any]) -> Dict[str, Any]:
    if not tokens.get("refresh"):
        raise McpError("denied")
    return _tokens(_post(door.trade, client, {"grant_type": "refresh_token", "refresh_token": tokens["refresh"],
                                              **_named(door)}), tokens)


def ending(tokens: Dict[str, Any]) -> bool:
    """Whether the token is over, or about to be."""
    return bool(tokens.get("until")) and time.time() > float(tokens["until"]) - EARLY_S


def revoke(door: Door, client: Dict[str, str], tokens: Dict[str, Any]) -> None:
    """The sign-in ended at the service too, where it has a way to."""
    token = tokens.get("refresh") or tokens.get("access")
    if door.revoke and token:
        _post(door.revoke, client, {"token": token})
