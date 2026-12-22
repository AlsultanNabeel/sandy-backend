"""The control link's task has room for its deepest work, in internal RAM.

A TLS handshake runs on it, and so does every command; one of those writes flash, which shuts
PSRAM out while it does, so the stack may not live there.
"""
from __future__ import annotations

import re
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"
# What a TLS handshake with the certificate bundle needs (ESP-IDF's own HTTPS task).
TLS_STACK = 6 * 1024


def _define(name: str) -> int:
    src = (MAIN / "include/config.h").read_text(encoding="utf-8")
    m = re.search(rf"^#define\s+{name}\s+(\d+)", src, re.M)
    assert m, f"{name} is not defined in config.h"
    return int(m.group(1))


def test_the_link_task_keeps_room_above_a_handshake():
    assert _define("LINK_STACK") >= TLS_STACK + _define("HEALTH_STACK_EDGE")


def test_its_stack_is_internal_and_the_health_log_watches_it():
    src = (MAIN / "sandy_link.c").read_text(encoding="utf-8")
    assert 'xTaskCreate(link_task, "link", LINK_STACK,' in src
    assert '"link"' in (MAIN / "sandy_health.c").read_text(encoding="utf-8")
