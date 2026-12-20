"""The setup network comes up after 30 s with no network (firmware 0.13.21, 20 Dec 2026).

His words: «خليها ٣٠ ث» and «بس تضل تحاول طبعا مش تتوقف بس انو اقدر اعدل الوايفاي من ٣٠ ث».
At boot, when the router refuses the password and when a network that worked is gone, the
setup network is up after the same 30 s, and the station keeps trying the saved networks the
whole time it is up; the first one that answers takes the setup network down. A network that
works and reaches no server keeps its own longer wait. These checks read the sources.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"


def _src(name: str) -> str:
    return (MAIN / name).read_text(encoding="utf-8")


def _cfg() -> str:
    return (MAIN / "include" / "config.h").read_text(encoding="utf-8")


def _block(src: str, sig: str) -> str:
    start = src.index(sig)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise AssertionError(f"unbalanced braces after {sig}")


def test_no_network_raises_the_setup_network_after_30_seconds():
    m = re.search(r"#define PROVISION_WINDOW_MS\s+(\d+)", _cfg())
    assert m, "the window is gone"
    assert int(m.group(1)) == 30_000


def test_a_network_that_was_lost_waits_the_same_30_seconds():
    # One wait for every case without a network: no second, longer one for a lost network.
    assert "PROVISION_LOST_MS" not in _cfg()
    task = _block(_src("sandy_provision.c"), "static void provision_task(")
    assert "PROVISION_LOST_MS" not in task and "ever_up" not in task
    assert "PROVISION_WINDOW_MS" in task


def test_no_server_keeps_its_own_longer_wait():
    assert "#define PROVISION_NO_SERVER_MS (10 * 60 * 1000)" in _cfg()


def test_the_station_keeps_trying_while_the_setup_network_is_up():
    retry = _block(_src("sandy_wifi.c"), "static void _retry_task(")
    setup = retry[retry.index("provision_is_active()"):]
    setup = setup[:setup.index("#endif")]
    assert "esp_wifi_connect();" in setup and "nets_next();" in setup
    # The first answer takes the setup network down by itself.
    task = _block(_src("sandy_provision.c"), "static void provision_task(")
    up = task[task.index("wifi_sandy_is_connected()"):]
    assert "if (s_active && !s_for_server) stop_ap();" in up


def test_the_version_moved_on():
    from app.features.firmware_store import version_key
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', _cfg()).group(1)
    assert version_key(declared) >= version_key("0.13.21")
