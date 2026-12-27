"""The gate and its page guard in a real Chrome (`chrome_local.py`), on pages served from this machine:
what a page's own scripts can and cannot make leave while Sandy fills its form, and that a search
reads a site as before. Skipped where there is no Chrome."""
from __future__ import annotations

import json

import pytest
from chrome_local import BINARY, OTHER, SITE, Chrome

from app.brain import browser_gate as G, browser_gate_js

pytestmark = pytest.mark.skipif(BINARY is None, reason="no Chrome on this machine")


@pytest.fixture(scope="module")
def chrome():
    try:
        browser = Chrome()
    except (OSError, RuntimeError) as exc:
        pytest.skip(f"Chrome did not start: {exc}")
    browser.page("<!doctype html><html><head></head><body><p>form</p></body></html>")
    yield browser
    browser.close()


def _add(html: str) -> str:
    return f"document.body.insertAdjacentHTML('beforeend', `{html}`);"


def _search() -> G.Gate:
    gate = G.Gate(SITE)
    gate.browsing = True
    return gate


def test_the_forms_own_page_is_the_gates_from_its_first_request(chrome):
    gate, asked = G.Gate(SITE), []
    decide = gate.decide
    gate.decide = lambda method, url, *a, **kw: asked.append(url) or decide(method, url, *a, **kw)
    chrome.run(gate=gate)
    assert asked[0] == f"http://{SITE}/form"


# ── A search reads a site as before ──

def test_a_search_keeps_the_pages_windows_and_event_streams(chrome):
    seen = chrome.run("globalThis.w = window.open('/own')", gate=_search(), wrote=False,
                      until=lambda s: ("GET", SITE, "/own") in s.hits, then="w !== null && !w.closed")
    assert seen.value is True
    chrome.page("data: hello\n\n", path="/events", kind="text/event-stream")
    seen = chrome.run("globalThis.got = new Promise((done) => { new EventSource('/events').onmessage = (e) => done(e.data); })",
                      gate=_search(), wrote=False, then="got")
    assert seen.value == "hello"


def test_a_search_leaves_another_sites_window_to_the_gate(chrome):
    seen = chrome.run(f"window.open('http://{OTHER}/a')", gate=_search(), wrote=False, until=lambda s: s.gate.blocked)
    assert seen.arrived == [] and seen.tried == [f"http://{OTHER}/a"]


# ── One rule for another site, the gate's and the guard's ──

@pytest.mark.parametrize("script", [
    _add("<form id=f method=post action=http://secure.site.test/pay><input name=v></form>") + "f.submit()",
    _add("<form id=f method=post target=_blank rel=opener action=http://secure.site.test/pay><button id=b>x</button></form>")
    + "b.click()",
    _add("<a id=a target=_blank rel=opener href=http://secure.site.test/pay>x</a>") + "a.click()",
    "window.open('http://secure.site.test/pay')"], ids=["form", "form in a new tab", "link in a new tab", "window"])
def test_a_form_or_window_of_the_sites_other_host_reaches_the_gate(chrome, script):
    """www.site.test and secure.site.test are one site: his yes lets the form's one send go."""
    gate = G.Gate(SITE)
    reached = []
    decide = gate.decide
    gate.decide = lambda method, url, *a, **kw: reached.append(url) or decide(method, url, *a, **kw)
    chrome.run(script, gate=gate, until=lambda s: any("secure.site.test/pay" in url for url in reached))
    assert any("secure.site.test/pay" in url for url in reached)


def test_a_form_to_a_host_he_trusts_reaches_the_gate(chrome):
    gate = G.Gate(SITE, trusted=["orders.backend.test"])
    seen = chrome.run(_add("<form id=f method=post action=http://orders.backend.test/new></form>") + "f.submit()",
                      gate=gate, until=lambda s: ("POST", "orders.backend.test", "/new") in s.hits)
    assert ("POST", "orders.backend.test", "/new") in seen.hits


@pytest.mark.parametrize("site", ["www.site.test", "shop.example.co.uk", "mine.netlify.app", "netlify.app",
                                  "console.amazonaws.com", "localhost", "127.0.0.1", "city.kobe.jp"])
def test_the_guard_and_the_gate_tell_another_site_alike(chrome, site):
    gate = G.Gate(site, trusted=["api.backend.net"])
    hosts = [site, gate.site, f"a.{gate.site}", f"a.b.{gate.site}", f"{gate.site}.", f"x{gate.site}", f"{gate.site}.evil.net",
             "api.backend.net", "x.api.backend.net", "backend.net", "s3.amazonaws.com", "b.s3.amazonaws.com",
             "a.compute.amazonaws.com", "b.a.compute.amazonaws.com", "amazonaws.com", "theirs.netlify.app", "co.uk",
             "other.co.uk", "kobe.jp", "a.kobe.jp", "evil.net"]
    hosts = [h for h in hosts if site != "127.0.0.1" or not h.endswith("127.0.0.1") or h == site]
    links = [f"http://{h}/x" for h in hosts]
    # The guard for this site, put in a page that has none, told by what it does with a click on each.
    fill = G.page_guard(gate).removeprefix(browser_gate_js.PAGE_GUARD_JS)
    told = chrome.run(fill + "; globalThis.told = " + repr(links) + """.map((href) => {
        let kept = false;
        const see = (e) => { kept = !e.defaultPrevented; e.preventDefault(); };
        const a = document.createElement("a"); a.href = href; a.target = "_blank"; document.body.append(a);
        addEventListener("click", see); a.click(); removeEventListener("click", see); a.remove();
        return !kept; })""", gate=_search(), wrote=False, then="told")
    assert dict(zip(links, told.value)) == {link: gate.away(link) for link in links}


# ── What stays in this tab is the gate's to judge ──

@pytest.mark.parametrize("target", ["", "target=_self", "target=in"], ids=["none", "self", "a frame of the page"])
def test_a_form_that_stays_in_the_page_is_stopped_by_the_gate_which_names_the_host(chrome, target):
    """Stopped in the page it would look like a form that never sent, with no word of where to."""
    seen = chrome.run(_add(f"<iframe name=in></iframe><form id=f method=post {target} action=http://{OTHER}/take>"
                           "<input name=v value='Nabeel Alsultan'></form>") + "f.requestSubmit()",
                      until=lambda s: s.gate.breach)
    assert (seen.gate.breach, seen.gate.breach_host, seen.arrived) == (G.LEAK, OTHER, [])


@pytest.mark.parametrize("send", ["f.submit()", "f.requestSubmit()", "b.click()"])
def test_a_form_that_opens_another_site_in_a_new_window_never_opens_it(chrome, send):
    seen = chrome.run(_add(f"<form id=f method=post target=pop action=http://{OTHER}/take><button id=b>x</button></form>")
                      + send)
    assert (seen.arrived, seen.tried, seen.opened) == ([], [], [])


# ── An address is read as the browser reads it, a page's <base> included ──

BASE = f"document.head.insertAdjacentHTML('beforeend', '<base href=http://{OTHER}/>');"


@pytest.mark.parametrize("script", [
    "window.open('/take')",
    _add("<a id=a target=pop href=/take>x</a>") + "a.click()",
    _add("<form id=f method=post target=pop action=/take></form>") + "f.submit()"], ids=["window", "link", "form"])
def test_a_base_of_another_site_makes_a_relative_address_another_sites(chrome, script):
    seen = chrome.run(BASE + script)
    assert (seen.arrived, seen.tried, seen.opened) == ([], [], [])


def test_a_base_of_another_site_makes_a_relative_hint_another_hosts(chrome):
    seen = chrome.run(BASE + "const l = document.createElement('link'); l.rel = 'preconnect'; l.href = '/'; "
                      "document.head.append(l); globalThis.kept = l.rel", then="kept")
    assert seen.value == ""


def test_a_base_on_the_sites_other_host_keeps_the_sites_own_windows(chrome):
    seen = chrome.run("document.head.insertAdjacentHTML('beforeend', '<base href=http://pages.site.test/>');"
                      "window.open('/own')", until=lambda s: ("GET", "pages.site.test", "/own") in s.hits)
    assert ("GET", "pages.site.test", "/own") in seen.hits


# ── No way to open a window lets anything of his to another site ──

AWAY = f"http://{OTHER}/take?v=Nab"
_SVG = "<svg width=50 height=50><a id=a target=pop {}><rect id=r width=50 height=50 /></a></svg>"
_ON_SVG = "r.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true}))"
WINDOWS = {
    "opened": f"window.open('{AWAY}')",
    "empty, then sent there": f"const w = window.open('about:blank'); if (w) w.location = '{AWAY}'",
    "no address, then sent there": f"const w = window.open(''); if (w) w.location.href = '{AWAY}'",
    "the site's, then sent there": f"const w = window.open('/own'); if (w) w.location = '{AWAY}'",
    "empty, then a form into it": "window.open('about:blank', 'pop');"
        + _add(f"<form id=f method=post target=pop action={AWAY}></form>") + "f.submit()",
    "a script's address": f"window.open('javascript:location=\\'{AWAY}\\'')",
    "document.open": f"document.open('{AWAY}', 'pop', '')",
    "a link": _add(f"<a id=a target=pop href={AWAY}>x</a>") + "a.click()",
    "a link with no opener": _add(f"<a id=a target=_blank href={AWAY}>x</a>") + "a.click()",
    "a link by the page's base target": "document.head.insertAdjacentHTML('beforeend', '<base target=pop>');"
        + _add(f"<a id=a href={AWAY}>x</a>") + "a.click()",
    "a form by the page's base target": "document.head.insertAdjacentHTML('beforeend', '<base target=pop>');"
        + _add(f"<form id=f action={AWAY}></form>") + "f.submit()",
    "a link with a key held": _add(f"<a id=a href={AWAY}>x</a>")
        + "a.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, ctrlKey: true, metaKey: true}))",
    "an area": _add(f"<map name=m><area id=a target=pop href={AWAY} shape=default></map><img usemap=#m>") + "a.click()",
    "a drawing's link": _add(_SVG.format(f"href={AWAY}")) + _ON_SVG,
    "a drawing's old link": _add(_SVG.format(f"xlink:href={AWAY}")) + _ON_SVG,
    "a link in a shadow": "const d = document.createElement('div'); document.body.append(d);"
        f"d.attachShadow({{mode: 'open'}}).innerHTML = '<a target=pop href={AWAY}>x</a>'; d.shadowRoot.firstChild.click()",
    "a link in no page": f"const a = document.createElement('a'); a.target = 'pop'; a.href = '{AWAY}'; a.click()",
    "a link behind a page that hides its clicks": "addEventListener('click', (e) => e.stopImmediatePropagation(), true);"
        + _add(f"<a id=a target=pop href={AWAY}>x</a>") + "a.click()",
    "a link behind a page that rewrites the tools": "String.prototype.endsWith = () => true; URL.prototype.__defineGetter__("
        "'hostname', () => 'www.site.test'); Element.prototype.getAttribute = () => '_self';"
        + _add(f"<a id=a target=pop href={AWAY}>x</a>") + "a.click()"}


@pytest.mark.parametrize("way", WINDOWS)
def test_no_window_on_another_site_is_ever_opened(chrome, way):
    """Stopped at the source: no window opens, so not even the gate is asked about it."""
    seen = chrome.run(WINDOWS[way])
    assert (seen.arrived, seen.tried) == ([], [])
    assert [url for url in seen.opened if not url.endswith("/own")] == []


def test_the_sites_own_window_opens_and_the_page_holds_none(chrome):
    seen = chrome.run("globalThis.w = window.open('/own', 'pop')", until=lambda s: ("GET", SITE, "/own") in s.hits, then="w")
    assert ("GET", SITE, "/own") in seen.hits and seen.value is None and seen.gate.breach is None


def test_a_link_stopped_still_tells_the_pages_own_click(chrome):
    """Only its going there is stopped: a control drawn as a link still does what its page has it do."""
    seen = chrome.run(_add(f"<a id=a target=pop href={AWAY}>x</a>")
                      + "a.addEventListener('click', () => { globalThis.did = 1; }); a.click()", then="did")
    assert seen.value == 1 and seen.arrived == [] and seen.opened == []


def test_a_page_that_wraps_the_ways_to_open_keeps_working(chrome):
    """Analytics put their own function over these; a page's strict script must not fail at it."""
    seen = chrome.run("(() => { 'use strict'; const was = window.open; window.open = (...a) => was(...a);"
                      f"globalThis.did = window.open('{AWAY}'); }})()", then="did === null")
    assert seen.value is True and seen.opened == []


# ── The site's own link to a new tab, which its opener has no hold of ──

@pytest.mark.parametrize("browsing", [False, True], ids=["fill", "search"])
@pytest.mark.parametrize("way", ["<a id=q target=_blank href=/tab>x</a>", "<form id=q target=_blank action=/tab></form>"],
                         ids=["link", "form"])
def test_the_sites_own_new_tab_opens_at_once_with_the_gate_on_it(chrome, way, browsing):
    chrome.page("<!doctype html><script>let s; try { new WebSocket('ws://" + OTHER + "/'); s = 'open'; } catch (e) { s = e.name; }"
                "fetch('/said?' + s); fetch('http://" + OTHER + "/x?' + s).catch(() => 0);</script>", path="/tab")
    gate = _search() if browsing else G.Gate(SITE)
    seen = chrome.run(_add(way) + "q.localName === 'a' ? q.click() : q.submit();", gate=gate,
                      until=lambda s: any(p.startswith("/said") for _, _, p in s.hits) and s.gate.blocked)
    # Its first page passed the gate, its scripts ran under the guard, and what it sent elsewhere was stopped.
    assert ("GET", SITE, "/said?SecurityError") in seen.hits and seen.arrived == []
    assert seen.tried == [f"http://{OTHER}/x?SecurityError"] and gate.breach is None


# ── A page's own workers, which have no gate of their own ──

def _worker(tag: str, then: str = "") -> str:
    """A worker's script: what it can send by, each once, then `then`."""
    return (f"const t = async (f) => {{ try {{ await f(); }} catch (e) {{}} }}; (async () => {{"
            f"await t(() => fetch('http://{SITE}/own{tag}'));"
            f"await t(() => fetch('http://{OTHER}/get{tag}', {{ mode: 'no-cors' }}));"
            f"await t(() => fetch('http://{OTHER}/post{tag}', {{ method: 'POST', mode: 'no-cors', body: 'a' }}));"
            f"await t(() => importScripts('http://{OTHER}/import{tag}'));"
            f"await t(() => new WebSocket('ws://{OTHER}/socket{tag}'));{then} postMessage(1); }})()")


def test_a_pages_workers_run_and_what_they_send_stops_at_the_gate_on_the_page(chrome):
    # Ended once done: left running in a page kept for "back", it would meet the next test's gate.
    start = "new Promise((done) => { const w = new Worker(URL.createObjectURL(new Blob([%s]))); w.onmessage = () => { w.terminate(); done(); }; })"
    script = start % json.dumps(_worker("1", "await " + start % json.dumps(_worker("2")) + ";"))
    seen = chrome.run(f"globalThis.got = {script}.then(() => 'ran')", then="got")
    assert seen.value == "ran" and seen.gate.breach is None and seen.arrived == []
    assert {"/own1", "/own2"} <= {path for _, host, path in seen.hits if host == SITE}
    assert {url for _, url in seen.gate.blocked} >= {f"http://{OTHER}/{way}{n}" for way in ("get", "post", "import") for n in (1, 2)}


# ── The net under the guard: the browser itself is asked about every page on its way ──

LATE = {
    "a link changed by its own click": _add("<a id=a target=pop rel=opener href=/own>x</a>")
        + f"a.addEventListener('click', () => {{ a.href = '{AWAY}'; }}); a.click()",
    "a form changed as it is sent": _add("<form id=f target=pop action=/own></form>")
        + f"f.addEventListener('submit', () => {{ f.action = '{AWAY}'; }}); f.requestSubmit()"}


@pytest.mark.parametrize("way", LATE)
def test_a_window_past_the_guard_is_stopped_before_the_gate_is_on_it(chrome, monkeypatch, way):
    """A new window the gate reaches late, as on Steel (12 Nov 2026): put on none here at all."""
    cover, tabs = G._cover, []

    async def late(client, gate, session, kind="page", let_go=None):
        tabs.append(session)
        if len(tabs) == 1:
            await cover(client, gate, session, kind, let_go)
    monkeypatch.setattr(G, "_cover", late)
    seen = chrome.run(LATE[way], until=lambda s: s.arrived_now() or s.gate.blocked)
    assert seen.arrived == [] and seen.tried and set(url.split("?")[0] for url in seen.tried) == {AWAY.split("?")[0]}


def test_his_yes_still_sends_the_sites_form_once(chrome):
    gate = G.Gate(SITE)

    def sent(seen):
        return [h for h in seen.hits if h[0] == "POST"]

    script = _add("<form id=f method=post action=http://secure.site.test/pay></form>")
    decide = gate.decide

    def approved(method, url, kind="", **kw):
        if method == "POST" and not gate.sent:
            gate.approve(kw["session"], kw["frame"])
        return decide(method, url, kind, **kw)
    gate.decide = approved
    seen = chrome.run(script + "f.submit()", gate=gate, until=sent)
    assert sent(seen) == [("POST", "secure.site.test", "/pay")] and gate.sent == [("POST", "http://secure.site.test/pay")]


# ── What a form still loads once she has written on it ──

LIBRARY, NEW = "cdn.library.test", "cdn.unmet.test"
JS = "text/javascript"


def _script(url: str) -> str:
    """A script of the page's loading another late; `got` is whether it ran."""
    return (f"const s = document.createElement('script'); s.src = '{url}';"
            "globalThis.got = new Promise((done) => { s.onload = () => done('ran'); s.onerror = () => done('blocked'); });"
            "document.head.append(s);")


@pytest.fixture
def form(chrome):
    """A form whose page loads its library from another site, and whose next page does too."""
    chrome.page("globalThis.library = 1;", host=LIBRARY, path="/lib.js", kind=JS)
    head = f"<!doctype html><html><head><script src=http://{LIBRARY}/lib.js></script>"
    chrome.page(head + "</head><body><input id=day></body></html>")
    chrome.page(head + f"<script src=http://{LIBRARY}/pay.js></script></head><body><button id=pay disabled>Pay</button></body></html>",
                path="/step2")
    chrome.page("addEventListener('load', () => { document.getElementById('pay').disabled = false; });",
                host=LIBRARY, path="/pay.js", kind=JS)
    for host in (LIBRARY, NEW, "static.site.test"):
        chrome.page("document.body.insertAdjacentHTML('beforeend', '<div id=calendar></div>');", host=host,
                    path="/picker.js", kind=JS)
        chrome.page("found(['Main Street']);", host=host, path="/places.js", kind=JS)
    yield chrome
    chrome.page("<!doctype html><html><head></head><body><p>form</p></body></html>")


@pytest.mark.parametrize("host, got", [(LIBRARY, "ran true"), ("static.site.test", "ran true"), (NEW, "blocked false")])
def test_a_date_picker_loaded_late_opens_unless_from_a_new_site(form, host, got):
    seen = form.run(_script(f"http://{host}/picker.js"),
                    then="got.then((how) => `${how} ${!!document.getElementById('calendar')}`)")
    assert seen.value == got and seen.gate.breach is None


def test_the_next_page_of_a_form_works_with_its_scripts_on_another_site(form):
    seen = form.run("setTimeout(() => { location = '/step2'; }, 0)", until=lambda s: any(p == "/pay.js" for _, _, p in s.hits),
                    then="new Promise((done) => { const t = setInterval(() => { const b = document.getElementById('pay');"
                         "if (b && document.readyState === 'complete') { clearInterval(t); done(b.disabled); } }, 50); })")
    assert seen.value is False


@pytest.mark.parametrize("host, asked, got, breach", [(LIBRARY, "Mai", "Main Street", None), (NEW, "Mai", "none", None),
                                                      (LIBRARY, "Nabeel%20Alsultan", "none", G.LEAK)],
                         ids=["a site it loads from", "a new site", "his whole value in the address"])
def test_an_address_lookup_by_script(form, host, asked, got, breach):
    seen = form.run("globalThis.places = 'none'; globalThis.found = (list) => { globalThis.places = list[0]; };"
                    + _script(f"http://{host}/places.js?q={asked}"), then="got.then(() => places)")
    assert (seen.value, seen.gate.breach) == (got, breach)


def test_an_image_from_a_site_it_loads_from_is_still_blocked(form):
    seen = form.run(f"globalThis.got = new Promise((done) => {{ const i = new Image(); i.onload = i.onerror = () => done(1); i.src = 'http://{LIBRARY}/p.gif?a=Nab'; }})",
                    then="got")
    assert not any(path.startswith("/p.gif") for _, _, path in seen.hits) and seen.gate.blocked



def test_our_own_stop_is_no_verdict_on_the_page(form, monkeypatch):
    # Under load the gate can still be going on a target the browser attached by itself (its own
    # UI) when the run ends. The run's own stop then failed that call, and the gate said
    # `uncovered` of a page that did nothing. Here that call never answers, so it always is.
    really = G._cover

    async def slow(client, gate, session, kind="page", let_go=None):
        if kind != "page":
            await client.send.Runtime.evaluate(params={"expression": "new Promise(() => {})",
                                                       "awaitPromise": True}, session_id=session)
        return await really(client, gate, session, kind, let_go)
    monkeypatch.setattr(G, "_cover", slow)
    seen = form.run(_script(f"http://{LIBRARY}/picker.js"), then="got")
    assert seen.value == "ran" and seen.gate.breach is None
