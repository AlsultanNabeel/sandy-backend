"""CircuitBreaker: CLOSED → OPEN after the failures, then one probe at a time once it may try."""
import threading

import pytest

from app.utils.circuit_breaker import CircuitBreaker, CircuitOpenError


def test_a_call_runs_inline_and_succeeds():
    cb = CircuitBreaker(name="t1", failure_threshold=2)
    assert cb.call(lambda x: x + 1, 41) == 42
    assert cb.state == "CLOSED"


def test_failures_open_it_and_then_it_fails_fast():
    cb = CircuitBreaker(name="t2", failure_threshold=1)

    def boom():
        raise ValueError("nope")

    with pytest.raises(ValueError):
        cb.call(boom)
    assert cb.state == "OPEN"
    with pytest.raises(CircuitOpenError):
        cb.call(lambda: pytest.fail("ran while open"))


def _opened(name):
    cb = CircuitBreaker(name=name, failure_threshold=1, recovery_timeout=0)
    with pytest.raises(ValueError):
        cb.call(lambda: (_ for _ in ()).throw(ValueError("down")))
    return cb


def test_half_open_lets_one_probe_through_at_a_time():
    """Every caller used to probe at once: a recovering provider got the whole backlog."""
    cb = _opened("t3")
    inside, release = threading.Event(), threading.Event()

    def probe():
        inside.set()
        release.wait(5)
        return "up"

    out = {}
    t = threading.Thread(target=lambda: out.setdefault("probe", cb.call(probe)))
    t.start()
    assert inside.wait(5) and cb.state == "HALF_OPEN"
    with pytest.raises(CircuitOpenError):
        cb.call(lambda: pytest.fail("a second probe ran"))
    release.set()
    t.join(5)
    assert out["probe"] == "up" and cb.state == "CLOSED"
    assert cb.call(lambda: "again") == "again"


def test_a_failed_probe_opens_it_again_and_the_next_may_probe_later():
    cb = _opened("t4")
    with pytest.raises(ValueError):
        cb.call(lambda: (_ for _ in ()).throw(ValueError("still down")))
    assert cb.state == "OPEN"
    assert cb.call(lambda: "up") == "up" and cb.state == "CLOSED"
