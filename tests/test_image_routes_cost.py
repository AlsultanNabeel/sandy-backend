"""The image routes spend money on a provider: nothing reaches it, and nothing is
charged, for a request that was going to be refused anyway. An image takes its unit before
the provider runs (so parallel requests cannot all pass the limit) and gets it back when
nothing was billed; one FLUX is still drawing when the route gives up keeps it."""
import base64

import mongomock
import pytest


@pytest.fixture()
def client(monkeypatch):
    from app.api.server import create_app
    from app.features import usage_store

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    charged = []
    monkeypatch.setattr(usage_store, "check_and_record",
                        lambda *a, **k: charged.append(a) or None)
    # A refund takes its charge back, so `charged` is what the user paid.
    monkeypatch.setattr(usage_store, "refund", lambda *a, **k: charged.pop())
    app = create_app(mongo_db=mongomock.MongoClient().db)
    return app.test_client(), charged


def _bearer(uid="u1"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


_IMAGE = base64.b64encode(b"\xff\xd8 not really a jpeg").decode()


def test_an_endless_question_about_a_photo_never_reaches_the_model(client, monkeypatch):
    from app.features import vision

    c, charged = client
    called = []
    monkeypatch.setattr(vision, "analyze_image_with_azure",
                        lambda *a, **k: called.append(a) or "وصف")
    r = c.post("/api/analyze-image", json={"image": _IMAGE, "question": "ليش؟ " * 20_000},
               headers=_bearer())
    assert r.status_code == 413
    assert not called and not charged


@pytest.mark.parametrize("path, body", [
    ("/api/analyze-image", {"image": "not base64!!"}),
    ("/api/image/edit", {"prompt": "خلّيها ليل", "image": "not base64!!"}),
])
def test_an_image_that_does_not_decode_costs_nothing(client, path, body):
    c, charged = client
    r = c.post(path, json=body, headers=_bearer())
    assert r.status_code == 400
    assert not charged, "a broken upload used up a unit of the day's quota"



def test_a_failed_analysis_is_an_error_and_costs_nothing(client, monkeypatch):
    """It used to answer 200 with «[think] صار خلل…», charged, and the share extension
    saved that line as a task."""
    from app.integrations import openai_client

    c, charged = client

    def _down():
        def _call(**kw):
            raise RuntimeError("model down")
        return _call
    monkeypatch.setattr(openai_client, "chat_fn", _down)
    r = c.post("/api/analyze-image", json={"image": _IMAGE}, headers=_bearer())
    assert r.status_code == 502 and r.get_json()["error"] == "vision_failed"
    assert "[think]" not in r.get_data(as_text=True)
    assert not charged


def test_an_analysis_is_charged_once_it_worked(client, monkeypatch):
    from app.features import vision

    c, charged = client
    monkeypatch.setattr(vision, "analyze_image_with_azure", lambda *a, **k: "قطة نايمة")
    r = c.post("/api/analyze-image", json={"image": _IMAGE}, headers=_bearer())
    assert r.status_code == 200 and r.get_json()["reply"] == "قطة نايمة"
    assert len(charged) == 1


def test_over_the_quota_no_analysis_runs(client, monkeypatch):
    from app.features import usage_store, vision

    c, _ = client
    ran = []
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: "daily_quota_exceeded")
    monkeypatch.setattr(vision, "analyze_image_with_azure", lambda *a, **k: ran.append(1) or "x")
    r = c.post("/api/analyze-image", json={"image": _IMAGE}, headers=_bearer())
    assert r.status_code == 429 and not ran


@pytest.mark.parametrize("path, body, fn", [
    ("/api/image", {"prompt": "قطة"}, "generate_image_with_azure"),
    ("/api/image/edit", {"prompt": "خلّيها ليل", "image": _IMAGE}, "edit_image_with_azure"),
])
def test_a_failed_image_costs_nothing_and_a_drawn_one_is_charged_once(client, monkeypatch, path, body, fn):
    from app.features import vision

    c, charged = client
    monkeypatch.setattr(vision, fn, lambda *a, **k: None)
    r = c.post(path, json=body, headers=_bearer())
    assert r.status_code == 500 and not charged
    monkeypatch.setattr(vision, fn, lambda *a, **k: b"png")
    r = c.post(path, json=body, headers=_bearer())
    assert r.status_code == 200 and r.get_json()["url"].startswith("data:image/png;base64,")
    assert len(charged) == 1


@pytest.mark.parametrize("path, body, fn", [
    ("/api/image", {"prompt": "قطة"}, "generate_image_with_azure"),
    ("/api/image/edit", {"prompt": "خلّيها ليل", "image": _IMAGE}, "edit_image_with_azure"),
])
def test_an_image_route_fits_under_herokus_thirty_seconds(client, monkeypatch, path, body, fn):
    """Heroku's router drops a request that sends nothing for 30 s: the providers get a budget
    under it, never their own 60 s each."""
    from app.features import vision

    c, _ = client
    budgets = []
    monkeypatch.setattr(vision, fn, lambda *a, **k: budgets.append(k.get("budget_s")) or b"png")
    c.post(path, json=body, headers=_bearer())
    assert budgets and budgets[0] is not None and budgets[0] <= 25


def test_over_the_quota_no_image_is_drawn(client, monkeypatch):
    from app.features import usage_store, vision

    c, _ = client
    ran = []
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: "daily_quota_exceeded")
    monkeypatch.setattr(vision, "generate_image_with_azure", lambda *a, **k: ran.append(1) or b"x")
    r = c.post("/api/image", json={"prompt": "قطة"}, headers=_bearer())
    assert r.status_code == 429 and not ran


@pytest.mark.parametrize("path, body, fn", [
    ("/api/image", {"prompt": "قطة"}, "generate_image_with_azure"),
    ("/api/image/edit", {"prompt": "خلّيها ليل", "image": _IMAGE}, "edit_image_with_azure"),
])
def test_an_image_still_drawing_at_flux_keeps_its_charge(client, monkeypatch, path, body, fn):
    from app.features import vision
    from app.integrations.azure_flux import FluxTimedOut

    c, charged = client

    def _late(*a, **k):
        raise FluxTimedOut("Generated")
    monkeypatch.setattr(vision, fn, _late)
    r = c.post(path, json=body, headers=_bearer())
    assert r.status_code == 500
    assert len(charged) == 1, "Azure bills an image it was still drawing"


def test_parallel_images_cannot_all_pass_the_burst_limit(monkeypatch):
    from app.api import metering
    from app.api.server import create_app
    from app.features import vision

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setattr(metering, "FREE_PER_MIN", 1)
    c = create_app(mongo_db=mongomock.MongoClient().db).test_client()
    inner = []

    def _draw(*a, **k):
        if not inner:   # a second request arriving while the first is still drawing
            inner.append(c.post("/api/image", json={"prompt": "كلب"}, headers=_bearer()))
        return b"png"
    monkeypatch.setattr(vision, "generate_image_with_azure", _draw)
    r = c.post("/api/image", json={"prompt": "قطة"}, headers=_bearer())
    assert r.status_code == 200
    assert inner[0].status_code == 429, "both passed a limit of one a minute"


def test_parallel_analyses_cannot_all_pass_the_burst_limit(monkeypatch):
    from app.api import metering
    from app.api.server import create_app
    from app.features import vision

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setattr(metering, "FREE_PER_MIN", 1)
    c = create_app(mongo_db=mongomock.MongoClient().db).test_client()
    inner = []

    def _read(*a, **k):
        if not inner:   # a second request arriving while the first is still reading
            inner.append(c.post("/api/analyze-image", json={"image": _IMAGE}, headers=_bearer()))
        return "قطة"
    monkeypatch.setattr(vision, "analyze_image_with_azure", _read)
    r = c.post("/api/analyze-image", json={"image": _IMAGE}, headers=_bearer())
    assert r.status_code == 200
    assert inner[0].status_code == 429, "both passed a limit of one a minute"
