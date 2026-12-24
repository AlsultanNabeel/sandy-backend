"""The one rule of which app and robot versions the server serves (`app/api/compat.py`):
the current of each and the one before; the numbers agree with what the app and the
robot really say."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.api import compat
from app.features.firmware_store import version_key

ROOT = Path(__file__).resolve().parents[2]
CONFIG_H = ROOT / "firmware" / "brain-core" / "main" / "include" / "config.h"


@pytest.mark.parametrize("said,ok", [
    (None, True), ("", True),                          # the app before versions: the previous one
    (str(compat.APP_CURRENT), True), (str(compat.APP_PREVIOUS), True),
    (str(compat.APP_CURRENT + 5), True),               # newer than the server knows
    (str(compat.APP_PREVIOUS - 1), False),             # older than the one before
    ("abc", True),                                     # unreadable is served, never locked out
])
def test_the_app_is_served_from_the_one_before_the_current(said, ok):
    assert compat.app_supported(said) is ok


def test_an_app_that_said_nothing_is_version_one_for_good():
    """The app from before versions is 1 whatever comes after: once `APP_PREVIOUS` passes it,
    it is told to update."""
    assert compat.app_version(None) == compat.app_version("") == compat.APP_SILENT == 1


@pytest.mark.parametrize("said,ok", [
    (compat.ROBOT_CURRENT, True), (compat.ROBOT_PREVIOUS, True), ("0.14.0", True),
    ("0.13.23", False), ("0.9.99", False),
    ("", True), (None, True), ("dev", True),
])
def test_the_robot_is_served_from_the_one_before_the_current(said, ok):
    assert compat.robot_supported(said) is ok


def test_the_robots_current_version_is_what_its_firmware_says():
    said = re.search(r'#define\s+SANDY_FW_VERSION\s+"([^"]+)"', CONFIG_H.read_text()).group(1)
    assert compat.ROBOT_CURRENT == said, (
        f"the firmware says {said}: set compat.ROBOT_CURRENT to it and ROBOT_PREVIOUS to "
        f"{compat.ROBOT_CURRENT}")
    assert version_key(compat.ROBOT_PREVIOUS) < version_key(compat.ROBOT_CURRENT)
