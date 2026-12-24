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
    # What the debounces hand on, counted: the test ends once all 24 have run, so none of them
    # runs inside the next test, under its fakes, and holds its pool.
    left, settled, lock = [24], threading.Event(), threading.Lock()

    def one_done(*_a):
        with lock:
            left[0] -= 1
            if not left[0]:
                settled.set()
    monkeypatch.setattr(schedule_sync, "_send", one_done)
    monkeypatch.setattr(prompt_prewarm, "_warm", one_done)
    for n in range(12):
        with active_user_profile_context(_user(n)):
            schedule_sync.changed("reminder")
        prompt_prewarm.schedule(f"user{n}")
    # The job asked now runs before any of the debounced work is handed on: a pool asleep on the
    # debounces ran it only once a worker woke and finished one.
    ran, waiting_then = threading.Event(), []
    thread_pool.submit_background(lambda: (waiting_then.append(left[0]), ran.set()), _label="test")
    assert ran.wait(5)
    assert waiting_then == [24], "the pool was asleep on the debounces"
    assert settled.wait(30), "the debounced work never ran"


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
    asked = []

    def later(delay, fn, *a, **kw):
        asked.append(delay)
        thread_pool.submit_later(delay, fn, *a, **kw)
    monkeypatch.setattr(schedule_sync, "submit_later", later)
    began = time.monotonic()
    with active_user_profile_context(_user(1)):
        for _ in range(5):
            schedule_sync.changed("reminder")
    assert done.wait(5)
    assert time.monotonic() - began >= 0.3
    # Told once because asked for once: the other four changes found it waiting already.
    assert asked == [0.3] and told == [("tok-user1", {"sync": "schedules"})]
