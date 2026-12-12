"""The echo cancelling's feed on the robot keeps up while she talks (12 Dec 2026: "echo
cancelling fell behind, a mic block dropped" 27 times in a 10 min talk, only while she talked,
with the mic DMA and the front end's own buffer fine). Core 1 is the audio's; a task free to
run on either core took it from the feed whenever core 0 was full. These checks read the
sources and the build config."""

from __future__ import annotations

import re
from pathlib import Path

FW = Path(__file__).resolve().parent.parent / "firmware" / "brain-core"


def _voice() -> str:
    return (FW / "main" / "sandy_voice.c").read_text(encoding="utf-8")


def _prio(task: str) -> int:
    m = re.search(rf'xTaskCreatePinnedToCore\(\w+, "{task}", \d+, NULL, (\d+), NULL, (\d)\)',
                  _voice())
    assert m, task
    return int(m.group(1))


def test_lwip_runs_on_core_0_not_free_to_take_core_1():
    defaults = (FW / "sdkconfig.defaults").read_text(encoding="utf-8")
    assert "CONFIG_LWIP_TCPIP_TASK_AFFINITY_CPU0=y" in defaults
    # sdkconfig.defaults does not override a key the generated sdkconfig already carries.
    generated = FW / "sdkconfig"
    if generated.exists():
        text = generated.read_text(encoding="utf-8")
        assert "CONFIG_LWIP_TCPIP_TASK_AFFINITY_NO_AFFINITY=y" not in text


def test_the_feed_is_over_every_task_free_to_take_core_1():
    feed = _prio("voice_feed")
    # Unpinned tasks: the session manager, the broker's status, the buzzer, the setup ones.
    for path in (FW / "main").glob("*.c"):
        for m in re.finditer(r'xTaskCreate(?:WithCaps)?\(\w+, "(\w+)", \w+, \w+, (\d+),',
                             path.read_text(encoding="utf-8")):
            assert int(m.group(2)) < feed, (path.name, m.group(1))
    assert feed > 5   # esp-mqtt's own task and the dev web server run at 5, on either core
    # Still under the amp, the mics and the front end's worker, which feed() itself waits on.
    assert feed < _prio("voice_mic") < _prio("voice_spk")
    assert "cfg->afe_perferred_priority = 7;" in _voice()
    assert feed < 7


def test_every_lost_mic_block_is_counted_in_the_diag_line():
    v = _voice()
    drop = v[v.index("The feeder fell half a second behind"):]
    assert "s_mic_drops++" in drop[:600]
    assert "mic_drop=%u" in v and "(unsigned)s_mic_drops" in v
