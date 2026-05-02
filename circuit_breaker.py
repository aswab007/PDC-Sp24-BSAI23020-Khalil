"""
circuit_breaker.py
------------------
Thread-safe Circuit Breaker implementation using threading.Lock.

States
------
CLOSED    — Normal operation. Failures are counted; threshold breach → OPEN.
OPEN      — Dependency is unhealthy. All calls are rejected immediately with
            CircuitBreakerOpenError without invoking the wrapped function.
            After recovery_timeout seconds the breaker moves to HALF_OPEN.
HALF_OPEN — Recovery probe state. One call is allowed through.
            Success → CLOSED (reset failure count).
            Failure → OPEN (reset recovery timer).

Timeout enforcement
-------------------
call() submits the target function to a single-worker ThreadPoolExecutor and
waits at most call_timeout seconds.  A concurrent.futures.TimeoutError is
caught and re-raised as a plain TimeoutError so callers (and tests) see a
consistent exception type regardless of how the call timed out.

BSAI23020 · Khalil | Building Resilient Distributed Systems
"""

import time
import threading
import concurrent.futures
from enum import Enum


class CircuitState(Enum):
    CLOSED    = "CLOSED"
    OPEN      = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreakerOpenError(Exception):
    """Raised when a call is rejected because the circuit is OPEN."""
    pass


class CircuitBreaker:
    """
    Thread-safe circuit breaker that wraps synchronous callables.

    Parameters
    ----------
    failure_threshold : int
        Number of consecutive failures before the circuit trips to OPEN.
    recovery_timeout  : float
        Seconds to remain OPEN before allowing a single probe (HALF_OPEN).
    call_timeout      : float
        Maximum seconds allowed for each wrapped call before it is treated
        as a failure.
    """

    def __init__(
        self,
        failure_threshold: int   = 3,
        recovery_timeout: float  = 10.0,
        call_timeout: float      = 5.0,
    ):
        self._failure_threshold  = failure_threshold
        self._recovery_timeout   = recovery_timeout
        self._call_timeout       = call_timeout

        self._state              = CircuitState.CLOSED
        self._failure_count      = 0
        self._opened_at: float   = 0.0

        self._lock               = threading.Lock()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    @property
    def state(self) -> str:
        """Return the current circuit state as a plain string."""
        return self._state.value

    def call(self, func, *args, **kwargs):
        """
        Execute func(*args, **kwargs) through the circuit breaker.

        Raises
        ------
        CircuitBreakerOpenError
            If the circuit is OPEN and the recovery timeout has not yet elapsed.
        TimeoutError
            If func does not return within call_timeout seconds.
        Exception
            Any exception raised by func (after recording the failure).
        """
        with self._lock:
            if self._state == CircuitState.OPEN:
                elapsed = time.monotonic() - self._opened_at
                if elapsed < self._recovery_timeout:
                    raise CircuitBreakerOpenError(
                        f"Circuit is OPEN. Retry in "
                        f"{self._recovery_timeout - elapsed:.1f}s."
                    )
                # Recovery window elapsed — allow one probe through.
                self._state = CircuitState.HALF_OPEN

        # Execute the call with a timeout (outside the lock to avoid deadlock).
        try:
            result = self._execute_with_timeout(func, *args, **kwargs)
        except TimeoutError:
            self._record_failure()
            raise
        except Exception:
            self._record_failure()
            raise

        self._record_success()
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _execute_with_timeout(self, func, *args, **kwargs):
        """Run func in a worker thread; raise TimeoutError if it stalls."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(func, *args, **kwargs)
            try:
                return future.result(timeout=self._call_timeout)
            except concurrent.futures.TimeoutError:
                raise TimeoutError(
                    f"Call to '{getattr(func, '__name__', func)}' "
                    f"exceeded {self._call_timeout}s timeout."
                )

    def _record_success(self):
        with self._lock:
            self._failure_count = 0
            self._state         = CircuitState.CLOSED

    def _record_failure(self):
        with self._lock:
            self._failure_count += 1
            if self._state == CircuitState.HALF_OPEN:
                # Probe failed — reopen and restart recovery timer.
                self._state     = CircuitState.OPEN
                self._opened_at = time.monotonic()
            elif (
                self._state == CircuitState.CLOSED
                and self._failure_count >= self._failure_threshold
            ):
                self._state     = CircuitState.OPEN
                self._opened_at = time.monotonic()
