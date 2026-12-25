"""The network gate of a fill: a safety net under the action's own question
(`features/browser_job`, which stops before a click or an Enter that sends and asks him first).

It is our own connection to the session, apart from browser-use's (`install`): every target, the
tabs open now and every tab, frame and worker attached later (`Target.setAutoAttach` with
`waitForDebuggerOnStart` on the browser and on each target, so each one waits until the gate is
on it), has `Fetch.enable` on it, no websocket or peer connection in its scripts (`page_guard`,
before the page's own; on a fill no event stream and no window on another site either), websockets
blocked (`Network.setBlockedURLs`) and watched
(`Network.webSocketCreated`), and every request stops at the gate first (`decide`):

  * the page's own site: a read goes; after his yes (`approve`) exactly one send goes, the first
    page or script request (`SENDS`) from the tab and frame he said yes to once the click is made,
    and the gate shuts behind it;
    a request right after a click or a key the agent made (`acted`) is held (`HOLD`): answered at
    once with nothing (204), so it never waits in the browser and the page stays as it was, and
    the fill asks him about it (`on_hold`), the action that made it kept (`action`) so his yes
    makes that same action again: any send, and once Sandy typed a value any read too (a link
    with its query, a script's fetch), what a page loads aside; and once Sandy typed, any request
    that carries a value of hers, whatever made it (a script, a choice in a list) and whatever it
    is, a read or an image too, held the same way, or failed on a site she only fills (`asks`);
    any other send is failed and logged;
    once Sandy wrote, a script's refresh of the order's total (`refreshes_total`: a POST named
    exactly in `TOTALS_QUERY` or `TOTALS_ROUTES`, never one that orders, books, pays, signs in or
    makes an account) goes to the page's own site and no other, her values in its body, never in
    its address;
    on a site he lets her send on (`asks`), a step of a form in pages (`step`: the click on a
    page's Next, never a button that names a send) lets that page's own sends go, `STEP_SENDS` at
    most within `ACTED_S`, from that tab alone, until the agent's next action (`end_step`), and
    `MAX_PAGES` steps a fill: only the final send waits for his yes;
  * another site (`away`): what a page loads goes (a script, a style, a font, an image, media, by
    GET) until Sandy writes on the page; after that only a script, a style or a font, from a site
    the page had already loaded from (`_loads`), the host of one blocked from a new site kept to
    be asked about if the fill fails (`to_trust`), an image's never;
    anything that sends (a fetch, a beacon, a form, a frame, any method but GET) is failed and
    logged, and a host a script of the page called (XHR, Fetch) is kept (`backends`): what he
    may be asked to trust for the site;
  * a host he trusts for this site (`trusted`, exact, `browser_sites.trusted`: the site's own
    backend, a store of its data on another address): its own for what it sends; a request
    that carries a value of hers is held for his yes, or goes as the one send of it, exactly as
    the site's own; any other, a read, a stream or a post, goes;
  * any site but the page's own and the hosts he trusts: a request whose address or body carries
    a value Sandy typed on the page (`typed`) is failed and stops the fill (`LEAK`), a GET for an
    image too, and its host is never asked about.

A search on a site for him (`browsing`, `browser_store.BROWSE`) types only the words of his request,
never a value of his: what goes to the page's own site and the hosts he trusts goes, a search, a
filter or a sort, and nothing is held for him; what it types is never watched as his. Another site
is as for a fill: what a page loads goes, anything that sends is failed. What stops a step that
would commit him (a booking, a payment, a sign-in) is the action's own check (`browser_job`).

A stop (`breach`) is told to the fill at once (`on_breach`), which closes the session and tells
him. A gate that cannot be put on (`GateError`) means no fill at all, and a gate whose connection
drops (`CUT`: the browser then asks no one about any request) stops the fill at once.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import functools
import ipaddress
import json
import logging
import re
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qs, unquote_plus, urlsplit

logger = logging.getLogger(__name__)

GO, BLOCK, STOP, HOLD = "go", "block", "stop", "hold"
LEAK, SOCKET, CUT = "leak", "socket", "cut"
READS = ("GET", "HEAD", "OPTIONS")
# What a page loads from anywhere: never a send.
LOADS = ("Script", "Stylesheet", "Font", "Image", "Media")
# Of those, what a form is built of: still loaded once she has written on it, from a site the page
# had already loaded from.
BUILDS = ("Script", "Stylesheet", "Font")
# The only sends his yes lets through: a page, or a script's own request (never an image, a
# beacon or any other load a page could carry a send in).
SENDS = ("Document", "XHR", "Fetch")
# A script's own call to another host: a backend he may be asked to trust (never a load or a beacon).
CALLS = ("XHR", "Fetch")
# What follows these on the page's own site is held for him: a click, an Enter or any other key.
SENDING = ("click", "enter", "keys")
# The only requests of a page's own scripts that go to its own site once she has written, with her
# values in their body: the ones that refresh an order's total when an address or a shipping choice
# changes. Each is exact, and none of them places an order, books, pays, signs in or makes an
# account: a query key with its one value, or the route a request names (its path's end, or
# WordPress's «rest_route»).
TOTALS_QUERY = (("wc-ajax", "update_order_review"),)   # WooCommerce's classic checkout
TOTALS_ROUTES = ("/wc/store/v1/cart/update-customer",   # WooCommerce's block checkout
                 "/wc/store/v1/cart/select-shipping-rate")
# What a click or a key made comes this soon after it; a request later is not its.
ACTED_S = 10
# A form in pages: the click on a page's Next (`step`) lets that page's own sends go, at most these
# many, within `ACTED_S`; and at most `MAX_PAGES` such steps a fill. Only the final send asks him.
STEP_SENDS = 3
MAX_PAGES = 8
# A typed value shorter than this is too common to tell a leak by («1», «ok»).
MIN_TYPED = 3
# A value is watched word by word too, each word this long or more («Nabeel» of «Nabeel Alsultan»;
# never «Al» or «Lee», which any page carries).
MIN_WORD = 5
# What could be a value encoded in a request: base64 (and its web form) and hex.
_B64 = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_HEX = re.compile(r"(?:[0-9a-fA-F]{2}){4,}")
_NO_NETWORK = ("data:", "blob:", "about:")
_PATTERNS = [{"urlPattern": "*", "requestStage": "Request"}]
# A page on its way in any tab, asked of the browser itself: a new window's first request is asked
# about even when it leaves before the gate is on that window.
_ANY_PAGE = [{"urlPattern": "*", "resourceType": "Document", "requestStage": "Request"}]
_SOCKETS = {"urls": ["ws://*", "wss://*"],
            "urlPatterns": [{"urlPattern": "ws://*:*/*", "block": True}, {"urlPattern": "wss://*:*/*", "block": True}]}
# Run in every page, frame and worker before its own scripts: no websocket and no peer connection
# (each a way out the network gate never sees: tried on Steel, 2 Nov 2026, a blocked websocket
# still opened), and in a page no hint to open a name or a connection to another host
# (dns-prefetch, preconnect: they reach the network with no request the gate is asked about).
PAGE_GUARD_JS = r"""(() => { const no = function () { throw new DOMException("blocked", "SecurityError"); };
  for (const name of ["WebSocket", "WebTransport", "RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel"]) {
    try { Object.defineProperty(globalThis, name, {value: no, writable: false, configurable: false}); } catch (e) {} }
  if (typeof Element === "undefined" || typeof document === "undefined") return;
  const HINT = /(^|\s)(dns-prefetch|preconnect)(\s|$)/i;
  const away = (href) => { try { return new URL(href || "", document.baseURI).hostname !== location.hostname; }
    catch (e) { return true; } };
  const P = (o, k) => Object.getOwnPropertyDescriptor(o, k);
  const getAttr = Element.prototype.getAttribute, setAttr = Element.prototype.setAttribute,
        dropAttr = Element.prototype.removeAttribute;
  const isLink = (el) => !!el && el.nodeType === 1 && el.localName === "link";
  // Whether a link with this rel and this href would be a hint to another host.
  const foreign = (rel, href) => HINT.test(rel || "") && away(href);
  const tame = (node) => {   // a node about to go in: its hints to other hosts lose their rel
    if (!node || typeof node !== "object") return node;
    const all = isLink(node) ? [node] : [];
    if (node.querySelectorAll) all.push(...node.querySelectorAll("link"));
    for (const l of all) if (foreign(getAttr.call(l, "rel"), getAttr.call(l, "href"))) dropAttr.call(l, "rel");
    return node; };
  const inert = (html) => { const t = document.createElement("template"); innerSet.call(t, String(html));
    tame(t.content); return innerGet.call(t); };
  const inner = P(Element.prototype, "innerHTML"), innerSet = inner.set, innerGet = inner.get;
  const wrapArgs = (proto, names) => { for (const n of names) { const f = proto[n]; if (!f) continue;
    Object.defineProperty(proto, n, {value: function (...a) { return f.apply(this, a.map(tame)); }, configurable: false}); } };
  wrapArgs(Node.prototype, ["appendChild", "insertBefore", "replaceChild"]);
  wrapArgs(Element.prototype, ["append", "prepend", "before", "after", "replaceWith", "replaceChildren",
    "insertAdjacentElement"]);
  wrapArgs(DocumentFragment.prototype, ["append", "prepend", "replaceChildren"]);
  wrapArgs(Document.prototype, ["append", "prepend", "replaceChildren"]);
  const wrapHtml = (proto, key) => { const d = P(proto, key); if (!d || !d.set) return;
    Object.defineProperty(proto, key, {get: d.get, set: function (v) { d.set.call(this, inert(v)); }, configurable: false}); };
  wrapHtml(Element.prototype, "innerHTML"); wrapHtml(Element.prototype, "outerHTML");
  if (typeof ShadowRoot !== "undefined") wrapHtml(ShadowRoot.prototype, "innerHTML");
  const adj = Element.prototype.insertAdjacentHTML;
  Object.defineProperty(Element.prototype, "insertAdjacentHTML", {value: function (where, html) {
    return adj.call(this, where, inert(html)); }, configurable: false});
  for (const n of ["write", "writeln"]) { const f = Document.prototype[n];
    Object.defineProperty(Document.prototype, n, {value: function (...a) { return f.apply(this, a.map(inert)); },
      configurable: false}); }
  for (const n of ["setHTMLUnsafe"]) for (const proto of [Element.prototype, typeof ShadowRoot !== "undefined" ? ShadowRoot.prototype : null]) {
    const f = proto && proto[n]; if (f) Object.defineProperty(proto, n, {value: function (html) { return f.call(this, inert(html)); },
      configurable: false}); }
  // A link's rel or href changed in place, by any of the ways a script can.
  const would = (el, name, value) => isLink(el) && ["rel", "href"].includes(String(name).toLowerCase())
    && foreign(String(name).toLowerCase() === "rel" ? value : getAttr.call(el, "rel"),
               String(name).toLowerCase() === "href" ? value : getAttr.call(el, "href"));
  Object.defineProperty(Element.prototype, "setAttribute", {value: function (name, value) {
    if (would(this, name, value)) return; return setAttr.call(this, name, value); }, configurable: false});
  const setNS = Element.prototype.setAttributeNS;
  Object.defineProperty(Element.prototype, "setAttributeNS", {value: function (ns, name, value) {
    if (would(this, String(name).split(":").pop(), value)) return; return setNS.call(this, ns, name, value); },
    configurable: false});
  for (const key of ["rel", "href"]) { const d = P(HTMLLinkElement.prototype, key);
    Object.defineProperty(HTMLLinkElement.prototype, key, {get: d.get, set: function (v) { this.setAttribute(key, v); },
      configurable: false}); }
  const val = P(Attr.prototype, "value");
  for (const key of ["value", "nodeValue", "textContent"]) { const d = P(Attr.prototype, key) || P(Node.prototype, key);
    if (!d || !d.set) continue;
    Object.defineProperty(Attr.prototype, key, {get: d.get, set: function (v) {
      if (would(this.ownerElement, this.name, v)) return; d.set.call(this, v); }, configurable: false}); }
  for (const n of ["setAttributeNode", "setAttributeNodeNS"]) { const f = Element.prototype[n];
    Object.defineProperty(Element.prototype, n, {value: function (attr) {
      if (would(this, attr.name, val.get.call(attr))) return null; return f.call(this, attr); }, configurable: false}); }
  const owners = new WeakMap(), attrs = P(Element.prototype, "attributes");
  Object.defineProperty(Element.prototype, "attributes", {get: function () { const m = attrs.get.call(this);
    owners.set(m, this); return m; }, configurable: false});
  for (const n of ["setNamedItem", "setNamedItemNS"]) { const f = NamedNodeMap.prototype[n];
    Object.defineProperty(NamedNodeMap.prototype, n, {value: function (attr) {
      if (would(owners.get(this), attr.name, val.get.call(attr))) return null; return f.call(this, attr); },
      configurable: false}); }
  // relList: each change tried on a copy that is in no page first.
  const lists = new WeakMap(), relList = P(HTMLLinkElement.prototype, "relList");
  Object.defineProperty(HTMLLinkElement.prototype, "relList", {get: function () { const l = relList.get.call(this);
    lists.set(l, this); return l; }, configurable: false});
  const DTL = DOMTokenList.prototype, value = P(DTL, "value");
  const tried = (list, change) => { const el = lists.get(list); if (!el) return false;
    const copy = document.createElement("link"); setAttr.call(copy, "rel", getAttr.call(el, "rel") || "");
    change(relList.get.call(copy)); return foreign(getAttr.call(copy, "rel"), getAttr.call(el, "href")); };
  for (const n of ["add", "toggle", "replace"]) { const f = DTL[n];
    Object.defineProperty(DTL, n, {value: function (...a) { if (tried(this, (c) => f.apply(c, a))) return false;
      return f.apply(this, a); }, configurable: false}); }
  Object.defineProperty(DTL, "value", {get: value.get, set: function (v) {
    if (tried(this, (c) => value.set.call(c, v))) return; value.set.call(this, v); }, configurable: false});
  const meta = () => { try { const m = document.createElement("meta"); setAttr.call(m, "http-equiv", "x-dns-prefetch-control");
    setAttr.call(m, "content", "off"); (document.head || document.documentElement).appendChild(m); } catch (e) {} };
  if (document.documentElement) meta(); else document.addEventListener("readystatechange", meta, {once: true});
})()"""
# What a fill's pages get on top of it; a search holds nothing of his and reads the site as it is.
# An EventSource is refused as a websocket is: on Steel, 12 Nov 2026, one sent a value on its first
# request before the gate stopped its reconnect.
FILL_GUARD_JS = r"""(() => {
  try { Object.defineProperty(globalThis, "EventSource", {value: globalThis.WebSocket, writable: false, configurable: false}); } catch (e) {}
  if (typeof Element === "undefined" || typeof document === "undefined") return;
  // What it reads with is kept from before the page's own scripts, which can put their own in its place.
  const kept = (f) => Function.prototype.call.bind(f), read = (type, name) => kept(Object.getOwnPropertyDescriptor(type.prototype, name).get);
  const attr = kept(Element.prototype.getAttribute), attrNS = kept(Element.prototype.getAttributeNS),
        first = kept(Document.prototype.querySelector), all = kept(Document.prototype.querySelectorAll),
        path = kept(Event.prototype.composedPath), prevent = kept(Event.prototype.preventDefault),
        ends = kept(String.prototype.endsWith), cut = kept(String.prototype.slice), low = kept(String.prototype.toLowerCase),
        base = read(Node, "baseURI"), inPage = read(Node, "isConnected"), Address = URL, host = read(URL, "hostname"), scheme = read(URL, "protocol");
  // Whether a host is the site's own or one he trusts for it: `Gate.away`'s rule, told to the page.
  const OURS = __OURS__;
  const among = (list, is) => { for (let i = 0; i < list.length; i++) if (is(list[i])) return true; return false; };
  const under = (name, top) => name === top || ends(name, "." + top);
  const ours = (named) => { const name = ends(named, ".") ? cut(named, 0, -1) : named;
    return name === OURS.site || among(OURS.trusted, (host) => name === host)
      || (under(name, OURS.site) && !among(OURS.suffixes, (top) => under(name, top))); };
  // No new window on another site from the page's own scripts: a new window's first request can
  // leave before the gate is on it (seen on Steel, 12 Nov 2026), so it is stopped here at the
  // source. One on the site itself opens, on an address of the site and nothing else: an empty one
  // could be sent anywhere by its first request, and so could one the page holds, so the page is
  // handed none. What stays in this tab is the gate's, which tells him the host it was going to.
  const opens = (href) => { try { const url = new Address(href, base(document)), kind = scheme(url);
    return kind === "blob:" || ((kind === "http:" || kind === "https:") && ours(host(url))); } catch (e) { return false; } };
  const here = (name) => among(["", "_self", "_parent", "_top"], (own) => low(name) === own)
    || among(all(document, "iframe"), (frame) => attr(frame, "name") === name);
  const aimed = (name) => String(name ?? attr(first(document, "base[target]") || document.documentElement, "target") ?? "");
  const open = kept(window.open);
  const opened = (url, name, features) => { const to = String(url ?? ""), where = String(name ?? "_blank") || "_blank";
    if (here(where)) return open(window, to, where, features);
    if (to && opens(to)) open(window, to, where, features);
    return null; };
  Object.defineProperty(window, "open", {value: function (url, name, features) { return opened(url, name, features); }, configurable: false});
  const reopen = kept(Document.prototype.open);
  Object.defineProperty(Document.prototype, "open", {value: function (...a) {
    return a.length > 2 ? opened(a[0], a[1], a[2]) : reopen(this, ...a); }, configurable: false});
  const XLINK = "http://www.w3.org/1999/xlink";
  const address = (el) => el.localName === "a" || el.localName === "area" ? attr(el, "href") ?? attrNS(el, XLINK, "href") : null;
  // A link clicked with a key held or the middle button opens a new window whatever its target.
  const strays = (link, e) => ((e && (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1)) || !here(aimed(attr(link, "target"))))
    && !opens(address(link));
  const clicked = (e) => { const way = path(e);
    for (let i = 0; i < way.length; i++) if (way[i].nodeType === 1 && address(way[i]) !== null) {
      if (strays(way[i], e)) prevent(e); return; } };
  for (const kind of ["click", "auxclick"]) window.addEventListener(kind, clicked, true);
  // A link in no page is clicked with no event this window hears.
  const click = kept(HTMLElement.prototype.click);
  Object.defineProperty(HTMLElement.prototype, "click", {value: function () {
    if (inPage(this) || address(this) === null || !strays(this, null)) click(this); }, configurable: false});
  const leaves = (form, button) => { const said = (own, its) => (button && attr(button, own)) ?? attr(form, its);
    const to = said("formaction", "action");
    return !here(aimed(said("formtarget", "target"))) && !!to && !opens(to); };
  const send = kept(HTMLFormElement.prototype.submit);
  Object.defineProperty(HTMLFormElement.prototype, "submit", {value: function () {
    if (!leaves(this, null)) send(this); }, configurable: false});
  window.addEventListener("submit", (e) => { if (leaves(e.target, e.submitter)) prevent(e); }, true);
})()"""
_FRAMES = ("page", "iframe")
# The code a browser answers with when a target has no such command.
_NO_COMMAND = "-32601"


def _readings(raw: str) -> str:
    """Every reading of a request's text a value could hide in, lowercase."""
    once = unquote_plus(raw)
    texts = [raw, once, unquote_plus(once)]
    decoded = []
    for text in texts:
        for token in {piece for found in _B64.findall(text) for piece in (found, *found.split("/")) if piece}:
            for alphabet in (None, b"-_"):
                try:
                    decoded.append(base64.b64decode(token + "=" * (-len(token) % 4), altchars=alphabet))
                except (binascii.Error, ValueError):
                    pass
        for token in _HEX.findall(text):
            decoded.append(bytes.fromhex(token))
    readings = texts + [d.decode("utf-8", "ignore") for d in decoded]
    return "\n".join(readings + [unquote_plus(r) for r in readings[3:]]).lower()


def _wire_errors() -> Tuple[type, ...]:
    from websockets.exceptions import WebSocketException
    return (OSError, RuntimeError, KeyError, TypeError, ValueError, asyncio.TimeoutError, WebSocketException)


_WIRE_ERRORS = _wire_errors()


class GateError(RuntimeError):
    """The gate could not be put on the session: the fill does not run."""


@functools.lru_cache(maxsize=1)
def _suffixes():
    from publicsuffixlist import PublicSuffixList
    # The list's private part too: «a.netlify.app» and «b.netlify.app» are two sites.
    return PublicSuffixList()


def _root(host: str) -> str:
    """The site a host belongs to, by the public suffix list: «forms.example.com» → «example.com»,
    «shop.example.co.uk» → «example.co.uk», «a.netlify.app» → itself; an address is its own."""
    host = (host or "").lower().rstrip(".")
    try:
        ipaddress.ip_address(host.strip("[]"))
        return host
    except ValueError:
        pass
    return _suffixes().privatesuffix(host) or host


def _no_fragment(url: str) -> str:
    return str(url or "").split("#", 1)[0]


def root_of(url: str) -> str:
    return _root(urlsplit(str(url or "")).hostname or "")


def refreshes_total(url: str) -> bool:
    """Whether an address names one of the order-total refreshes (`TOTALS_QUERY`, `TOTALS_ROUTES`)
    and nothing else: «wc-ajax» or «rest_route» given once, or no such key and the path's route.
    Any other value, or two of them, is not one («wc-ajax=checkout» places the order)."""
    parts = urlsplit(str(url or ""))
    query = parse_qs(parts.query, keep_blank_values=True)
    keys = {key for key, _ in TOTALS_QUERY}
    named = [(key, value) for key in sorted(keys | {"rest_route"}) for value in query.get(key, [])]
    if len(named) > 1:
        return False
    if named and named[0][0] in keys:
        return named[0] in TOTALS_QUERY
    route = (named[0][1] if named else parts.path).rstrip("/")
    return any(route.endswith(end) for end in TOTALS_ROUTES)


def host_of(url: str) -> str:
    return (urlsplit(str(url or "")).hostname or "").lower().rstrip(".")


def _suffixes_in(site: str) -> List[str]:
    """The public suffixes at or under ``site``: a host at or under one is a site of its own
    («b.s3.amazonaws.com» is not «amazonaws.com»'s). What lets the page's guard tell a site
    exactly as `_root` does, with no list of its own."""
    listed = {rule.removeprefix("*.") for rule in _suffixes()._publicsuffix if not rule.startswith("!")}
    inside = {name for name in listed if name.endswith(f".{site}")}
    return sorted(inside | ({site} if _suffixes().privatesuffix(site) is None else set()))


class Gate:
    def __init__(self, site: str, trusted: Iterable[str] = ()):
        self.site = _root(site)
        # The hosts he let this site talk to, each exactly: its own for what it sends.
        self.trusted = {str(h).lower().rstrip(".") for h in trusted if h}
        # Foreign hosts a script of the page called and the gate blocked, in order, and those a
        # value of his was stopped on (never asked about).
        self._backends: List[str] = []
        self._leaked: Set[str] = set()
        self.last: Optional[str] = None
        self.acted_at = 0.0
        self.typed: Set[str] = set()
        # Whether Sandy typed on the page yet (or chose in a list): from then on a read after a
        # click is held too, and any request to the site that carries a value of hers.
        self.wrote = False
        # The other sites the page loaded something from before she wrote (`_loads`), and the hosts
        # of a script, a style or a font blocked after it from a site it had not (`to_trust`).
        self._loaded: Set[str] = set()
        self._late: List[str] = []
        # Whether his yes can send on this site (a `submit` site): if not, what would be held is failed.
        self.asks = True
        # A page he took over: what he sends to its own site goes (`browser_job._handing`).
        self.his = False
        # A search on the site for him: its own site's requests go, nothing typed is his.
        self.browsing = False
        # The agent's last action on an element ({kind, target, node}): what his yes makes again.
        self.action: Optional[Dict[str, Any]] = None
        # The one request he is asked about ({session, request, method, url, action}), answered
        # with nothing already, and who is told of it.
        self.asked: Optional[Dict[str, Any]] = None
        # What he filled, read before the agent's last click or key (a held page cannot be read).
        self.filled: List[Dict[str, Any]] = []
        # What the agent tried to write or pick that he never gave (`fill_values`): asked of him.
        self.refused: List[Dict[str, str]] = []
        # The field the agent's last action was on, and the last one it wrote in (`state_line`).
        self.last_field = ""
        self.at = ""
        self.on_hold: Optional[Callable[[Dict[str, Any]], None]] = None
        # Whether his yes is already asked for (`browser_ask._answer`): what a change he asked for
        # makes is blocked, never held for a second question.
        self.waiting = False
        # The tab and frame whose one send his yes lets through, until it goes (`approve`).
        self.armed: Optional[Tuple[str, str]] = None
        # The request he was asked about ({method, address}), when it was one: his yes is for it alone.
        self.armed_for: Optional[Tuple[str, str]] = None
        self.breach: Optional[str] = None
        # The host the stop was about, when there is one: what he is told (`browser_job`).
        self.breach_host = ""
        self.on_breach: Optional[Callable[[str], None]] = None
        self.blocked: List[Tuple[str, str]] = []
        self.sent: List[Tuple[str, str]] = []
        # A script's first read of the site since his yes, while the send itself is waited for.
        self.read: Optional[Tuple[str, str]] = None
        # Whether the action his yes was for has begun on this page: from then on a send may have gone.
        self.approved = False
        # The send his yes let through, by its network id, and the status the site answered it
        # with (None until it answers): what «sent ✅» stands on.
        self.sent_id = ""
        self.sent_status: Optional[int] = None
        # Each page's own session on our connection, by its target (the real click is made there).
        self.sessions: Dict[str, str] = {}
        # A form in pages: the tab and moment of the last step's click, its sends so far, the steps
        # taken, and what he filled on each page before it (`browser_ask._hold` shows them all).
        self.stepping: Optional[Tuple[str, float]] = None
        self.step_sends = 0
        self.steps = 0
        self.pages: List[List[Dict[str, Any]]] = []

    def _own(self, url: str) -> bool:
        return root_of(url) == self.site

    def away(self, url: str) -> bool:
        """Whether this is another site: not the page's own, nor a host he trusts for it. The one
        rule of the gate and of a fill's page guard (`page_guard`)."""
        return not self._own(url) and host_of(url) not in self.trusted

    def acted(self, kind: str, text: str = "", *, target: str = "", node: Optional[int] = None,
              changed: bool = False) -> None:
        """What the model just did on the page: «click», «enter», «keys», «type» or «select» (with
        what it typed or chose), on the element ``node`` of the tab ``target`` when it is known.
        ``changed`` is a click that changed a value (a checkbox, a radio): it counts as writing,
        so from then on the site is sealed to any value of hers the same as a typed one would."""
        self.last, self.acted_at = kind, time.monotonic()
        if node is not None:
            self.action = {"kind": kind, "target": str(target or ""), "node": node}
        if self.browsing:
            return
        writes = kind in ("type", "select")
        if writes:
            self.end_step()
        if writes or changed:
            # Once something is written on the page it stays written for the whole fill, through
            # every page after it: a value of hers is now on the page to leak.
            self.wrote = True
        if writes:
            self.watch(text)

    def watch(self, text: str) -> None:
        """A value of his that must never reach another site (what Sandy will type)."""
        whole = str(text or "").strip()
        if len(whole) >= MIN_TYPED:
            self.typed.add(whole)
        self.typed.update(word for word in whole.split() if len(word) >= MIN_WORD)

    def approve(self, session: str, frame: str, request: Optional[Tuple[str, str]] = None) -> None:
        """His yes, made as the click is: the first send to its own site from this tab
        (``session``) and frame goes, and none after it (`shut`). When he was asked about a request
        (``request``: its method and address), only that very one goes."""
        self.end_step()
        self.approved = True
        self.armed = (str(session or ""), str(frame or ""))
        self.armed_for = (str(request[0]).upper(), _no_fragment(request[1])) if request else None
        self.last = self.read = None

    def can_step(self) -> bool:
        """Whether a page's Next may go without asking: a site he lets her send on, steps left."""
        return self.asks and not self.his and self.steps < MAX_PAGES

    def step(self, session: str, filled: List[Dict[str, Any]]) -> None:
        """The click on a page's Next of a form in pages, from the tab ``session``: that page's own
        sends go for a while (`_steps_through`); ``filled`` is what he filled on the page left."""
        self.stepping = (str(session or ""), time.monotonic())
        self.step_sends = 0
        self.steps += 1
        self.pages.append(list(filled or []))

    def end_step(self) -> None:
        """The step's moment is over: the agent's next action, a value typed, or his yes."""
        self.stepping = None

    def _steps_through(self, method: str, resource_type: str, session: str) -> Optional[str]:
        """A request of a step just made: its page's own send goes (`STEP_SENDS` at most), a read
        goes, anything else is blocked, never held for him. None when no step is under way."""
        if self.stepping is None:
            return None
        where, at = self.stepping
        if where != str(session or "") or time.monotonic() - at >= ACTED_S:
            return None
        if method in READS:
            return GO
        if resource_type in SENDS and self.step_sends < STEP_SENDS:
            self.step_sends += 1
            return GO
        return BLOCK

    def next_page(self) -> None:
        """His yes only opened the next page of the order: what it sent is behind, and the page's
        own final send is asked of him again, judged on its own."""
        self.shut()
        self.sent = []
        self.sent_id = ""
        self.sent_status = None
        self.asked = None

    def go_on(self) -> None:
        """He gave the page back: what was held before is behind, the next send asks him again."""
        self.asked = None

    def shut(self) -> None:
        """The moment of his yes is over, whether its send went or not. A script's read that went
        with nothing after it may have been the send: kept as one, never told as nothing sent."""
        if self.armed is not None and self.read is not None:
            self.sent.append(self.read)
        self.armed = self.armed_for = self.read = None

    def stop(self, why: str, host: str = "") -> None:
        if self.breach is None:
            self.breach, self.breach_host = why, host
            logger.warning("[browser] a fill was stopped by its gate: %s", why)
            if self.on_breach is not None:
                self.on_breach(why)

    def _hold(self, method: str, url: str, session: str, request: str) -> str:
        """A request the agent's click or key made: held for him, the first one (answered with
        nothing, the action that made it kept); any after it, or while he is asked (`waiting`), is
        blocked."""
        if self.asked is not None or self.waiting or not request:
            self.blocked.append((method, url))
            return BLOCK
        self.asked = {"session": str(session or ""), "request": str(request), "method": method, "url": url,
                      "action": self.action}
        logger.info("[browser] a request was held for him: %s", urlsplit(url).hostname)
        if self.on_hold is not None:
            self.on_hold(self.asked)
        return HOLD

    def backends(self) -> List[str]:
        """The other hosts the page's scripts called and the gate blocked, a value of his never
        stopped on any of them: what he may be asked to trust for the site."""
        return [h for h in self._backends if h not in self._leaked]

    def to_trust(self) -> List[str]:
        """What he may be asked to trust for the site when a fill fails: the hosts its scripts
        called (`backends`), then those a script, a style or a font was blocked from after she
        wrote, a new site (`_loads`); never an image's, never one a value of his was stopped on."""
        return [h for h in dict.fromkeys(self._backends + self._late) if h not in self._leaked]

    def _his_send(self, method: str, url: str, resource_type: str, session: str, frame: str) -> bool:
        """Whether this is the one send his yes lets through (and it is taken). A script's read
        with nothing of his in it, a check the click made first, goes without taking it."""
        if (self.armed is not None and self.armed == (str(session or ""), str(frame or ""))
                and resource_type in SENDS and self.armed_for in (None, (method, _no_fragment(url)))):
            if (self.armed_for is None and method in READS and resource_type in CALLS
                    and not self._carries(url, "")):
                self.read = self.read or (method, url)
                return False
            self.armed = self.armed_for = self.read = None
            self.sent.append((method, url))
            return True
        return False

    def _loads(self, method: str, url: str, resource_type: str) -> bool:
        """Whether a page may load this from another site. Anything it loads goes until she writes.
        After that only what a form is built of (`BUILDS`), and only from a site it had already
        loaded from: a date picker loaded late, the next page's scripts. A new site, or an image,
        never: a value split or keyed past what `_carries` reads would leave by it."""
        if method != "GET" or resource_type not in LOADS:
            return False
        if not self.wrote:
            self._loaded.add(root_of(url))
            return True
        return resource_type in BUILDS and root_of(url) in self._loaded

    def _totals(self, method: str, url: str, resource_type: str) -> bool:
        """Once she has written, a script's refresh of the order's total on the page's own site
        (`refreshes_total`) goes, her values in its body: the shop's total for his address. Never
        with a value of hers in its address, and never taking his yes's one send."""
        return (self.wrote and method == "POST" and resource_type in CALLS and refreshes_total(url)
                and not self._carries(url, ""))

    def _carries(self, url: str, body: str) -> bool:
        """Whether a request carries a value Sandy typed, as typed or encoded: escaped for a link
        (once or twice), in base64 or its web form, or in hex."""
        if not self.typed:
            return False
        seen = _readings(f"{url}\n{body}")
        return any(value.lower() in seen for value in self.typed)

    def decide(self, method: str, url: str, resource_type: str = "", *, body: str = "",
               session: str = "", frame: str = "", request: str = "") -> str:
        method, url = str(method or "").upper(), str(url or "")
        if url.startswith(_NO_NETWORK):
            return GO
        own = self._own(url)
        away = self.away(url)
        backend = not own and not away
        if away and self._carries(url, body):
            self.blocked.append((method, url))
            self._leaked.add(host_of(url))
            self.stop(LEAK, host_of(url))
            return STOP
        if (own or backend) and (self.his or self.browsing):
            return GO
        stepped = self._steps_through(method, resource_type, session) if own or backend else None
        if stepped == BLOCK:
            self.blocked.append((method, url))
        if backend:
            if self._his_send(method, url, resource_type, session, frame):
                return GO
            if stepped:
                return stepped
            if self.wrote and self._carries(url, body):
                # A value of hers on its way to the site's backend: as to the site itself.
                if not self.asks:
                    self.blocked.append((method, url))
                    return BLOCK
                return self._hold(method, url, session, request)
            return GO
        if own:
            if self._totals(method, url, resource_type):
                return GO
            if self._his_send(method, url, resource_type, session, frame):
                return GO
            if stepped:
                return stepped
            loads = method == "GET" and resource_type in LOADS
            just = self.last in SENDING and time.monotonic() - self.acted_at < ACTED_S
            if just and not loads and (method not in READS or self.wrote):
                return self._hold(method, url, session, request)
            if self.wrote and self._carries(url, body):
                # A value of hers on its way to the site, whatever made it: never before his yes.
                if not self.asks:
                    self.blocked.append((method, url))
                    return BLOCK
                return self._hold(method, url, session, request)
            if method in READS:
                return GO
            self.blocked.append((method, url))
            return BLOCK
        if self._loads(method, url, resource_type):
            return GO
        self.blocked.append((method, url))
        if resource_type in CALLS and host_of(url) and host_of(url) not in self._backends:
            self._backends.append(host_of(url))
        if (self.wrote and method == "GET" and resource_type in BUILDS and host_of(url)
                and host_of(url) not in self._late):
            self._late.append(host_of(url))
        return BLOCK


def page_guard(gate: Gate) -> str:
    """The script each page of the session runs before its own."""
    if gate.browsing:
        return PAGE_GUARD_JS
    ours = {"site": gate.site, "trusted": sorted(gate.trusted), "suffixes": _suffixes_in(gate.site)}
    return f"{PAGE_GUARD_JS};\n{FILL_GUARD_JS.replace('__OURS__', json.dumps(ours))}"


async def _cover(client, gate: Gate, session: str, kind: str = "page",
                 let_go: Optional[Callable[[], Any]] = None) -> None:
    """The gate on one target, and on whatever it opens next (its frames and workers).

    ``let_go`` is for a new tab its opener has no hold of (a link to a new tab, by default): it
    has no page to answer for it until it is let run, so waiting for all its answers first waits
    `CALL_S` for nothing and ends the fill. The browser itself answers for its requests: once they
    stop at the gate it is let run, what was asked of its page (sent first) done before its scripts."""
    from app.integrations.browser_cdp import within
    guard = page_guard(gate)
    of_page = []
    if kind in _FRAMES:
        # A script for new documents runs only where the page domain is on.
        of_page += [lambda: client.send.Page.enable(params={}, session_id=session),
                    lambda: client.send.Page.addScriptToEvaluateOnNewDocument(
                        params={"source": guard, "runImmediately": True}, session_id=session)]
    of_page += [lambda: client.send.Runtime.evaluate(params={"expression": guard}, session_id=session),
                lambda: client.send.Network.enable(params={}, session_id=session),
                lambda: client.send.Network.setBlockedURLs(params=_SOCKETS, session_id=session)]

    async def stop_requests():
        try:
            await client.send.Fetch.enable(params={"patterns": _PATTERNS}, session_id=session)
        except RuntimeError as exc:
            # A page's own worker has no such command of its own (Chrome 158 and 159): what it
            # asks for, and what a worker of its own does, stops at the gate on its page.
            if kind != "worker" or _NO_COMMAND not in str(exc):
                raise
    of_browser = [stop_requests,
                  lambda: client.send.Target.setAutoAttach(
                      params={"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, session_id=session)]
    if let_go is None:
        for ask in of_page + of_browser:
            await within(ask())
        return
    asked = asyncio.gather(*(within(ask()) for ask in of_page))
    try:
        await asyncio.sleep(0)        # each of them is sent now, before the tab is let run
        for ask in of_browser:
            await within(ask())
        await within(let_go())
        await asked
    finally:
        asked.cancel()


async def _still_there(client, target: str) -> bool:
    """Whether a target is still in the session; True when the browser cannot say (fails closed)."""
    from app.integrations.browser_cdp import within
    try:
        infos = (await within(client.send.Target.getTargets())).get("targetInfos") or []
    except _WIRE_ERRORS:
        return True
    return any(t.get("targetId") == target for t in infos)


async def install(client, gate: Gate) -> None:
    """The gate on every target of the session, now and later, once each (two gates on one tab
    would each judge its requests; seen on Steel, 2 Nov 2026); GateError when it cannot be."""
    from app.integrations.browser_cdp import within
    covered: Set[str] = set()
    covering: Dict[str, "asyncio.Future"] = {}

    def answer(reply) -> None:
        # An answer the closing connection never sends is no error of the page's.
        asyncio.ensure_future(reply).add_done_callback(lambda done: done.cancelled() or done.exception())

    def on_paused(event: Dict[str, Any], session: Optional[str] = None) -> None:
        request = event.get("request") or {}
        rid = event.get("requestId")
        if session is None and not gate.away(request.get("url", "")):
            # The browser's own asking (`_ANY_PAGE`) is for another site alone: a page of the
            # site's is judged once, by the gate on its tab.
            answer(client.send.Fetch.continueRequest(params={"requestId": rid}))
            return
        sent_before = len(gate.sent)
        verdict = gate.decide(request.get("method", ""), request.get("url", ""), event.get("resourceType", ""),
                              body=str(request.get("postData") or ""), session=str(session or ""),
                              frame=str(event.get("frameId") or ""), request=str(rid or ""))
        if len(gate.sent) > sent_before:
            gate.sent_id = str(event.get("networkId") or "")
        if verdict == HOLD:
            # Never kept waiting in the browser (a page whose request waits is frozen, and the
            # request would go the moment our connection dropped): answered with nothing, it goes
            # nowhere and the page stays as it was; his yes makes the action that made it again.
            reply = client.send.Fetch.fulfillRequest(params={"requestId": rid, "responseCode": 204,
                                                             "responseHeaders": []}, session_id=session)
        elif verdict == GO:
            reply = client.send.Fetch.continueRequest(params={"requestId": rid}, session_id=session)
        else:
            logger.info("[browser] a request was %s: %s", "stopped" if verdict == STOP else "blocked",
                        urlsplit(request.get("url", "")).hostname)
            reply = client.send.Fetch.failRequest(params={"requestId": rid, "errorReason": "BlockedByClient"},
                                                  session_id=session)
        answer(reply)

    def on_response(event: Dict[str, Any], session: Optional[str] = None) -> None:
        if gate.sent_id and event.get("requestId") == gate.sent_id:
            gate.sent_status = int((event.get("response") or {}).get("status") or 0)

    def on_socket(event: Dict[str, Any], session: Optional[str] = None) -> None:
        # Blocked before its handshake; one that was made anyway stops the fill. A search with
        # nothing of his watched reads the site as anyone would (no sign-in of his, nothing he
        # typed): its page's own websocket carries nothing of his, so it stays blocked and logged.
        url = str(event.get("url") or "")
        gate.blocked.append(("WEBSOCKET", url))
        if gate.browsing and not gate.typed:
            return
        gate.stop(SOCKET, host_of(url))

    def on_attached(event: Dict[str, Any], session: Optional[str] = None) -> None:
        new = event.get("sessionId")
        info = event.get("targetInfo") or {}
        target = info.get("targetId") or new
        if not new:
            return
        url = str(info.get("url") or "")
        # A new tab or window on another site has no place in a fill: it is closed, never covered
        # and never run.
        foreign_tab = (not gate.browsing and info.get("type") == "page" and url[:4].lower() == "http"
                       and gate.away(url))
        fresh = target not in covered
        covered.add(target)
        if info.get("type") == "page" and not foreign_tab:
            gate.sessions.setdefault(target, new)

        def let_go():
            return client.send.Runtime.runIfWaitingForDebugger(session_id=new)

        async def hold_then_go():
            try:
                if foreign_tab:
                    gate.blocked.append(("NEWTAB", url))
                    logger.info("[browser] a new tab to another site was closed: %s", urlsplit(url).hostname)
                    await within(client.send.Target.closeTarget(params={"targetId": target}))
                    return
                if fresh:
                    alone = (event.get("waitingForDebugger") and info.get("type") == "page"
                             and info.get("canAccessOpener") is False)
                    await _cover(client, gate, new, str(info.get("type") or ""), let_go if alone else None)
                    if alone:
                        return
            except _WIRE_ERRORS:
                # A target the gate is not on never runs. One already gone (a frame that closed
                # while the gate was put on it: ads and consent frames do) ran nothing; one still
                # there, or one we cannot tell about, stops the fill.
                if not await _still_there(client, target):
                    return
                gate.stop("uncovered", host_of(str(info.get("url") or "")))
                return
            if event.get("waitingForDebugger"):
                await let_go()
        covering.setdefault(target, asyncio.ensure_future(hold_then_go()))

    def on_cut(reading: "asyncio.Future") -> None:
        # Our connection's reader ended without our stopping it: the connection dropped.
        if not reading.cancelled():
            gate.stop(CUT)

    try:
        client.register.Fetch.requestPaused(on_paused)
        client.register.Network.webSocketCreated(on_socket)
        client.register.Network.responseReceived(on_response)
        client.register.Target.attachedToTarget(on_attached)
        await within(client.send.Target.setAutoAttach(
            params={"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}))
        if not gate.browsing:
            try:
                await within(client.send.Fetch.enable(params={"patterns": _ANY_PAGE}))
            except RuntimeError as exc:
                # A browser that cannot be asked as a whole: the page guard alone stops a new
                # window at its source, and every tab still has the gate on it.
                logger.warning("[browser] the browser itself is not asked about new windows: %s", exc)
        targets = (await within(client.send.Target.getTargets())).get("targetInfos") or []
        for t in targets:
            if t.get("type") != "page":
                continue
            if t["targetId"] in covered:
                # Attached by itself a moment ago: a page opened before the gate is on its tab
                # would load unseen.
                await covering[t["targetId"]]
                continue
            covered.add(t["targetId"])
            session = (await within(client.send.Target.attachToTarget(
                params={"targetId": t["targetId"], "flatten": True})))["sessionId"]
            gate.sessions[t["targetId"]] = session
            await _cover(client, gate, session)
        # cdp-use's reader of the connection (`PROVEN`): it ends once the connection drops.
        reading = client._message_handler_task
        if reading is None or reading.done():
            raise ConnectionError("the gate's connection is not open")
        reading.add_done_callback(on_cut)
    except _WIRE_ERRORS as exc:  # whatever stops the gate stops the fill
        raise GateError(f"the gate could not be put on: {type(exc).__name__}") from exc
