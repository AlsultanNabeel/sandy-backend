"""The broker's status task keeps a full margin of stack.

The health log of 14 Dec 2026 showed `mqtt_status` with 452 bytes left of 3072: one deeper
call (a longer heartbeat, a reconnect's log line) from overflowing. Its stack is a named
setting now, and it keeps at least four times the health log's warning edge above the
deepest use seen.
"""
from __future__ import annotations

import re
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"
# Bytes `mqtt_status` used at its deepest in the health log (3072 - 452).
MQTT_STATUS_PEAK = 3072 - 452


def _define(name: str) -> int:
    src = (MAIN / "include/config.h").read_text(encoding="utf-8")
    m = re.search(rf"^#define\s+{name}\s+\(?([0-9 *]+)\)?", src, re.M)
    assert m, f"{name} is not defined in config.h"
    return eval(m.group(1))  # noqa: S307 — a number or a product of numbers from our own header


def test_the_status_task_keeps_four_warning_edges_above_its_deepest_use():
    stack = _define("MQTT_STATUS_STACK")
    edge = _define("HEALTH_STACK_EDGE")
    assert stack - MQTT_STATUS_PEAK >= 4 * edge


def test_both_ways_of_starting_the_status_task_use_the_setting():
    src = (MAIN / "sandy_mqtt.c").read_text(encoding="utf-8")
    starts = re.findall(r'xTaskCreate\w*\(_status_task,\s*"mqtt_status",\s*(\w+)', src)
    assert starts and set(starts) == {"MQTT_STATUS_STACK"}, starts
