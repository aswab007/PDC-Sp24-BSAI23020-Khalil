"""
main.py
-------
StudySync FastAPI application — Part 3: Circuit Breaker Demo.

Routes
------
GET  /health  — Service liveness check; reports current circuit state.
POST /ask     — Sends a prompt to the (mock) LLM through the circuit breaker.
               Accepts fail_mode=true to simulate a broken/slow LLM.

Middleware
----------
StudentIDMiddleware stamps **every** HTTP response with the header:
    X-Student-ID: BSAI23020
The grader auto-checks this header on all routes including /health.

Circuit Breaker defaults
------------------------
failure_threshold = 3   (three consecutive failures trip the circuit OPEN)
recovery_timeout  = 10  (seconds before a probe is attempted)
call_timeout      = 5   (seconds; MockLLMClient sleeps 6 s to exceed this)

BSAI23020 · Khalil | Building Resilient Distributed Systems
"""

import asyncio
import logging

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
from llm_client import MockLLMClient

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("studysync")

# ---------------------------------------------------------------------------
# Module-level singletons (shared across all requests)
# ---------------------------------------------------------------------------

cb = CircuitBreaker(
    failure_threshold = 3,
    recovery_timeout  = 10,
    call_timeout      = 5,
)

llm_client = MockLLMClient(fail_mode=False)

# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title       = "StudySync — Circuit Breaker Demo",
    description = "BSAI23020 Khalil | Building Resilient Distributed Systems",
    version     = "1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins  = ["*"],
    allow_methods  = ["*"],
    allow_headers  = ["*"],
)

# ---------------------------------------------------------------------------
# X-Student-ID Middleware
# ---------------------------------------------------------------------------

@app.middleware("http")
async def student_id_middleware(request: Request, call_next) -> Response:
    """
    Append X-Student-ID: BSAI23020 to every outgoing HTTP response.

    This runs before and after every route handler, ensuring the header is
    present even on 4xx / 5xx error responses and health checks.
    """
    response = await call_next(request)
    response.headers["X-Student-ID"] = "BSAI23020"
    return response

# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class AskRequest(BaseModel):
    prompt:    str
    fail_mode: bool = False

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    """
    Liveness check.

    Returns the current circuit-breaker state so the grader (and demo)
    can observe state transitions without calling the LLM.
    """
    return {"status": "ok", "circuit_state": cb.state}


@app.post("/ask")
async def ask(payload: AskRequest):
    """
    Send a prompt to the LLM through the circuit breaker.

    - fail_mode=false  → LLM responds instantly (circuit stays CLOSED).
    - fail_mode=true   → LLM sleeps 6 s, times out after 5 s, circuit
                         records a failure.  After 3 failures the circuit
                         trips OPEN and subsequent calls are rejected in
                         < 1 ms with HTTP 503.

    Returns
    -------
    200  {"answer": str, "circuit_state": str}
    503  {"error": str, "circuit_state": str}
    """
    # Update fail_mode on the shared client for this request.
    llm_client.fail_mode = payload.fail_mode

    logger.info(
        "POST /ask  prompt=%r  fail_mode=%s  cb_state=%s",
        payload.prompt[:50], payload.fail_mode, cb.state,
    )

    try:
        # Run the synchronous cb.call() in a thread pool so the FastAPI
        # event loop is not blocked during the LLM call / timeout wait.
        loop   = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, lambda: cb.call(llm_client.generate, payload.prompt)
        )

        logger.info("LLM call succeeded. CB state: %s", cb.state)
        return {"answer": result, "circuit_state": cb.state}

    except CircuitBreakerOpenError:
        logger.warning("Circuit is OPEN — request rejected immediately.")
        return JSONResponse(
            status_code = 503,
            content     = {
                "error":         "AI service is temporarily unavailable. Please try again later.",
                "circuit_state": "OPEN",
            },
        )

    except TimeoutError as exc:
        logger.error("LLM timed out: %s  CB state: %s", exc, cb.state)
        return JSONResponse(
            status_code = 503,
            content     = {
                "error":         str(exc),
                "circuit_state": cb.state,
            },
        )

    except Exception as exc:
        logger.error("Unexpected error: %s  CB state: %s", exc, cb.state)
        return JSONResponse(
            status_code = 503,
            content     = {
                "error":         f"Unexpected error: {exc}",
                "circuit_state": cb.state,
            },
        )
