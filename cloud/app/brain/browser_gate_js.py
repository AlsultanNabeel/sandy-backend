"""What runs in every page of a fill or a search before the page's own scripts: the page's half
of the network gate (`browser_gate`)."""

from __future__ import annotations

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
