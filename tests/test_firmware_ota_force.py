"""«Update now» from the app: the robot installs a new release even on a weak signal.

The `ota` output starts a check (`ota_check_now`). An ordinary check waits for a
better moment when the signal is under `OTA_MIN_RSSI`, so on a weak network the owner's
button did nothing for minutes to an hour. `"force"` skips that wait and nothing else: a
call, an image still on trial, a known-bad release and the signature still stop it, and the
download is still checked against what was signed. These checks read the sources, since the
board cannot run here.
"""
from __future__ import annotations

from pathlib import Path

BRAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"
OTA = (BRAIN / "sandy_ota.c").read_text(encoding="utf-8")
COMMANDS = (BRAIN / "sandy_commands.c").read_text(encoding="utf-8")


def _block(src: str, sig: str) -> str:
    start = src.index(sig)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise AssertionError(f"unbalanced braces after {sig}")


def test_only_the_word_force_forces_and_never_a_url():
    assert 'ota_check_now(!strcmp(val, "force"));' in COMMANDS


def test_the_force_skips_the_weak_signal_wait_and_nothing_else():
    once = _block(OTA, "static ota_result_t ota_check_once(")
    force = once.index("atomic_exchange(&s_ota_force, false)")
    for guard in ("ota_version_is_bad(version)", "ota_release_signed(version",
                  "size > (long)slot->size"):
        assert once.index(guard) < force, guard
    # The weak signal still waits when not forced.
    assert "} else if (rssi != 0 && rssi < OTA_MIN_RSSI) {" in once
    assert once.index("strcasecmp(digest_hex, sha)") > force


def test_a_call_or_an_image_on_trial_still_stops_a_forced_check():
    task = _block(OTA, "static void ota_check_task(")
    assert task.index("if (!s_confirmed)") < task.index("ota_check_once()")
    assert task.index("if (!voice_is_connected())") < task.index("ota_check_once()")


def test_a_force_is_used_once_and_never_inherited_by_a_later_check():
    task = _block(OTA, "static void ota_check_task(")
    assert task.index("atomic_store(&s_ota_force, false);") < \
        task.index("atomic_store(&s_ota_running, false);")
    now = _block(OTA, "void ota_check_now(bool force)")
    assert now.index("atomic_store(&s_ota_force, force);") < now.index("spawn_check();")
