"""The server's own calls to outside services on a weak line: a trickle, a stall, a cut and a
line that fails once. Each ends within its time with a clear failure, and a paid call is sent
once, never again by itself."""

import sys
from datetime import date

import pytest
import requests

from weak_net import timed, weak_server

from app.features import radio_store, rates, weather, web_page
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


def _rates(base, path, monkeypatch):
    monkeypatch.setattr(rates, "WITHIN_S", LIMIT)
    monkeypatch.setattr(rates, "URL", base + path)
    return rates.rate("USD", "ILS", date(2026, 12, 20))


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
    monkeypatch.setattr(web_page, "_public", lambda host: ["127.0.0.1"])
    return web_page._fetch_html(base + path)


CALLS = {"weather": _weather, "rates": _rates, "exa": _exa, "flux": _flux, "image link": _image_link,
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


# ── the model's own client ──

def _model(base, path):
    """The ask, with the client built first: its import and set-up are not the line's time. The
    SDK imports its resources (some 280 modules) the first time one is reached, so it is reached
    here: timed, that import was a second of a loaded run's three."""
    import openai

    from app.utils import http_read
    client = openai.OpenAI(api_key="k", base_url=base + path, max_retries=0, timeout=LIMIT,
                           http_client=http_read.sdk_http())
    create = client.chat.completions.create
    return lambda: create(model="m", messages=[{"role": "user", "content": "hi"}])


def test_the_timed_ask_is_the_line_alone(base):
    """Nothing is imported while the ask is timed: the first ask of a process imported the SDK's
    resources inside the line's time, and a loaded parallel run with coverage went past it."""
    ask = _model(base, "/cut")
    before = set(sys.modules)
    timed(ask)
    assert set(sys.modules) - before == set()


@pytest.mark.parametrize("path", ["/trickle", "/stall", "/cut"])
def test_a_model_answer_on_a_weak_line_ends_in_time(base, path):
    import openai
    out, took = timed(_model(base, path))
    assert took < LIMIT + SLACK, f"the model on {path} took {took:.1f} s"
    assert isinstance(out, (openai.APITimeoutError, openai.APIConnectionError)), out


def test_every_model_client_ends_its_answer_in_time():
    """Each OpenAI client the server builds goes through `http_read.sdk_http`: one built without
    it waits for a trickle for ever."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "cloud/app"
    bare = []
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"\b(?:Azure)?OpenAI\((?:[^()]|\([^()]*\))*\)", text):
            if "http_client=http_read.sdk_http()" not in m.group(0):
                bare.append(f"{path.relative_to(root)}:{text[:m.start()].count(chr(10)) + 1}")
    assert not bare, bare
