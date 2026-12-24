"""The text of the voice call's own code, every file of `api/voice_ws` together: what a test says is
there, or never there, holds for the call whichever of its files it is written in."""
from pathlib import Path

VOICE = Path(__file__).resolve().parents[1] / "cloud" / "app" / "api" / "voice_ws"


def call_source() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(VOICE.glob("*.py")))
