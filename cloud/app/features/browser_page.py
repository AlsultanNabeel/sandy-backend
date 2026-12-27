"""What a fill's browser is asked of its page: the scripts that read a field, a button or what is
filled, the element a click, a key or a point lands on, and what acting on it would do: send
(`_sending`), commit him (`_commits`), write what is not his (`_vetted`), or set a value."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from driver.agent import label

LOAD_S = 20
# What the page calls a field, as `form_map._label` reads it: the label for its id nearest to it
# first (a page may give two fields one id, and the browser's `labels` then gives the second none
# and the first both: 7 Dec 2026, «pickupdate» asked by its raw name), then its own labels, its
# words for the reader, its name.
_NAME_JS = """(e) => {
    let near = "";
    for (let p = e.id ? e.parentElement : null; p; p = p.parentElement) {
      const found = p.querySelectorAll(`label[for="${CSS.escape(e.id)}"]`);
      if (found.length === 1) { near = found[0].innerText; break; }
      if (found.length) break;
    }
    return (near || (e.labels && e.labels[0] ? e.labels[0].innerText : "") || e.getAttribute("aria-label")
      || e.name || e.id || e.placeholder || e.innerText || "").trim().replace(/[:：]$/, "").trim();
  }"""
# Every field of the page as it is filled, read back from it: its name, its value (the options
# ticked of a group, the one picked of a list) and whether it is required; never a password or a
# hidden field, and a file only when the form requires one and has none (``file``). ``options`` are
# the page's own words in a value: what was picked, never what he typed.
_FILLED_JS = """(() => {
  const name = %(name)s;
  const out = [], groups = {};
  for (const el of document.querySelectorAll("input, select, textarea")) {
    const type = (el.type || "").toLowerCase();
    if (["password", "hidden", "submit", "button", "reset", "image"].includes(type)) continue;
    if (type === "file") {
      if (el.required && !el.files.length) out.push({field: name(el), value: "", required: true, file: true});
      continue;
    }
    if (type === "radio" || type === "checkbox") {
      const set = el.closest("fieldset"), legend = set && set.querySelector("legend");
      const title = (legend ? legend.innerText.trim() : "") || el.name || name(el);
      const g = groups[title] || (groups[title] = {at: out.push(null) - 1, field: legend ? title : "", value: [], all: [], required: false});
      g.all.push(name(el));
      if (el.checked) g.value.push(name(el));
      g.required = g.required || el.required;
      continue;
    }
    const picked = el.tagName.toLowerCase() === "select" ? [...el.selectedOptions].map((o) => o.text.trim()).filter(Boolean) : [];
    const value = el.tagName.toLowerCase() === "select" ? picked.join(", ") : String(el.value || "");
    out.push({field: name(el), value: value.slice(0, 200), required: !!el.required, ...(picked.length ? {options: picked} : {})});
  }
  for (const g of Object.values(groups)) out[g.at] = {
    // With no words of its own it is called by its boxes, never by the page's code name for it.
    field: g.field || g.all.slice(0, 3).join(" / "), value: g.field || g.all.length > 1 ? g.value.join(", ") : g.value.length ? "✓" : "",
    required: g.required, ...((g.field || g.all.length > 1) && g.value.length ? {options: g.value} : {})};
  return out.filter(Boolean);
})()""" % {"name": _NAME_JS}
# The field an action is on (a label's own control), and every choice the page offers: what
# `fill_values` checks a value against.
_FIELD_JS = """function () {
  let el = this.nodeType === 1 ? this : this.parentElement;
  if (el && !el.matches("input, select, textarea, option")) {
    const label = el.closest("label");
    if (label && label.control) el = label.control;
  }
  const name = %(name)s;
  // The options beside this one, and what their group is called: what a choice is one of.
  const own = el.tagName === "OPTION" ? el.closest("select") : el;
  const group = own && own.tagName === "SELECT" ? [...own.options].filter((o) => o.value !== "").map((o) => o.text.trim())
    : ["radio", "checkbox"].includes(el.type) && el.name ? [...(el.form || document).querySelectorAll("input")]
      .filter((e) => e.name === el.name && e.type === el.type).map(name) : [];
  const legend = el.closest("fieldset") && el.closest("fieldset").querySelector("legend");
  const title = own !== el ? name(own) : (legend && legend.innerText.trim()) || "";
  const choices = [...document.querySelectorAll("input[type=radio], input[type=checkbox]")].map(name)
    .concat([...document.querySelectorAll("option")].map((o) => o.text.trim()));
  return {tag: el.tagName.toLowerCase(), type: (el.type || "").toLowerCase(), label: name(el), name: el.name || "",
          id: el.id || "", autocomplete: el.autocomplete || "", checked: !!el.checked, choices, group, title,
          multiple: el.type === "checkbox" || !!(own && own.multiple)};
}""" % {"name": _NAME_JS}
# What a click on this element does: «send» (one that names a send, or anything that submits a
# form whatever its words: an input submit or image, a button in a form that is not type button
# or reset, one with formaction), «step» (one that submits nothing and names only the next page
# of a form in pages, a script's Next: Next, Continue, التالي, متابعة), or "" (neither). A submit
# labelled Continue or Next is a send, so a form whose server makes the pages asks at each page.
_SENDS_JS = r"""function () {
  const el = this.nodeType === 1 ? this : this.parentElement;
  if (!el) return "";
  const c = el.closest("button, input, a, [role=button], [onclick], label") || el;
  const tag = c.tagName.toLowerCase(), type = (c.getAttribute("type") || "").toLowerCase();
  const words = (c.innerText || c.value || c.getAttribute("aria-label") || "").toLowerCase().trim();
  if (/send|submit|apply|register|sign ?up|confirm|order|book|pay|post|subscribe|finish|done|save|buy|purchase|check ?out|delete|remove|publish|accept|agree|إرسال|ارسال|أرسل|ارسل|ابعت|سج[ّ]?ل|تسجيل|تأكيد|أك[ّ]?د|اطلب|احجز|ادفع|دفع|اشترك|اشتراك|إنهاء|انهاء|حفظ|تقديم|قد[ّ]?م|شراء|اشتر|حذف|احذف|نشر|انشر|موافق|وافق/.test(words)) return "send";
  if (tag === "input" && ["submit", "image"].includes(type)) return "send";
  if (tag === "button" && !["button", "reset"].includes(type) && c.form) return "send";
  if (c.hasAttribute("formaction")) return "send";
  if (/^\W*(next|continue|proceed)\b|^\W*(التالي|التالى|متابعة|استمرار|استمر|الخطوة التالية)/.test(words)) return "step";
  return "";
}"""
# The control a point on the page belongs to: the nearest element that a click acts through (a
# span inside a button is the button, the text of a label is the label), else the element itself.
_CONTROL_JS = """function () {
  const el = this.nodeType === 1 ? this : this.parentElement;
  if (!el) return null;
  return el.closest("button, input, select, textarea, option, a, label, summary, [role=button], [role=link], "
                    + "[role=checkbox], [role=radio], [role=option], [role=tab], [role=menuitem], [onclick]") || el;
}"""
# The field an Enter would go to, unless Enter there only starts a new line.
_FOCUSED_JS = """(() => { const el = document.activeElement;
  if (!el || el === document.body || el.tagName.toLowerCase() === "textarea" || el.isContentEditable) return null;
  return el; })()"""
# A field telling its change again, as it did when it was filled.
_CHANGED_JS = """function () { this.focus();
  for (const name of ["input", "change"]) this.dispatchEvent(new Event(name, {bubbles: true})); }"""
# Whether the element under the point is this one, or inside it.
_IS_JS = "function (at) { return !!at && (at === this || this.contains(at)); }"
# A click a search never makes: what would book, pay, sign him in or up, or send anything of his,
# by its words or by where it leads.
_COMMITS_JS = r"""function () {
  const el = this.nodeType === 1 ? this : this.parentElement;
  if (!el) return false;
  const c = el.closest("button, input, a, [role=button], [role=link], [onclick], label") || el;
  const words = (c.innerText || c.value || c.getAttribute("aria-label") || c.getAttribute("title") || "")
    .toLowerCase().replace(/\s+/g, " ").trim();
  const href = (c.getAttribute("href") || c.getAttribute("formaction") || "").toLowerCase();
  // A long text is a card or a block, not a button's name: judged by where it leads alone.
  if (words.length > 60) return /(sign-?in|log-?in|sign-?up|register|checkout|payment|\/pay\b|\/book\b)/.test(href);
  if (/\b(book now|book|reserve|reservation|pay|buy|purchase|order now|place order|checkout|sign ?in|log ?in|sign ?up|register|create (an )?account|subscribe|accept|agree|confirm|donate|send|submit|publish)\b/.test(words)) return true;
  // A date's name in Arabic, «تسجيل الوصول» or «تسجيل المغادرة» (check-in, check-out), is no sign-up.
  const ar = words.replace(/تسجيل\s*(ال)?(وصول|مغادرة)/g, " ");
  if (/احجز|حجز|ادفع|دفع|اشتر|شراء|اطلب|سج[ّ]?ل|تسجيل|دخول|اشترك|اشتراك|موافق|وافق|تأكيد|أك[ّ]?د|ارسال|إرسال|ابعت|أرسل/.test(ar)) return true;
  return /(sign-?in|log-?in|sign-?up|register|checkout|payment|\/pay\b|\/book\b)/.test(href);
}"""
# The same for Enter or Space on what is focused: a button is judged as its click is; in a field,
# Enter presses its form's own button (his words in the field are no button's name).
_KEY_COMMITS_JS = """function () {
  const commits = %s;
  const field = "textarea, select, input:not([type=submit]):not([type=button]):not([type=image]):not([type=reset])";
  if (!this.matches || !this.matches(field)) return commits.call(this);
  const send = this.form && this.form.querySelector("button:not([type=button]):not([type=reset]), input[type=submit], input[type=image]");
  return !!send && commits.call(send);
}""" % _COMMITS_JS


async def _spot(client, session: str, node: int, element: str) -> Optional[Dict[str, Any]]:
    """Where a real click on ``node`` lands, in the page's own coordinates though it lie in a
    frame (`DOM.getContentQuads`), and the frame it lies in; None unless the element under that
    point is this very one, or inside it."""
    from app.brain import browser_gate
    from app.integrations.browser_cdp import within
    try:
        await within(client.send.DOM.scrollIntoViewIfNeeded(params={"backendNodeId": node}, session_id=session))
        quads = (await within(client.send.DOM.getContentQuads(params={"backendNodeId": node},
                                                              session_id=session))).get("quads") or []
        if not quads or len(quads[0]) != 8:
            return None
        x, y = sum(quads[0][0::2]) / 4, sum(quads[0][1::2]) / 4
        # The click is made where it is on the screen; what lies there is asked by where it is on
        # the page, scrolled as it is (a button lower down was not found otherwise, 3 Nov 2026).
        view = (await within(client.send.Page.getLayoutMetrics(session_id=session))).get("cssLayoutViewport") or {}
        at = await within(client.send.DOM.getNodeForLocation(params={
            "x": round(x + float(view.get("pageX") or 0)), "y": round(y + float(view.get("pageY") or 0)),
            "includeUserAgentShadowDOM": True, "ignorePointerEventsNone": True}, session_id=session))
        there = ((await within(client.send.DOM.resolveNode(params={"backendNodeId": at.get("backendNodeId")},
                                                           session_id=session))).get("object") or {}).get("objectId")
        same = there and ((await within(client.send.Runtime.callFunctionOn(params={
            "functionDeclaration": _IS_JS, "objectId": element, "arguments": [{"objectId": there}],
            "returnByValue": True}, session_id=session))).get("result") or {}).get("value")
    except browser_gate._WIRE_ERRORS:
        # Not in the same frame as what lies there, or gone: not what he said yes to.
        return None
    return {"x": x, "y": y, "frame": str(at.get("frameId") or "")} if same else None


async def _picked(params: Dict[str, Any], browser_session, gate, client) -> Optional[Dict[str, Any]]:
    """The element an action is on, ``{target, session, node, label}``: by its index, or for a click
    by place (``coordinate_x``, ``coordinate_y``) the element under that point (`_under`). None when
    there is none, or its tab is not one the gate holds."""
    if params.get("index") is not None:
        node = await browser_session.get_element_by_index(int(params["index"]))
        session = gate.sessions.get(getattr(node, "target_id", None)) if node is not None else None
        if session is None:
            return None
        return {"target": node.target_id, "session": session, "node": node.backend_node_id, "label": _label(node)}
    if params.get("coordinate_x") is not None and params.get("coordinate_y") is not None:
        return await _under(int(params["coordinate_x"]), int(params["coordinate_y"]), browser_session, gate, client)
    return None


async def _under(x: int, y: int, browser_session, gate, client) -> Optional[Dict[str, Any]]:
    """The element a click at (x, y) on the agent's screenshot would land on: the point taken to the
    page's own size as browser-use takes it (`SCREEN` to the window), the node there
    (`DOM.getNodeForLocation`, the same hit test the click makes), then the control it belongs to
    (`_CONTROL_JS`: a span inside a button is the button), so the same checks a click by index has
    run on it and his yes clicks the same control again."""
    from app.brain import browser_gate
    from app.integrations.browser_cdp import within
    target = browser_session.agent_focus_target_id
    session = gate.sessions.get(target)
    if session is None:
        return None
    shot, window = getattr(browser_session, "llm_screenshot_size", None), getattr(
        browser_session, "_original_viewport_size", None)
    if shot and window:
        x, y = int(x / shot[0] * window[0]), int(y / shot[1] * window[1])
    try:
        # In the page's own coordinates, as `_spot` asks: the window's point plus how far it scrolled.
        view = (await within(client.send.Page.getLayoutMetrics(session_id=session))).get("cssLayoutViewport") or {}
        hit = await within(client.send.DOM.getNodeForLocation(params={
            "x": round(x + float(view.get("pageX") or 0)), "y": round(y + float(view.get("pageY") or 0)),
            "includeUserAgentShadowDOM": False}, session_id=session))
        found = hit.get("backendNodeId") and await within(client.send.DOM.resolveNode(params={
            "backendNodeId": hit["backendNodeId"]}, session_id=session))
        under = ((found or {}).get("object") or {}).get("objectId")
        control = under and ((await within(client.send.Runtime.callFunctionOn(params={
            "functionDeclaration": _CONTROL_JS, "objectId": under},
            session_id=session))).get("result") or {}).get("objectId")
        node = control and (await within(client.send.DOM.describeNode(params={"objectId": control},
                                                                      session_id=session))).get("node") or {}
    except browser_gate._WIRE_ERRORS:
        return None                      # off the page, or gone
    if not node.get("backendNodeId"):
        return None
    attrs = node.get("attributes") or []
    named = dict(zip(attrs[::2], attrs[1::2]))
    return {"target": target, "session": session, "node": node["backendNodeId"],
            "label": named.get("name") or named.get("id") or named.get("aria-label")
            or str(node.get("nodeName") or "").lower(), "changes": _changes_value(node.get("nodeName"), named)}


async def _sending(name: str, params: Dict[str, Any], browser_session, gate, client,
                   picked: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """What the agent is about to do, when it would send: ``{kind, target, node, label}``, with
    ``step`` (its tab's session) when it is a page's Next of a form in pages. A click by place is
    looked at on the element under the point, as a click by index is on its element."""
    from app.integrations.browser_cdp import within
    if name == "click":
        picked = picked or await _picked(params, browser_session, gate, client)
        if picked is None:
            return None
        session = picked["session"]
        found = await within(client.send.DOM.resolveNode(params={"backendNodeId": picked["node"]},
                                                         session_id=session))
        element = (found.get("object") or {}).get("objectId")
        sends = element and ((await within(client.send.Runtime.callFunctionOn(params={
            "functionDeclaration": _SENDS_JS, "objectId": element, "returnByValue": True},
            session_id=session))).get("result") or {}).get("value")
        if not sends:
            return None
        return {"kind": "click", "target": picked["target"], "node": picked["node"], "label": picked["label"],
                **({"step": session} if sends == "step" else {})}
    if name == "send_keys" and re.search("enter|return", str(params.get("keys") or ""), re.I):
        focused = await _focus(browser_session, gate, client)
        return {"kind": "enter", **{k: focused[k] for k in ("target", "node", "label")}} if focused else None
    return None


async def _vetted(name: str, params: Dict[str, Any], browser_session, gate, client,
                  values: List[Dict[str, str]], picked: Optional[Dict[str, Any]] = None,
                  browsing: bool = False) -> Optional[Dict[str, Any]]:
    """Why the agent's value or choice is not his (``{field, why}``, a choice's with the ``option``
    and the ``options`` it is one of), read from the element it
    is on (`_FIELD_JS`; for a click by place, the one under the point): a value typed, a box
    ticked, an option picked (`fill_values`). A search (``browsing``) types and picks the words of
    his request, never a value of his: only a password or a card field stops it."""
    from app.brain import browser_guard, fill_values
    from app.integrations.browser_cdp import within
    if name not in ("input", "click", "select_dropdown"):
        return None
    picked = picked or await _picked(params, browser_session, gate, client)
    if picked is None:
        return None
    session = picked["session"]
    found = await within(client.send.DOM.resolveNode(params={"backendNodeId": picked["node"]},
                                                     session_id=session))
    element = (found.get("object") or {}).get("objectId")
    if not element:
        return None
    field = ((await within(client.send.Runtime.callFunctionOn(params={
        "functionDeclaration": _FIELD_JS, "objectId": element, "returnByValue": True},
        session_id=session))).get("result") or {}).get("value") or {}
    gate.last_field = str(field.get("label") or field.get("name") or "")
    if name == "input" and browser_guard.secret(field):
        # Never typed, whatever the value: the fill stops as a page with it shown would (`forbidden`).
        return {"field": str(field.get("label") or field.get("name") or "؟"), "why": "secret",
                "stop": browser_guard.secret(field)}
    if browsing:
        return None
    called = str(field.get("label") or field.get("name") or "؟")
    if name == "input":
        why = fill_values.vet_type(values, str(params.get("text") or ""), field)
        return {"field": called, "why": why} if why else None
    if name == "select_dropdown":
        option, checked = str(params.get("text") or ""), False
    elif field.get("type") in ("radio", "checkbox") or field.get("tag") == "option":
        option, checked = str(field.get("label") or ""), bool(field.get("checked"))
        called = str(field.get("title") or called)
    else:
        return None                       # a click on what is no choice: the gate watches it
    why = fill_values.vet_choose(values, option, checked=checked)
    group = list(field.get("group") or [])
    return {"field": called, "why": why, "option": option, "multiple": bool(field.get("multiple")),
            **({"options": group} if len(group) > 1 else {})} if why else None


async def _commits(picked: Dict[str, Any], client, asks: str) -> bool:
    """Whether a search's click (``asks`` `_COMMITS_JS`) or key (`_KEY_COMMITS_JS`) would commit
    him: read on the element it is on."""
    from app.integrations.browser_cdp import within
    found = await within(client.send.DOM.resolveNode(params={"backendNodeId": picked["node"]},
                                                     session_id=picked["session"]))
    element = (found.get("object") or {}).get("objectId")
    return bool(element and ((await within(client.send.Runtime.callFunctionOn(params={
        "functionDeclaration": asks, "objectId": element, "returnByValue": True},
        session_id=picked["session"]))).get("result") or {}).get("value"))


async def _focus(browser_session, gate, client) -> Optional[Dict[str, Any]]:
    """The field a key would go to (``{target, session, node, label}``), unless a key there only starts a
    new line."""
    from app.integrations.browser_cdp import within
    target = browser_session.agent_focus_target_id
    session = gate.sessions.get(target)
    if session is None:
        return None
    focused = ((await within(client.send.Runtime.evaluate(params={"expression": _FOCUSED_JS},
                                                          session_id=session))).get("result") or {})
    if not focused.get("objectId"):
        return None
    node = (await within(client.send.DOM.describeNode(params={"objectId": focused["objectId"]},
                                                      session_id=session))).get("node") or {}
    attrs = node.get("attributes") or []
    named = dict(zip(attrs[::2], attrs[1::2]))
    return {"target": target, "session": session, "node": node.get("backendNodeId"),
            "label": named.get("name") or named.get("id") or str(node.get("nodeName") or "").lower()}


async def _filled_now(client, tab: str) -> List[Dict[str, Any]]:
    from app.brain import browser_gate
    from app.integrations import browser_cdp
    try:
        return await browser_cdp.evaluate(client, tab, _FILLED_JS) or []
    except browser_gate._WIRE_ERRORS:
        return []


def _label(node) -> str:
    return label(getattr(node, "attributes", None))


async def _node_of(client, session: str, object_id: Optional[str]) -> Optional[int]:
    from app.integrations.browser_cdp import within
    if not object_id:
        return None
    node = (await within(client.send.DOM.describeNode(params={"objectId": object_id}, session_id=session))).get("node")
    return (node or {}).get("backendNodeId")


# What a click sets with nothing typed: a choice's own control, or one drawn as it.
_CHOICES = ("checkbox", "radio", "switch", "option", "menuitemcheckbox", "menuitemradio")


def _changes_value(tag: str, attrs: Dict[str, Any]) -> bool:
    """A click that sets a value with nothing typed: a checkbox, a radio, a choice of a list, one
    drawn as such, or a label (a click on it is one on its field). It counts as writing, so the
    gate seals the page to her values from then on (`browser_gate.acted`)."""
    tag, attrs = str(tag or "").lower(), attrs or {}
    return (tag in ("select", "option", "label") or str(attrs.get("role") or "").lower() in _CHOICES
            or (tag == "input" and str(attrs.get("type") or "").lower() in _CHOICES))
