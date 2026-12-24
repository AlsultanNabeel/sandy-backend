"""FLUX that timed out is still drawing (and billing): falling back to DALL-E then pays
twice and takes two minutes, past the worker's limit. A real failure still falls back."""
from types import SimpleNamespace

import pytest
import requests


@pytest.fixture()
def providers(monkeypatch):
    from app.integrations import azure_flux, azure_image

    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    calls = {"dalle": 0}

    def _dalle(*a, **k):
        calls["dalle"] += 1
        return b"dalle"
    monkeypatch.setattr(azure_image, "generate_image_with_azure_dalle", _dalle)
    monkeypatch.setattr(azure_image, "edit_image_with_azure_gptimg", _dalle)

    def flux_does(fn):
        monkeypatch.setattr(azure_flux.http_read, "call", lambda method, url, **kw: fn(url, **kw))
    return calls, flux_does


def _timeout(*a, **k):
    raise requests.Timeout("read timed out")


def _refused(*a, **k):
    raise requests.ConnectionError("refused")


def test_a_flux_timeout_does_not_fall_back(providers):
    from app.features import vision
    from app.integrations import azure_flux

    calls, flux_does = providers
    flux_does(_timeout)
    # It reaches the caller: the image is billed, so a route keeps the charge.
    with pytest.raises(azure_flux.FluxTimedOut):
        vision.generate_image_with_azure("قطة")
    with pytest.raises(azure_flux.FluxTimedOut):
        vision.edit_image_with_azure(b"img", "خلّيها ليل")
    assert calls["dalle"] == 0


def test_a_flux_failure_still_falls_back(providers):
    from app.features import vision

    calls, flux_does = providers
    flux_does(_refused)
    assert vision.generate_image_with_azure("قطة") == b"dalle"
    assert calls["dalle"] == 1


def test_under_a_budget_flux_waits_no_longer_and_the_fallback_gets_what_is_left(monkeypatch):
    from app.features import vision
    from app.integrations import azure_flux, azure_image

    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    waits = {}

    def _flux(url, **kw):
        waits["flux"] = kw["within"]
        raise requests.ConnectionError("refused")
    monkeypatch.setattr(azure_flux.http_read, "call", lambda method, url, **kw: _flux(url, **kw))
    monkeypatch.setattr(azure_image, "generate_image_with_azure_dalle",
                        lambda prompt, **kw: waits.setdefault("dalle", kw["timeout"]) and b"dalle")
    assert vision.generate_image_with_azure("قطة", budget_s=20) == b"dalle"
    assert waits["flux"] == 20 and 0 < waits["dalle"] <= 20


def test_with_too_little_time_left_there_is_no_fallback(monkeypatch):
    from app.features import vision
    from app.integrations import azure_flux, azure_image

    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    clock = iter([0.0, 19.0])
    monkeypatch.setattr(vision, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(azure_flux.http_read, "call", _refused)
    monkeypatch.setattr(azure_image, "edit_image_with_azure_gptimg",
                        lambda *a, **k: pytest.fail("a fallback with no time left"))
    assert vision.edit_image_with_azure(b"img", "خلّيها ليل", budget_s=20) is None
