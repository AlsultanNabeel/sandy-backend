"""Pictures, her voice and the vectors reach the cost figures (B7b-04), and read-alouds asked for at
once cannot all pass the last minute of the day."""
from __future__ import annotations

import base64
import io
import wave
from types import SimpleNamespace as NS

import mongomock
import pytest

from app.api import metering
from app.features import pricing, trace_store, usage_store
from app.integrations import azure_flux, embeddings, gemini_tts


class _Answer:
    status_code = 200
    text = ""

    def json(self):
        return {"data": [{"b64_json": base64.b64encode(b"png").decode()}]}


def _rows(db):
    return list(db.sandy_traces.find({}))


@pytest.fixture
def app(monkeypatch):
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    db = mongomock.MongoClient().db
    client = create_app(mongo_db=db).test_client()
    return NS(db=db, client=client, h={"Authorization": f"Bearer {make_token('user', user_id='u1')}"})


@pytest.mark.parametrize("edit,fee", [(False, "flux_image"), (True, "flux_edit")])
def test_a_picture_leaves_its_fee_on_the_trace(monkeypatch, edit, fee):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    monkeypatch.setattr(azure_flux.http_read, "call", lambda *a, **k: _Answer())
    trace = trace_store.Trace("u1", "chat")
    with trace_store.using(trace):
        assert (azure_flux.edit_image_azure("x", b"img") if edit else azure_flux.generate_image_azure("x")) == b"png"
    assert trace.fees == [{"what": fee, "usd": pricing.FEES[fee]}] and trace.cost() > 0


def test_a_picture_that_timed_out_is_billed_too(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")

    def slow(*a, **k):
        raise azure_flux.requests.Timeout()
    monkeypatch.setattr(azure_flux.http_read, "call", slow)
    trace = trace_store.Trace("u1", "chat")
    with trace_store.using(trace), pytest.raises(azure_flux.FluxTimedOut):
        azure_flux.generate_image_azure("x")
    assert trace.cost() == pricing.FEES["flux_image"]


def test_the_image_route_keeps_a_row_for_it(app, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    monkeypatch.setattr(azure_flux.http_read, "call", lambda *a, **k: _Answer())
    assert app.client.post("/api/image", json={"prompt": "a cat"}, headers=app.h).status_code == 200
    row = _rows(app.db)[-1]
    assert row["routed_by"] == "image" and row["cost_usd"] == pricing.FEES["flux_image"]


def test_a_vector_and_her_voice_are_model_calls(monkeypatch):
    client = NS(embeddings=NS(create=lambda **k: NS(
        model="text-embedding-3-small", usage=NS(prompt_tokens=1000), data=[NS(embedding=[0.1])])))
    monkeypatch.setattr(embeddings, "_get_client", lambda: client)
    said = NS(usage_metadata=NS(prompt_token_count=10, candidates_token_count=500), candidates=[
        NS(content=NS(parts=[NS(inline_data=NS(data=b"\0\0", mime_type="audio/L16;rate=24000"))]))])
    monkeypatch.setattr(gemini_tts, "_get_genai_client", lambda key: NS(models=NS(generate_content=lambda **k: said)))
    trace = trace_store.Trace("u1", "chat")
    with trace_store.using(trace):
        assert embeddings.embed("x") == [0.1]
        assert gemini_tts.synthesize_voice_with_gemini("hello", api_key="k")
    assert [c["tokens_in"] for c in trace.model_calls] == [1000, 10]
    assert trace.cost() == pytest.approx(1000 * 0.02e-6 + 10 * 1e-6 + 500 * 20e-6)


def _wav(seconds):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 24000 * seconds)
    return buf.getvalue()


def test_a_second_read_aloud_sees_what_the_first_took(app, monkeypatch):
    usage_store.add_voice_seconds("u1", metering.voice_seconds_left("u1") - 2)
    second = []

    def speak(text, mood="neutral"):
        if not second:
            second.append(None)
            second[0] = app.client.post("/api/voice/tts", json={"text": "y" * 140}, headers=app.h).status_code
        return _wav(1)
    monkeypatch.setattr(gemini_tts, "synthesize_voice_with_gemini", speak)
    r = app.client.post("/api/voice/tts", json={"text": "x" * 140}, headers=app.h)
    assert r.status_code == 200 and second == [429]
    assert metering.voice_seconds_left("u1") == pytest.approx(1, abs=0.01)


def test_speech_that_was_not_made_costs_no_minutes(app, monkeypatch):
    before = metering.voice_seconds_left("u1")
    monkeypatch.setattr(gemini_tts, "synthesize_voice_with_gemini", lambda text, mood="neutral": None)
    assert app.client.post("/api/voice/tts", json={"text": "x" * 140}, headers=app.h).status_code == 503
    assert metering.voice_seconds_left("u1") == pytest.approx(before, abs=0.01)
