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
