"""Which versions of the app and the robot the server serves: the current of each and the one
before it. The one place for that rule (map §2.9b); everything that asks goes through here.

The app says its version as a whole number (`AppInfo.wire` in the app): the `X-Sandy-App`
header on every HTTP call and `app` in the voice socket's hello. The app from before this
said none, so a call without one is that app, `APP_SILENT`. The robot says its firmware
version in the control link's `info` and the manifest's `v`.

A version the server cannot read is served: refusing what it cannot read would lock out a
client over a typo, and the routes' own checks still hold. A newer one is served too.
The OTA manifest and image never ask: an old robot must always be able to fetch its update.
"""
from __future__ import annotations

from app.features.firmware_store import version_key

APP_CURRENT = 2            # `AppInfo.wire` in the app, its widget and its share extension
APP_PREVIOUS = 1
APP_SILENT = 1             # the app from before versions, which says none: 1 for good
ROBOT_CURRENT = "0.13.25"  # SANDY_FW_VERSION in firmware/brain-core/main/include/config.h
ROBOT_PREVIOUS = "0.13.24"

APP_HEADER = "X-Sandy-App"
APP_HELLO_FIELD = "app"


def app_version(said) -> int | None:
    """The app's version from what it said: none said is `APP_SILENT`, unreadable is None."""
    text = str(said if said is not None else "").strip()
    if not text:
        return APP_SILENT
    return int(text) if text.isdigit() else None


def app_supported(said) -> bool:
    version = app_version(said)
    return version is None or version >= APP_PREVIOUS


def robot_supported(said) -> bool:
    try:
        return version_key(said) >= version_key(ROBOT_PREVIOUS)
    except (TypeError, ValueError):
        return True
