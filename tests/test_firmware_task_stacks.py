"""The control link's task has room for its deepest work, in internal RAM.

A TLS handshake runs on it, and so does every command; one of those writes flash, which shuts
PSRAM out while it does, so the stack may not live there.
"""
from __future__ import annotations

import re
from pathlib import Path

from firmware_source import voice_source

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


def test_a_failed_write_has_the_room_the_sockets_own_task_needed():
    """The client tears the socket down, and tells of the drop, on the task whose write failed."""
    src = voice_source()
    socket_task = int(re.search(r"\.task_stack = (\d+)", src).group(1))
    assert _define("VOICE_TX_STACK") >= socket_task
    assert '"voice_tx", VOICE_TX_STACK,' in src


def test_its_stack_is_internal_and_the_health_log_watches_it():
    src = (MAIN / "sandy_link.c").read_text(encoding="utf-8")
    assert 'xTaskCreate(link_task, "link", LINK_STACK,' in src
    assert '"link"' in (MAIN / "sandy_health.c").read_text(encoding="utf-8")
