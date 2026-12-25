"""The voice call's own code, every file of `api/voice_ws` together: what a test says is there, or
never there, and what it puts in place of a part, holds whichever of the files it is written in."""
import importlib
from pathlib import Path

VOICE = Path(__file__).resolve().parents[1] / "cloud" / "app" / "api" / "voice_ws"


def call_source() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(VOICE.glob("*.py")))


def fake_in_call(monkeypatch, name: str, fake) -> None:
    """``fake`` for ``name`` in every file of the call that uses it, the one that defines it aside."""
    users = [importlib.import_module(f"app.api.voice_ws.{p.stem}")
             for p in sorted(VOICE.glob("*.py")) if p.stem != "__init__"]
    users = [m for m in users if hasattr(m, name)
             and getattr(getattr(m, name), "__module__", "") != m.__name__]
    assert users, f"no file of the call uses {name}"
    for module in users:
        monkeypatch.setattr(module, name, fake)
