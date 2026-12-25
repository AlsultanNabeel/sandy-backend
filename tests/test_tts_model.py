"""The read-aloud model's name is one Google serves: without its ending («-preview») Google answers
«not found» and every reply stays silent. The settings example names the same model as the code."""
from pathlib import Path


def test_the_model_asked_is_the_one_google_serves(monkeypatch):
    import importlib

    from app.integrations import gemini_tts
    monkeypatch.delenv("GEMINI_TTS_MODEL", raising=False)
    try:
        name = importlib.reload(gemini_tts)._GEMINI_TTS_MODEL
    finally:
        monkeypatch.undo()
        importlib.reload(gemini_tts)
    assert name == "gemini-3.1-flash-tts-preview"
    example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    assert f"\nGEMINI_TTS_MODEL={name}\n" in example


def test_its_price_is_known():
    from app.features import pricing
    assert pricing._listed("gemini-3.1-flash-tts-preview") == "gemini-3.1-flash-tts"
