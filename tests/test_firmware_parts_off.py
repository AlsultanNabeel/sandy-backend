"""The robot builds with a part switched off (25 Dec 2026).

With ENABLE_RADIO, ENABLE_SERVO or ENABLE_VOICE at 0 the firmware did not compile: proc_task
used the radio's and the neck's names outside the #if they are declared under. Nothing showed
it, because the checks build only with every part on (tools/build_feature_matrix.sh builds them
one by one, by hand). A name declared under a switch is used only under that switch."""

from __future__ import annotations

import re
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"
SWITCHES = {"SANDY_RADIO", "ENABLE_SERVO"}


def _guarded(src: str):
    """Each line of code with the plain `#if X` switches it is under."""
    stack: list[str] = []
    for line in re.sub(r"/\*.*?\*/", "", src, flags=re.S).split("\n"):
        line = re.sub(r"//.*", "", line).rstrip()
        m = re.match(r"\s*#\s*(ifdef|ifndef|if|elif|else|endif)\b\s*(.*)", line)
        if not m:
            yield line, set(stack)
        elif m[1].startswith("if"):
            stack.append(m[2])
        elif m[1] == "endif":
            stack.pop()
        else:
            stack[-1] = "not " + stack[-1]   # the other branch is not under the switch


def _declared() -> dict[str, str]:
    """The voice parts' shared variables that exist only under a switch."""
    names = {}
    for line, on in _guarded((MAIN / "sandy_voice_priv.h").read_text(encoding="utf-8")):
        if line.startswith("extern ") and on & SWITCHES:
            for name in re.findall(r"\b(s_\w+)", line):
                names[name] = next(iter(on & SWITCHES))
    return names


def test_a_parts_names_are_used_only_under_its_switch():
    names = _declared()
    assert names["s_radio_confirm_at"] == "SANDY_RADIO" and names["s_turn_to"] == "ENABLE_SERVO"
    bad = []
    for f in sorted(MAIN.glob("sandy_voice*.c")):
        for line, on in _guarded(f.read_text(encoding="utf-8")):
            bad += [f"{f.name}: {name} needs #if {names[name]}: {line.strip()}"
                    for name in re.findall(r"\bs_\w+", line)
                    if name in names and names[name] not in on]
    assert not bad, bad


def test_the_radios_macros_have_an_off_side():
    src = (MAIN / "sandy_voice_priv.h").read_text(encoding="utf-8")
    for macro in ("RADIO_SOCKET", "RADIO_CONFIRMING"):
        assert src.count(f"#define {macro}() ") == 2, macro
        assert f"#define {macro}() (false)" in src, macro
