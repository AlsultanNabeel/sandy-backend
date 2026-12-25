"""browser-use's agent on one page, asking the server's desk before each thing it does.

``job`` is plain JSON (`features/browser_agent.job_of`) and the desk is what decides:

  act(name, params, seen)   before an action: None, it goes; else what it answers instead
  told(kind, what)          an action is about to be made (the gate knows before the page does)
  stops()                   as a step begins: whether it ends here
  step(n, url, acts)        what a step chose to do

``seen`` and ``what`` carry an element as plain values (`_element`): the desk looks at it on the
server's own connection to the page.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# The actions that name an element by its index, which the desk looks at first.
_ON_AN_ELEMENT = ("click", "input", "select_dropdown")
# browser-use's actions as the log names them; any other is logged by its own name.
_ACTS = {"click": "click", "input": "type", "select_dropdown": "select", "send_keys": "keys",
         "scroll": "scroll", "navigate": "go", "go_back": "back", "switch": "tab", "done": "done",
         "extract": "read", "wait": "wait"}


async def run(job: Dict[str, Any], desk: Any, llm: Any) -> str:
    """browser-use's agent on the page at ``job["cdp_url"]``, with our model and our desk; its last
    words ("" with none). Its connection is closed on the way out, the page itself left open."""
    os.environ.setdefault("ANONYMIZED_TELEMETRY", "false")
    os.environ.setdefault("BROWSER_USE_CLOUD_SYNC", "false")
    from browser_use import Agent, BrowserSession
    from browser_use.agent.views import ActionResult
    from browser_use.tools.service import Tools

    session = BrowserSession(cdp_url=job["cdp_url"], allowed_domains=job["domains"], keep_alive=True,
                             cross_origin_iframes=False, **({"headers": job["headers"]} if job.get("headers") else {}))

    class _Asking(Tools):
        """The agent's actions, each put to the desk before it is done."""

        async def act(self, action, browser_session, *args, **kwargs):
            for name, params in action.model_dump(exclude_unset=True).items():
                if not isinstance(params, dict):
                    continue
                instead = await desk.act(name, params, await _seen(name, params, browser_session))
                if instead is not None:
                    return ActionResult(**instead)
            return await super().act(action, browser_session, *args, **kwargs)

    _tell_of(session.event_bus, desk)
    tools = _Asking(exclude_actions=list(job["excluded"]))
    # A click by place too, for what has no index (a canvas, a custom widget): browser-use offers it
    # only to the models it names, and the desk looks at it as at any click.
    tools.set_coordinate_clicking(True)
    agent = Agent(task=job["task"], llm=llm,
                  browser_session=session, tools=tools, use_vision=True,
                  llm_screenshot_size=tuple(job["screen"]),
                  use_judge=False, enable_planning=False, register_should_stop_callback=desk.stops,
                  register_new_step_callback=_as(desk.step, lambda state, output, n: (
                      int(n or 0), str(getattr(state, "url", "") or ""), acts_of(state, output))),
                  step_timeout=job["step_timeout"],
                  directly_open_url=False, **job["limits"])
    try:
        history = await agent.run(max_steps=job["max_steps"])
    finally:
        # Our connection only: the session itself stays open for his yes (keep_alive).
        try:
            await asyncio.wait_for(session.stop(), job["stop_s"])
        except asyncio.TimeoutError:
            logger.warning("[browser] an agent connection did not close in %ss; left", job["stop_s"])
    try:
        return str((history.final_result() if history is not None else "") or "")
    except (AttributeError, TypeError, IndexError):
        return ""


def _as(tell: Callable, what: Callable) -> Callable:
    """A callback of browser-use's that tells the desk ``what`` it is given, awaited when the desk is
    at the other end of a socket: the action waits for its word."""
    if inspect.iscoroutinefunction(tell):
        async def called(*args):
            await tell(*what(*args))
    else:
        def called(*args):
            tell(*what(*args))
    return called


def _tell_of(bus: Any, desk: Any) -> None:
    """Each way the agent acts on the page told to the desk, before browser-use's own handlers run:
    the gate knows what is about to be done."""
    from browser_use.browser.events import (ClickCoordinateEvent, ClickElementEvent, SelectDropdownOptionEvent,
                                            SendKeysEvent, TypeTextEvent)

    def on(kind, name: str, what) -> None:
        bus.on(kind, _as(desk.told, lambda event: (name, what(event))))
    on(ClickElementEvent, "click", lambda event: {"element": _element(event.node)})
    # browser-use clicks a point with no element: the desk knows the one it found under it.
    on(ClickCoordinateEvent, "point", lambda event: {})
    on(TypeTextEvent, "type", lambda event: {"element": _element(event.node), "text": _text(event)})
    on(SelectDropdownOptionEvent, "select", lambda event: {"element": _element(event.node), "text": _text(event)})
    on(SendKeysEvent, "keys", lambda event: {"keys": str(event.keys)})


def _text(event: Any) -> str:
    return str(getattr(event, "text", "") or "")


def _element(node: Any) -> Dict[str, Any]:
    return {"target": getattr(node, "target_id", None), "node": getattr(node, "backend_node_id", None),
            "tag": str(getattr(node, "tag_name", "") or ""),
            "attributes": {str(k): str(v) for k, v in (getattr(node, "attributes", None) or {}).items()}}


async def _seen(name: str, params: Dict[str, Any], browser_session: Any) -> Dict[str, Any]:
    """The page as the action sees it: the tab in front, the screenshot's size and the window's (a
    click by place), and the element it names by its index."""
    element = None
    if name in _ON_AN_ELEMENT and params.get("index") is not None:
        node = await browser_session.get_element_by_index(int(params["index"]))
        element = None if node is None else _element(node)
    shot, window = (getattr(browser_session, of, None) for of in ("llm_screenshot_size", "_original_viewport_size"))
    return {"focus": getattr(browser_session, "agent_focus_target_id", None), "element": element,
            "shot": list(shot) if shot else None, "window": list(window) if window else None}


def acts_of(state: Any, output: Any) -> List[tuple]:
    """What a step of the agent is about to do, as ``(act, what)``: each action's kind and the
    name of the element it is on, never the text it types or picks."""
    found = []
    try:
        chosen = getattr(output, "action", None) or []
        elements = getattr(getattr(state, "dom_state", None), "selector_map", None) or {}
        for one in chosen:
            for name, params in one.model_dump(exclude_unset=True).items():
                params = params if isinstance(params, dict) else {}
                what = ""
                if params.get("index") is not None and params["index"] in elements:
                    what = _named(elements[params["index"]])
                elif name == "navigate":
                    what = page_of(str(params.get("url") or ""))
                found.append((_ACTS.get(name, name), what))
    except (AttributeError, TypeError, ValueError, KeyError):
        # The log never stops a step.
        logger.info("[browser] a step was not logged")
    return found


def _named(node: Any) -> str:
    """An element as he would know it: its own words when it has a few, else its label."""
    try:
        words = " ".join(str(node.get_all_children_text(max_depth=2) or "").split())
    except (AttributeError, TypeError, ValueError):
        words = ""
    attrs = getattr(node, "attributes", None) or {}
    return (words if 0 < len(words) <= 40 else "") or str(attrs.get("aria-label") or "") or label(attrs)


def label(attrs: Optional[Dict[str, Any]]) -> str:
    """An element's own name, never its tag, which says nothing to him."""
    attrs = attrs or {}
    return str(attrs.get("name") or attrs.get("id") or attrs.get("aria-label") or attrs.get("title") or "")


def page_of(url: str) -> str:
    """A page as the log names it: its host and path, never its query or fragment."""
    if not url:
        return ""
    where = urlsplit(str(url))
    return f"{where.hostname or ''}{where.path or ''}"[:120]
