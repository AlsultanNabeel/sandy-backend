"""Waiting for a burst of writes to settle never holds a worker of the shared background pool:
until 24 Dec 2026 the push to his phones and the call's prompt warm-up each slept two seconds on
one, so changes from ten accounts at once left no worker for anything else."""

import threading
import time

from app.api.voice_ws import tools as voice_tools
from app.features import push_tokens_store
from app.services import apns, schedule_sync
from app.utils import prompt_prewarm, thread_pool
from app.utils.user_profiles import active_user_profile_context


def _user(n):
    return {"chat_id": f"user{n}", "relation": "user", "permissions": "all"}


def test_debounced_work_leaves_the_pool_free(monkeypatch):
    monkeypatch.setattr(schedule_sync, "DEBOUNCE_S", 1.0)
    monkeypatch.setattr(prompt_prewarm, "_DELAY_S", 1.0)
    monkeypatch.setattr(schedule_sync, "_waiting", set())
    monkeypatch.setattr(prompt_prewarm, "_pending", set())
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [])
    monkeypatch.setattr(voice_tools, "tenant_uses_voice", lambda tenant: False)
    for n in range(12):
        with active_user_profile_context(_user(n)):
            schedule_sync.changed("reminder")
        prompt_prewarm.schedule(f"user{n}")
    ran = threading.Event()
    began = time.monotonic()
    thread_pool.submit_background(ran.set, _label="test")
    assert ran.wait(5)
    assert time.monotonic() - began < 0.5, "the pool was asleep on the debounces"


def test_a_burst_is_told_once_after_its_wait_and_as_its_own_user(monkeypatch):
    monkeypatch.setattr(schedule_sync, "DEBOUNCE_S", 0.3)
    monkeypatch.setattr(schedule_sync, "_waiting", set())
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    told, done = [], threading.Event()

    def tell(token, data):
        told.append((token, data))
        done.set()
        return True, "ok"
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [f"tok-{uid}"])
    monkeypatch.setattr(apns, "send_background", tell)
    began = time.monotonic()
    with active_user_profile_context(_user(1)):
        for _ in range(5):
            schedule_sync.changed("reminder")
    assert done.wait(5)
    assert time.monotonic() - began >= 0.3
    time.sleep(0.5)
    assert told == [("tok-user1", {"sync": "schedules"})]
