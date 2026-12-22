"""The gate and its page guard in a real Chrome (`chrome_local.py`), on pages served from this machine:
what a page's own scripts can and cannot make leave while Sandy fills its form, and that a search
reads a site as before. Skipped where there is no Chrome."""
from __future__ import annotations

import pytest
from chrome_local import BINARY, OTHER, SITE, Chrome

from app.brain import browser_gate as G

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
    fill = G.page_guard(gate).removeprefix(G.PAGE_GUARD_JS)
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
