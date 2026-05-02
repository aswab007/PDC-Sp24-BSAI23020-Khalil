"""
test_circuit_breaker.py
-----------------------
Pytest suite for the StudySync circuit breaker implementation.

Test inventory
--------------
1. test_healthy_call
       POST /ask with fail_mode=False.
       Asserts HTTP 200, an answer in the body, CB stays CLOSED,
       and X-Student-ID header == "BSAI23020".

2. test_circuit_opens_after_failures
       POST /ask with fail_mode=True three times (each times out after 5 s).
       Asserts the circuit transitions to OPEN after the third failure.

3. test_fallback_when_open
       After the circuit is OPEN, POST /ask.
       Asserts HTTP 503 is returned immediately (no 5-second wait),
       the error message is present, and circuit_state == "OPEN".

4. test_header_always_present
       GET /health.
       Asserts X-Student-ID: BSAI23020 header is present even on the
       health-check route (i.e. the middleware runs on every response).

Run with:  pytest test_circuit_breaker.py -v

BSAI23020 · Khalil | Building Resilient Distributed Systems
"""

import time
import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Import the app and its singletons so we can manipulate CB state in tests.
# ---------------------------------------------------------------------------
from main import app, cb, llm_client
from circuit_breaker import CircuitState

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_circuit_breaker():
    """
    Reset the shared CircuitBreaker and MockLLMClient to a pristine state
    before every test so tests are fully independent.
    """
    cb._state         = CircuitState.CLOSED
    cb._failure_count = 0
    cb._opened_at     = 0.0
    llm_client.fail_mode = False
    yield
    # Teardown — reset again after each test for safety.
    cb._state         = CircuitState.CLOSED
    cb._failure_count = 0
    cb._opened_at     = 0.0
    llm_client.fail_mode = False


@pytest.fixture
def client():
    """Return a synchronous HTTPX TestClient wrapping the FastAPI app."""
    with TestClient(app) as c:
        yield c

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestHealthyCall:
    def test_healthy_call(self, client):
        """
        A successful LLM call must return HTTP 200 with an 'answer' field,
        leave the circuit CLOSED, and stamp the X-Student-ID header.
        """
        response = client.post("/ask", json={"prompt": "Explain distributed systems.", "fail_mode": False})

        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"

        body = response.json()
        assert "answer" in body, "Response body missing 'answer' key."
        assert "Explain distributed systems." in body["answer"], (
            f"Answer does not contain the original prompt: {body['answer']}"
        )
        assert body["circuit_state"] == "CLOSED", (
            f"Circuit should be CLOSED after a successful call, got: {body['circuit_state']}"
        )

        # Critical: grader auto-checks this header.
        assert response.headers.get("x-student-id") == "BSAI23020", (
            "X-Student-ID header missing or incorrect on successful response."
        )


class TestCircuitOpening:
    def test_circuit_opens_after_failures(self, client):
        """
        Three consecutive timeout failures must trip the circuit to OPEN.
        Each call is made with fail_mode=True; the MockLLMClient sleeps 6 s
        and the circuit breaker cuts it off after 5 s.
        After the third failure the /health endpoint must report OPEN.
        """
        for attempt in range(1, 4):
            resp = client.post(
                "/ask",
                json    = {"prompt": "Will this time out?", "fail_mode": True},
                timeout = 10,   # give the test client enough headroom
            )
            # Each timed-out call should return 503 (timeout or open error).
            assert resp.status_code == 503, (
                f"Attempt {attempt}: expected 503, got {resp.status_code}"
            )

        # After 3 failures the circuit must be OPEN.
        health = client.get("/health")
        assert health.json()["circuit_state"] == "OPEN", (
            f"Circuit should be OPEN after 3 failures, got: {health.json()}"
        )


class TestFallbackBehaviour:
    def test_fallback_when_open(self, client):
        """
        When the circuit is OPEN, POST /ask must:
        1. Return HTTP 503 immediately (not wait 5 s for a timeout).
        2. Include a user-friendly error message.
        3. Report circuit_state == "OPEN".
        """
        # Force the circuit OPEN without waiting for 3 real timeouts.
        cb._state     = CircuitState.OPEN
        cb._opened_at = time.monotonic()    # start the recovery timer NOW

        start    = time.monotonic()
        response = client.post("/ask", json={"prompt": "Are you there?", "fail_mode": False})
        elapsed  = time.monotonic() - start

        # Should return well within 1 second (no LLM call was made).
        assert elapsed < 2.0, (
            f"Response took {elapsed:.2f}s — circuit breaker did not short-circuit."
        )
        assert response.status_code == 503

        body = response.json()
        assert "error" in body
        assert "unavailable" in body["error"].lower(), (
            f"Error message does not mention unavailability: {body['error']}"
        )
        assert body["circuit_state"] == "OPEN"


class TestMiddlewareHeader:
    def test_header_always_present(self, client):
        """
        The X-Student-ID: BSAI23020 header must appear on every response,
        including the /health route that does not touch the LLM at all.
        This verifies that the middleware runs unconditionally.
        """
        response = client.get("/health")

        assert response.status_code == 200
        assert response.headers.get("x-student-id") == "BSAI23020", (
            "X-Student-ID header missing on /health — middleware may not be applied."
        )

    def test_header_present_on_503(self, client):
        """
        The X-Student-ID header must also appear on error responses (HTTP 503).
        Middleware must run even when the route returns a JSONResponse with
        a non-2xx status code.
        """
        cb._state     = CircuitState.OPEN
        cb._opened_at = time.monotonic()

        response = client.post("/ask", json={"prompt": "ping", "fail_mode": False})

        assert response.status_code == 503
        assert response.headers.get("x-student-id") == "BSAI23020", (
            "X-Student-ID header missing on 503 error response."
        )
