"""
llm_client.py
-------------
Mock LLM client used to demonstrate and test the circuit breaker.

fail_mode=False → returns an instant AI response (healthy path).
fail_mode=True  → sleeps for 6 seconds then raises TimeoutError.
                  6 s > circuit breaker's default call_timeout of 5 s,
                  so the circuit breaker will always catch this as a timeout
                  failure before the function returns.

BSAI23020 · Khalil | Building Resilient Distributed Systems
"""

import time


class MockLLMClient:
    """
    Simulates an external LLM API with two operating modes:

    Healthy mode (fail_mode=False)
        Returns a canned response instantly, as a well-behaved LLM would.

    Broken mode  (fail_mode=True)
        Sleeps for 6 seconds to mimic a slow/hanging LLM endpoint, then
        raises TimeoutError.  The circuit breaker's 5-second call_timeout
        will interrupt this before the sleep completes, recording a failure
        and eventually tripping the circuit OPEN.
    """

    def __init__(self, fail_mode: bool = False):
        self.fail_mode = fail_mode

    def generate(self, prompt: str) -> str:
        """
        Generate a response for the given prompt.

        Parameters
        ----------
        prompt : str
            The user's input prompt.

        Returns
        -------
        str
            AI-generated response string.

        Raises
        ------
        TimeoutError
            When fail_mode is True — simulates an unresponsive LLM endpoint.
        """
        if self.fail_mode:
            time.sleep(6)   # 6 s > circuit breaker's 5 s call_timeout
            raise TimeoutError("LLM API timed out")
        return f"AI response to: {prompt}"
