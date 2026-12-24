"""The server's own calls to outside services on a weak line: a trickle, a stall, a cut and a
line that fails once. Each ends within its time with a clear failure, and a paid call is sent
once, never again by itself."""

import pytest
import requests

from weak_net import timed, weak_server

from app.features import radio_store, weather, web_page
from app.integrations import azure_flux, azure_image, exa_client, steel_client

LIMIT = 1.5
# What one more piece of the answer may add past the limit on a loaded machine.
SLACK = 1.5


@pytest.fixture(scope="module")
def base():
    with weak_server() as url:
        yield url


def _weather(base, path, monkeypatch):
    monkeypatch.setattr(weather, "FETCH_S", LIMIT)
    return weather._fetch_weather(base + path)


def _exa(base, path, monkeypatch):
    monkeypatch.setattr(exa_client, "URL", base + path)
    return exa_client._do_search("q", "key", 3, LIMIT)


def _flux(base, path, monkeypatch):
    monkeypatch.setattr(azure_flux, "_azure_config", lambda: {
        "endpoint": base + path + "#", "api_key": "k", "deployment": "d", "api_version": "x"})
    return azure_flux._flux_request("a cat", "1024x1024", "image", timeout=LIMIT)


def _image_link(base, path, monkeypatch):
    item = type("Item", (), {"b64_json": None, "url": base + path})()
    return azure_image._decode_image_response(type("R", (), {"data": [item]})(), LIMIT)


def _steel(base, path, monkeypatch):
    monkeypatch.setattr(steel_client, "API", base + path + "#")
    monkeypatch.setattr(steel_client.config, "STEEL_API_KEY", "k")
    return steel_client._post("/sessions", {}, timeout=LIMIT)


def _radio(base, path, monkeypatch):
    monkeypatch.setattr(radio_store, "_DIR_TIMEOUT", LIMIT)
    monkeypatch.setattr(radio_store, "_DIRECTORY", base + path)
    monkeypatch.setattr(radio_store, "_servers", [])
    return radio_store._server_list()


def _page(base, path, monkeypatch):
    monkeypatch.setattr(web_page, "FETCH_S", LIMIT)
    monkeypatch.setattr(web_page, "check_url", lambda url: url)
    monkeypatch.setattr(web_page, "_public", lambda host: None)
    return web_page._fetch_html(base + path)


CALLS = {"weather": _weather, "exa": _exa, "flux": _flux, "image link": _image_link,
         "steel": _steel, "radio directory": _radio, "page": _page}


def _failed(out) -> bool:
    """A clear failure: an error the caller already handles, or its own empty answer."""
    return isinstance(out, (requests.RequestException, steel_client.SteelError, azure_flux.FluxTimedOut,
                            web_page.PageError, ValueError)) or out in (None, [])


@pytest.mark.parametrize("name", sorted(CALLS))
@pytest.mark.parametrize("path", ["/trickle", "/stall", "/cut"])
def test_a_weak_line_ends_in_time_with_a_clear_failure(base, monkeypatch, name, path):
    out, took = timed(CALLS[name], base, path, monkeypatch)
    assert took < LIMIT + SLACK, f"{name} on {path} took {took:.1f} s"
    assert _failed(out), f"{name} on {path} gave {out!r}"


@pytest.mark.parametrize("name", ["weather", "exa", "flux", "steel"])
def test_a_line_that_comes_back_is_answered(base, monkeypatch, name):
    out, _ = timed(CALLS[name], base, "/ok", monkeypatch)
    assert not isinstance(out, Exception), out


def test_a_paid_picture_is_asked_for_once_on_a_line_that_fails_once(monkeypatch):
    with weak_server() as fresh:
        sent = []
        real = requests.request

        def counting(method, url, **kw):
            sent.append(url)
            return real(method, url, **kw)
        monkeypatch.setattr(requests, "request", counting)
        out, _ = timed(_flux, fresh, "/flaky", monkeypatch)
    assert out is None and len(sent) == 1
