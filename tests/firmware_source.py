"""The robot's voice and face as the tests read them: all of `sandy_voice*.c`, all of
`sandy_face*.c`. A check on what the code does reads every part of it, not the file a function
sits in today, so moving a function between the parts breaks no test."""
from __future__ import annotations

from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"


def _parts(name: str) -> str:
    # Headers go last: a search by name finds the code first, not its prototype.
    files = [*sorted(MAIN.glob(f"{name}*.c")), *sorted(MAIN.glob(f"{name}*.h"))]
    assert files, name
    return "\n".join(f.read_text(encoding="utf-8") for f in files)


def voice_source() -> str:
    return _parts("sandy_voice")


def face_source() -> str:
    return _parts("sandy_face")
