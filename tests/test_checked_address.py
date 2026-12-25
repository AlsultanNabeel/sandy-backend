"""A page and a station are opened at the address that was looked at: the name is asked for once a
hop, and the request keeps the site's own name in its Host line."""
from __future__ import annotations

import ipaddress
import socket
import threading

import pytest

from app.features import radio_stream, web_page
from app.utils import http_read

PUBLIC, HERE = "93.184.216.34", "127.0.0.1"
BODY = b"<html><body><p>hello</p></body></html>"


@pytest.fixture
def server():
    """A server on this computer: its port, and the head of every request it was sent."""
    listening, heads = socket.create_server((HERE, 0)), []

    def run():
        while True:
            try:
                conn, _ = listening.accept()
            except OSError:
                return
            with conn:
                heads.append(conn.recv(65536).decode("latin-1"))
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n"
                             b"Connection: close\r\n\r\n" % len(BODY) + BODY)
    threading.Thread(target=run, daemon=True).start()
    yield listening.getsockname()[1], heads
    listening.close()


@pytest.fixture
def names(monkeypatch):
    """The name answers with a public address the first time and with this computer's after it;
    how often it was asked for. A public address is never really dialled."""
    asked = []

    def resolve(host, port, *_a, **_kw):
        try:
            address = str(ipaddress.ip_address(host))
        except ValueError:
            asked.append(host)
            address = PUBLIC if len(asked) == 1 else HERE
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port or 0))]
    real = socket.socket.connect

    def connect(self, where):
        if where[0] == PUBLIC:
            raise ConnectionRefusedError("not dialled in a test")
        return real(self, where)
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setenv("NO_PROXY", "*")
    return asked


@pytest.fixture
def any_port(monkeypatch):
    monkeypatch.setattr(web_page, "check_url", lambda url, session=False: url)


def test_a_page_is_opened_where_it_was_looked_at(server, names, any_port):
    port, heads = server
    with pytest.raises(web_page.PageError) as e:
        web_page._fetch_html(f"http://shop.example:{port}/")
    assert e.value.code == "unreachable" and heads == [] and names == ["shop.example"]


def test_a_station_is_opened_where_it_was_looked_at(server, names, any_port):
    port, heads = server
    with pytest.raises(radio_stream.StreamError) as e:
        radio_stream.open_stream(f"http://radio.example:{port}/live")
    assert e.value.code == "unreachable" and heads == [] and names == ["radio.example"]


def test_the_site_still_hears_its_own_name(server, names):
    port, heads = server
    with http_read.open_at(f"http://shop.example:{port}/a", [PUBLIC, HERE], timeout=5) as resp:
        assert resp.content == BODY
    assert f"Host: shop.example:{port}" in heads[0] and names == []      # the next address is tried


def test_a_certificate_is_still_checked_against_the_name(names, monkeypatch):
    seen = {}

    def wrapped(sock, server_hostname=None, **kw):
        seen["name"] = server_hostname
        raise OSError("far enough")
    monkeypatch.setattr("urllib3.connection._ssl_wrap_socket_and_match_hostname",
                        lambda sock, *, server_hostname, **kw: wrapped(sock, server_hostname))
    listening = socket.create_server((HERE, 0))
    with listening, pytest.raises(http_read.requests.RequestException):
        http_read.open_at(f"https://shop.example:{listening.getsockname()[1]}/", [HERE], timeout=5)
    assert seen["name"] == "shop.example"


def test_no_address_opens_nothing(server):
    port, heads = server
    with pytest.raises(http_read.requests.ConnectionError):
        http_read.open_at(f"http://{HERE}:{port}/", [], timeout=5)
    assert heads == []
