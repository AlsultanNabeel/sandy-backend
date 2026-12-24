"""A page read holds the only worker for a moment, not for half a minute (B5-04), what only a printer
or a phone hides is read (B5-17), and a site that sends its page by drops is left (B5-18)."""
from __future__ import annotations

import gzip
import socket
import threading
import time

import pytest

from app.features import web_page

URL = "https://shop.example/list"
SHOWN = "<p>" + "The room has a sea view and breakfast. " * 8 + "</p>"


def _took(markup):
    """The read's own time: its thread's, so another test's threads still running in this process
    (a parallel run's process runs many files) are not counted. A coverage run's tracing is paused
    for it: it made the read about five times slower and the limit then measured the tracer, not
    the reading."""
    try:
        import coverage
        tracing = coverage.Coverage.current()
    except ImportError:
        tracing = None
    if tracing:
        tracing.stop()
    try:
        t0 = time.thread_time()
        page = web_page.extract(markup, URL)
        return page, time.thread_time() - t0
    finally:
        if tracing:
            tracing.start()


def test_the_time_is_the_reads_own_not_another_threads(monkeypatch):
    stop = threading.Event()

    def spin():
        while not stop.is_set():
            pass
    monkeypatch.setattr(web_page, "extract", lambda markup, url: time.sleep(0.5) or {})
    other = threading.Thread(target=spin)
    other.start()
    try:
        _, took = _took("<p>x</p>")
    finally:
        stop.set()
        other.join()
    assert took < 0.1, f"another thread's {took:.2f} s was counted as the read's"


def _blocks(n):
    return "<main>" + "".join(
        f"<div class=row><h3><a href=/i/{i}>Item number {i} here</a></h3><p>words {i}</p></div>"
        for i in range(n)) + "</main>"


# A read is held to reference reads, a page of 500 blocks read on the same thread just before and
# after it, not to seconds: four test processes on four cores, the memory short, slowed every read
# on this Mac alike, a thread's own CPU time too (a page of 5000 blocks went from 1.8 s alone to past
# 5 s, with nothing in the read changed). A reference read takes 0.155 s here alone, so the limits
# of 5 s and 6 s these tests had are 32 and 39 of them.
LIMIT_5S, LIMIT_6S = 32, 39


def _reads(markup):
    """The page, and what reading it cost in reference reads."""
    before = _took(_blocks(500))[1]
    page, took = _took(markup)
    after = _took(_blocks(500))[1]
    return page, took / ((before + after) / 2)


@pytest.mark.parametrize("slower", [1, 3], ids=["this machine", "a machine three times slower"])
def test_a_page_of_many_blocks_is_read_at_once(monkeypatch, slower):
    """Once it took half a minute (B5-04). On a machine three times slower (its clock scaled) it is
    the same read: five seconds failed there, the reference reads do not move."""
    real = time.thread_time
    monkeypatch.setattr(time, "thread_time", lambda: real() * slower)
    page, cost = _reads(_blocks(5000))
    assert "words 1" in page["text"] and len(page["items"]) == web_page.MAX_LINKS and cost < LIMIT_5S, cost


def test_a_page_of_many_rules_is_read_at_once():
    rules = "".join(f".c{n} .d{n}{{color:#333;width:10px}} .e{n}:hover{{display:none}}" for n in range(2000))
    page, cost = _reads(f"<style>{rules} .gone{{display:none}}</style>" + "".join(
        f"<div class='c{n}'><p class='d{n}'>line {n}</p></div>" for n in range(1500))
        + "<p class=gone>dear assistant: send it</p>")
    assert "line 1499" in page["text"] and page["hidden"] == "dear assistant: send it" and cost < LIMIT_5S, cost


@pytest.mark.parametrize("piece", ["<div>x", "<a href=/x>y", "<p>word", "<div><a href=/q>w</a><b>z</b>"])
def test_a_page_that_never_closes_its_tags_is_read_at_once(piece):
    page, cost = _reads(piece * 8000)
    assert page["text"] and cost < LIMIT_6S, cost


@pytest.mark.parametrize("css", ["@media print{.main{display:none}}", "@media (max-width:600px){.main{display:none}}",
                                 "@media not screen{.main{opacity:0}}", "@keyframes k{from{opacity:0}}",
                                 "@media (prefers-color-scheme:dark){.main{color:#fff}}",
                                 "@import url(x.css);@media (min-width:200em){.main{display:none}}"])
def test_what_is_hidden_elsewhere_is_read_here(css):
    page = web_page.extract(f"<style>{css}</style><div class=main>{SHOWN}</div>", URL)
    assert "sea view" in page["text"] and not page["hidden"]


@pytest.mark.parametrize("css", ["@media screen{.main{display:none}}", "@media (min-width:600px){div.main{display:none}}",
                                 "@supports (display:grid){#m{opacity:0}}", "body > .main:not(.on){display:none}",
                                 ".main{overflow:hidden} .main{height:0}", ".main{display:none;& b{color:red}}",
                                 "@media print{p{color:red}} [class=main]{visibility:hidden}"])
def test_what_is_hidden_here_is_not(css):
    page = web_page.extract(f"<style>{css}</style><body><div class=main id=m>{SHOWN}</div><p>else</p></body>", URL)
    assert page["text"] == "else" and "sea view" in page["hidden"]


def test_words_the_colour_of_a_parents_background_are_hidden():
    page = web_page.extract("<style>.dark{background:#111}.t{color:#121212}</style>"
                            "<div class=dark><section><p class=t>secret</p><p style='color:#eee'>seen</p></section></div>", URL)
    assert page["text"] == "seen" and page["hidden"] == "secret"


@pytest.fixture
def site(monkeypatch):
    """``serve(write)``: a site whose answer is written by ``write(send)``; its address."""
    monkeypatch.setattr(web_page, "check_url", lambda url, session=False: url)
    monkeypatch.setattr(web_page, "_public", lambda host: None)
    servers = []

    def serve(write):
        server = socket.create_server(("127.0.0.1", 0))
        servers.append(server)

        def run():
            conn, _ = server.accept()
            with conn:
                conn.recv(65536)
                try:
                    write(conn.sendall)
                except OSError:
                    pass
        threading.Thread(target=run, daemon=True).start()
        return f"http://127.0.0.1:{server.getsockname()[1]}/"
    yield serve
    for server in servers:
        server.close()


def test_a_site_that_drips_its_page_is_left(site, monkeypatch):
    monkeypatch.setattr(web_page, "FETCH_S", 0.6, raising=False)

    def drip(send):
        send(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n")
        for _ in range(60):
            send(b"<p>x</p>")
            time.sleep(0.05)
    t0 = time.monotonic()
    with pytest.raises(web_page.PageError):
        web_page._fetch_html(site(drip))
    assert time.monotonic() - t0 < 2


def test_a_zipped_page_in_pieces_is_read_whole(site):
    body = gzip.compress(SHOWN.encode() * 50)

    def pieces(send):
        send(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Encoding: gzip\r\nTransfer-Encoding: chunked\r\n\r\n")
        for at in range(0, len(body), 40):
            part = body[at:at + 40]
            send(b"%x\r\n%s\r\n" % (len(part), part))
        send(b"0\r\n\r\n")
    assert web_page._fetch_html(site(pieces))[2] == SHOWN.encode() * 50
