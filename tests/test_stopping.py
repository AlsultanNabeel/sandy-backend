"""The worker's stop signal reaches every long-lived socket first (`utils/stopping.py`), then
does what it did: a deploy closes the robot's sockets itself instead of being cut off."""
from __future__ import annotations

import signal

import pytest

from app.utils import stopping


@pytest.fixture
def signals():
    kept = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGQUIT)}
    yield
    for s, h in kept.items():
        signal.signal(s, h)
    stopping.STOPPING.clear()


def test_a_stop_signal_sets_the_event_and_then_does_what_it_did(signals):
    did = []
    signal.signal(signal.SIGTERM, lambda *_: did.append(stopping.STOPPING.is_set()))
    stopping.watch_signals()
    assert not stopping.STOPPING.is_set()
    signal.raise_signal(signal.SIGTERM)
    assert did == [True], "the sockets were not told before the worker's own handler ran"


def test_the_radio_and_the_server_share_the_one_event():
    from app.api.voice_ws import radio_relay
    assert radio_relay.STOPPING is stopping.STOPPING
