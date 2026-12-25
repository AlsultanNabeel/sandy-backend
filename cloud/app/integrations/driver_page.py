"""A machine's way to its page: Steel's DevTools socket carried over ours, with Steel's key kept here.

Every command passes `refused` first: only what browser-use needs to read a page and act on it
(`ALLOWED`), so no cookie, no file, no saved password and no hand on the gate's own blocking. What
comes back passes `carried`: a request's cookies and sign-in headers are taken out of it. The gate
stands behind it on its own connection, unchanged: this is one lock more, not instead of it.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# browser-use 0.13.14's own commands for the actions a fill has (`browser_agent.EXCLUDED` off).
ALLOWED = frozenset(f"{domain}.{name}" for domain, names in {
    "Accessibility": ("getFullAXTree",),
    "Browser": ("getVersion", "grantPermissions", "setDownloadBehavior"),
    "DOM": ("describeNode", "discardSearchResults", "enable", "focus", "getAttributes", "getBoxModel",
            "getContentQuads", "getDocument", "getFrameOwner", "getNodeForLocation", "getSearchResults",
            "performSearch", "pushNodesByBackendIdsToFrontend", "querySelector", "querySelectorAll", "resolveNode",
            "scrollIntoViewIfNeeded"),
    "DOMSnapshot": ("captureSnapshot",),
    "Emulation": ("setDeviceMetricsOverride",),
    "Input": ("dispatchKeyEvent", "dispatchMouseEvent", "insertText", "synthesizeScrollGesture"),
    "Log": ("enable",),
    "Network": ("enable",),
    "Page": ("addScriptToEvaluateOnNewDocument", "captureScreenshot", "enable", "getFrameTree", "getLayoutMetrics",
             "getNavigationHistory", "handleJavaScriptDialog", "navigate", "navigateToHistoryEntry", "reload",
             "removeScriptToEvaluateOnNewDocument", "setLifecycleEventsEnabled"),
    "Runtime": ("callFunctionOn", "enable", "evaluate", "getProperties", "releaseObject", "runIfWaitingForDebugger"),
    "Target": ("activateTarget", "attachToTarget", "closeTarget", "createTarget", "getTargetInfo", "getTargets",
               "setAutoAttach", "setDiscoverTargets"),
}.items() for name in names)
# Told of a request apart from the request itself, cookies and all: never carried.
_NEVER = ("Network.requestWillBeSentExtraInfo", "Network.responseReceivedExtraInfo")
_SECRET_HEADERS = frozenset({"cookie", "set-cookie", "authorization", "proxy-authorization"})
# What a machine sends is commands; what a page answers may be the whole of a large one.
IN_BYTES, OUT_BYTES = 4 * 1024 * 1024, 200 * 1024 * 1024
OPEN_S, CLOSE_S, POLL_S = 20, 2, 0.5


def _once(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    """An object whose every key is there once: of a key given twice we would judge one value, and
    the browser might obey the other."""
    said = dict(pairs)
    if len(said) != len(pairs):
        raise ValueError("a key twice")
    return said


def refused(raw: Any) -> Optional[str]:
    """What a command that may not go is answered with; None when it goes."""
    try:
        said = json.loads(raw, object_pairs_hook=_once)
        method, number = said.get("method"), said.get("id")
    except (TypeError, ValueError, AttributeError):
        return json.dumps({"error": {"code": -32700, "message": "bad command"}})
    if method in ALLOWED:
        return None
    logger.warning("[driver] the browser's machine asked for %r: refused", str(method)[:60])
    return json.dumps({"id": number, "error": {"code": -32601, "message": "not allowed"},
                       **({"sessionId": said["sessionId"]} if said.get("sessionId") else {})})


def carried(raw: str) -> Optional[str]:
    """What the machine is given of a message of the browser's; None for what it never is. The
    answers to its own commands go as they are (a page's snapshot is large, and is not read here)."""
    if raw.startswith('{"id"'):
        return raw
    said = json.loads(raw)
    if said.get("method") in _NEVER:
        return None
    if str(said.get("method") or "").startswith("Network."):
        return json.dumps(_bare(said), ensure_ascii=False)
    return raw


def _bare(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _bare(v) for k, v in value.items() if k.lower() not in _SECRET_HEADERS}
    return [_bare(v) for v in value] if isinstance(value, list) else value


def relay(ws: Any, url: str, over: threading.Event) -> None:
    """Carries a run's page between its machine (``ws``) and the browser at ``url`` until ``over``
    or either end closes: nothing goes to the page once ``over`` is set."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    from app.bootstrap import install_redaction
    install_redaction()                  # the address has Steel's key in it
    with connect(url, max_size=OUT_BYTES, compression=None, open_timeout=OPEN_S, close_timeout=CLOSE_S) as browser:
        def back() -> None:
            try:
                for raw in browser:
                    out = carried(raw)
                    if over.is_set():
                        break
                    if out is not None:
                        _say(out)
            except Exception as exc:  # noqa: BLE001 - either socket's end is this way's end
                logger.info("[driver] a page's way back closed: %s", type(exc).__name__)
            finally:
                gone.set()

        def _say(message: str) -> None:
            with write:
                ws.send(message)
        gone, write = threading.Event(), threading.Lock()
        threading.Thread(target=back, daemon=True, name="SandyDriverPage").start()
        while not over.is_set() and not gone.is_set():
            raw: Optional[Dict[str, Any]] = ws.receive(timeout=POLL_S)
            if raw is None or over.is_set():
                continue
            answer = refused(raw)
            try:
                _say(answer) if answer else browser.send(raw)
            except WebSocketException:
                break
