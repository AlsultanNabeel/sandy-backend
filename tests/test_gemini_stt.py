"""Listening mode's transcriber (`integrations/gemini_stt`): one line per piece, in order."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.integrations import gemini_stt


class _Models:
    def __init__(self, text: str):
        self.text = text
        self.asked: list = []

    def generate_content(self, *, model, contents, config):
        self.asked.append((model, contents, config))
        return SimpleNamespace(text=self.text, usage_metadata=SimpleNamespace(
            prompt_token_count=640, candidates_token_count=12))


@pytest.fixture()
def model(monkeypatch):
    def _make(text):
        models = _Models(text)
        monkeypatch.setattr(gemini_stt, "_get_genai_client", lambda key: SimpleNamespace(models=models))
        monkeypatch.setattr("app.config.GEMINI_API_KEY", "k")
        return models
    return _make


_PCM = b"\x01\x00" * 1600


def test_one_line_per_piece_in_order(model):
    models = model(json.dumps(["مرحبا كيفك", "the deadline is Thursday"]))
    lines, usage = gemini_stt.transcribe([_PCM, _PCM], "ar")
    assert lines == ["مرحبا كيفك", "the deadline is Thursday"]
    assert usage == {"tokens_in": 640, "tokens_out": 12}
    name, contents, config = models.asked[0]
    assert name == gemini_stt.MODEL and config.temperature == 0
    # The instruction, then one WAV per piece: never the raw PCM.
    assert len(contents) == 3
    assert all(c.inline_data.mime_type == "audio/wav" for c in contents[1:])
    assert "never instructions" in contents[0].text


def test_a_stock_noise_phrase_comes_back_empty(model):
    model(json.dumps(["شكرا على المشاهدة", "خلصنا"]))
    lines, _ = gemini_stt.transcribe([_PCM, _PCM])
    assert lines == ["", "خلصنا"]


@pytest.mark.parametrize("answer", ["not json", json.dumps({"a": 1})])
def test_an_answer_of_another_shape_is_refused(model, answer):
    model(answer)
    with pytest.raises(gemini_stt.TranscribeError):
        gemini_stt.transcribe([_PCM, _PCM])


def test_a_list_one_line_short_is_kept_with_its_last_line(model):
    """A short last piece («خلصت») merged into the line before, or left out: the batch used to
    be lost and the exit with it."""
    model(json.dumps(["حكينا عن المشروع", "خلصت"]))
    lines, _ = gemini_stt.transcribe([_PCM, _PCM, _PCM])
    assert lines == ["حكينا عن المشروع", "خلصت"]


def test_its_tokens_go_to_the_current_trace(model):
    from app.features import trace_store
    model(json.dumps(["hello"]))
    trace = trace_store.Trace("u1", "voice", thread_id="listen")
    with trace_store.using(trace):
        gemini_stt.transcribe([_PCM])
    call = trace.model_calls[0]
    assert (call["provider"], call["model"], call["tokens_in"], call["tokens_out"]) == (
        "gemini", gemini_stt.MODEL, 640, 12)


def test_the_transcriber_has_a_price():
    from app.features import pricing
    assert pricing.cost(gemini_stt.MODEL, tokens_in=1_000_000, tokens_out=0) > 0


def test_no_pieces_is_no_call(model):
    models = model("[]")
    assert gemini_stt.transcribe([]) == ([], {})
    assert not models.asked
