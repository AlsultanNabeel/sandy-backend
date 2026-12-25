"""Circuit breaker: CLOSED → OPEN (failing) → HALF_OPEN (one probe at a time) → CLOSED."""

import logging
import threading
import time
from typing import Any, Callable, Dict, Iterable, Iterator, Optional

logger = logging.getLogger(__name__)


# A probe still out after this long is lost (a stream nobody read): another may go.
PROBE_LOST_S = 60.0


class CircuitOpenError(Exception):
    pass


# Every breaker by its name, for the monitor's report (`states`).
_ALL: Dict[str, "CircuitBreaker"] = {}


def states() -> Dict[str, str]:
    """Each breaker's state by name: CLOSED, OPEN or HALF_OPEN."""
    return {name: cb.state for name, cb in sorted(_ALL.items())}


def answered(name: str) -> bool:
    """Whether the provider answered since this process started: a breaker nobody used is CLOSED
    too, and that says nothing about it."""
    cb = _ALL.get(name)
    return cb is not None and cb.answered


def status_of(exc: BaseException) -> Optional[int]:
    """The HTTP status a provider answered with, when the error carries one (the OpenAI SDK
    on the error, requests on its response, google-genai as `code`)."""
    for value in (getattr(exc, "status_code", None),
                  getattr(getattr(exc, "response", None), "status_code", None),
                  getattr(exc, "code", None)):
        if isinstance(value, int) and 100 <= value <= 599:
            return value
    return None


def counts_as_outage(exc: BaseException) -> bool:
    """A failure that says the provider is down: no connection, a timeout, a 5xx or a 429.
    A 4xx is the provider answering that this one request was wrong (a content filter, a
    prompt too long): it says nothing about the next customer's call."""
    status = status_of(exc)
    return status is None or status >= 500 or status == 429


class CircuitBreaker:

    _CLOSED = "CLOSED"
    _OPEN = "OPEN"
    _HALF_OPEN = "HALF_OPEN"

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout

        self._state = self._CLOSED
        # HALF_OPEN lets one call through to probe; the rest fail fast until it is answered.
        self._probing = False
        self._probe_at = 0.0
        self._failure_count = 0
        self._last_failure_time: Optional[float] = None
        self.answered = False
        self._lock = threading.Lock()
        _ALL[name] = self

    @property
    def state(self) -> str:
        return self._state

    def _should_attempt(self) -> bool:
        with self._lock:
            if self._state == self._CLOSED:
                return True
            if self._state == self._OPEN:
                elapsed = time.monotonic() - (self._last_failure_time or 0)
                if elapsed >= self.recovery_timeout:
                    self._state = self._HALF_OPEN
                    self._probing = True
                    self._probe_at = time.monotonic()
                    logger.info(
                        f"[CB:{self.name}] → HALF_OPEN (probing after {elapsed:.0f}s)"
                    )
                    return True
                return False
            if self._probing and time.monotonic() - self._probe_at < PROBE_LOST_S:
                return False  # HALF_OPEN: a probe is already out
            # None out, or one that never came back (a stream nobody read): this one probes.
            self._probing = True
            self._probe_at = time.monotonic()
            return True

    def _on_success(self) -> None:
        with self._lock:
            if self._state != self._CLOSED:
                logger.info(f"[CB:{self.name}] → CLOSED (recovered)")
            self._state = self._CLOSED
            self.answered = True
            self._probing = False
            self._failure_count = 0
            self._last_failure_time = None

    def _on_failure(self, exc: Exception) -> None:
        with self._lock:
            self._probing = False
            self._failure_count += 1
            self._last_failure_time = time.monotonic()
            if (
                self._state == self._HALF_OPEN
                or self._failure_count >= self.failure_threshold
            ):
                self._state = self._OPEN
                # The error's kind only: a provider's text may quote what it was sent.
                logger.warning("[CB:%s] → OPEN after %d failures: %s",
                               self.name, self._failure_count, type(exc).__name__)

    def _drop_probe(self) -> None:
        with self._lock:
            self._probing = False

    def call(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        result = self.open(fn, *args, **kwargs)
        self._on_success()
        return result

    def _failed(self, exc: Exception) -> None:
        if counts_as_outage(exc):
            self._on_failure(exc)
        else:
            self._on_success()  # it answered: the service is up

    def open(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """`call` for a stream: opening it is no success yet (a provider that says 200 and then
        nothing never opened the circuit). What reads it is `watched`, which settles it."""
        if not self._should_attempt():
            raise CircuitOpenError(
                f"Circuit '{self.name}' is OPEN — service unavailable"
            )
        try:
            return fn(*args, **kwargs)
        except CircuitOpenError:
            self._drop_probe()  # another breaker inside said no: nothing was learned of this one
            raise
        except Exception as exc:
            self._failed(exc)
            raise
        except BaseException:
            self._drop_probe()  # not an answer either way: the next caller may probe
            raise

    def watched(self, stream: Iterable[Any]) -> Iterator[Any]:
        """The items of a stream `open` gave: read to its end it was a success, a failure on the
        way counts as a call's does, and a reader that stopped early (his «stop») is none."""
        answered = False
        try:
            for item in stream:
                answered = True
                yield item
        except GeneratorExit:
            self._on_success() if answered else self._drop_probe()
            raise
        except Exception as exc:
            self._failed(exc)
            raise
        self._on_success()
