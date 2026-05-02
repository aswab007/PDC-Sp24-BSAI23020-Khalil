Khalil — BSAI23020

# StudySync — Circuit Breaker Demo

## What This Demonstrates

The **Circuit Breaker** is a fault-tolerance design pattern that prevents a slow or failing external dependency from cascading into a full service outage. In StudySync, the external LLM API occasionally takes up to 60 seconds to time out. Without protection, this stalls every FastAPI worker thread and makes the entire application unavailable — a textbook cascading failure caused by thread starvation. This codebase wraps every LLM call in a `CircuitBreaker` that enforces a strict 5-second timeout and counts consecutive failures. After three failures the circuit trips **OPEN**: all subsequent calls are rejected in under a millisecond with a graceful fallback message, keeping the rest of the application fully responsive. After a 10-second recovery window the circuit allows a single probe through (**HALF_OPEN**); if the probe succeeds the circuit resets to **CLOSED** and normal operation resumes.

---

## Project Structure

```
backend/
├── circuit_breaker.py      # CircuitBreaker class (CLOSED / OPEN / HALF_OPEN)
├── llm_client.py           # MockLLMClient (healthy + broken modes)
├── main.py                 # FastAPI app — middleware, /health, /ask
├── test_circuit_breaker.py # pytest test suite
└── README.md               # This file
```

---

## Setup

```bash
# 1. Create and activate a virtual environment
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install fastapi uvicorn pytest httpx pytest-asyncio
```

---

## Run the Server

```bash
uvicorn main:app --reload
```

The API will be available at `http://127.0.0.1:8000`.  
Interactive docs: `http://127.0.0.1:8000/docs`

---

## Run Tests

```bash
pytest test_circuit_breaker.py -v
```

Expected output (all 5 tests pass):
```
PASSED test_circuit_breaker.py::TestHealthyCall::test_healthy_call
PASSED test_circuit_breaker.py::TestCircuitOpening::test_circuit_opens_after_failures
PASSED test_circuit_breaker.py::TestFallbackBehaviour::test_fallback_when_open
PASSED test_circuit_breaker.py::TestMiddlewareHeader::test_header_always_present
PASSED test_circuit_breaker.py::TestMiddlewareHeader::test_header_present_on_503
```

> **Note:** `test_circuit_opens_after_failures` triggers three real 5-second timeouts, so it takes ~15 seconds to complete. All other tests finish in under 1 second.

---

## Demo: Observe the Circuit Breaker in Action

Start the server (`uvicorn main:app --reload`), then run the following curl commands in order.

### Step 1 — Healthy call (circuit CLOSED)

```bash
curl -s -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"prompt": "What is a race condition?", "fail_mode": false}' | python3 -m json.tool
```

Expected response:
```json
{
    "answer": "AI response to: What is a race condition?",
    "circuit_state": "CLOSED"
}
```

Check the `X-Student-ID` header:
```bash
curl -si -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Hello", "fail_mode": false}' | grep -i x-student-id
```
Expected: `x-student-id: BSAI23020`

---

### Step 2 — Simulate LLM failures (circuit OPEN after 3)

Run this three times — each call will hang for 5 seconds (circuit breaker timeout) then return a 503:

```bash
for i in 1 2 3; do
  echo "--- Attempt $i ---"
  curl -s -X POST http://127.0.0.1:8000/ask \
    -H "Content-Type: application/json" \
    -d '{"prompt": "Summarise this.", "fail_mode": true}' | python3 -m json.tool
done
```

After the third failure you'll see:
```json
{
    "error": "Call to 'generate' exceeded 5.0s timeout.",
    "circuit_state": "OPEN"
}
```

---

### Step 3 — Circuit is OPEN: instant fallback (no waiting)

```bash
curl -s -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Are you there?", "fail_mode": false}' | python3 -m json.tool
```

Expected — returns in **< 10 ms**, no LLM call made:
```json
{
    "error": "AI service is temporarily unavailable. Please try again later.",
    "circuit_state": "OPEN"
}
```

---

### Step 4 — Check health endpoint

```bash
curl -s http://127.0.0.1:8000/health | python3 -m json.tool
```

```json
{
    "status": "ok",
    "circuit_state": "OPEN"
}
```

Wait 10 seconds (recovery timeout), then retry Step 1. The circuit will probe (**HALF_OPEN**), succeed, and reset to **CLOSED**.

---

## Circuit Breaker State Machine

```
          ┌──────────────────────────────────┐
          │                                  │
    failures >= threshold            recovery_timeout elapsed
          │                                  │
   ┌──────▼──────┐   probe fails    ┌────────▼────────┐
   │    OPEN     │◄─────────────────│   HALF_OPEN     │
   └─────────────┘                  └────────┬────────┘
                                             │ probe succeeds
                                    ┌────────▼────────┐
                                    │    CLOSED        │◄── (initial state)
                                    └─────────────────┘
```

---

*BSAI23020 · Khalil | Building Resilient Distributed Systems*
