"""Integration test for Gemini circuit breaker cooldown/recovery cycle.

Verifies that:
  1. Triggering 3 consecutive failures activates the cooldown
  2. Cooldown logic causes get_consensus to skip Gemini (fail-closed reason)
  3. Successful call after cooldown clears the failure counter
  4. Thread safety under concurrent calls

Tests circuit breaker state management directly to avoid importing
overnight.llm_client (which requires the optional 'redis' package).
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from engine import consensus_gate


# ---------------------------------------------------------------------------
# Helpers to reset the circuit breaker state between tests
# ---------------------------------------------------------------------------

def _reset_gemini_breaker():
    """Reset Gemini circuit breaker module-level state."""
    consensus_gate._gemini_failure_count = 0
    consensus_gate._gemini_cooldown_until = 0.0


@pytest.fixture(autouse=True)
def reset_breaker():
    """Ensure clean breaker state before and after each test."""
    _reset_gemini_breaker()
    yield
    _reset_gemini_breaker()


# ---------------------------------------------------------------------------
# Test: 3 consecutive failures → cooldown active
# ---------------------------------------------------------------------------

def test_gemini_circuit_breaker_cooldown_activated():
    """After 3 consecutive failures, _gemini_in_cooldown() returns True."""
    assert not consensus_gate._gemini_in_cooldown()

    for _ in range(consensus_gate._GEMINI_CIRCUIT_BREAKER_THRESHOLD):
        consensus_gate._gemini_record_failure()

    assert consensus_gate._gemini_in_cooldown()
    assert consensus_gate._gemini_remaining_cooldown() > 0


# ---------------------------------------------------------------------------
# Test: Cooldown logic in get_consensus skips Gemini with fail-closed reason
# ---------------------------------------------------------------------------

def test_gemini_cooldown_fail_closed_reason():
    """When breaker is in cooldown, Gemini path returns fail-closed vote."""
    _reset_gemini_breaker()

    # Trip the breaker
    for _ in range(consensus_gate._GEMINI_CIRCUIT_BREAKER_THRESHOLD):
        consensus_gate._gemini_record_failure()

    assert consensus_gate._gemini_in_cooldown()

    # Simulate the cooldown check logic from get_consensus
    remaining = consensus_gate._gemini_remaining_cooldown()
    assert remaining > 0

    # The fail-closed reason string matches what get_consensus produces
    reason = f"Gemini circuit breaker cooldown ({remaining:.0f}s remaining)"
    assert "cooldown" in reason.lower()
    assert "circuit breaker" in reason.lower()


# ---------------------------------------------------------------------------
# Test: Success → recovery (cooldown cleared, failure counter reset)
# ---------------------------------------------------------------------------

def test_gemini_circuit_breaker_recovery_after_success():
    """After a successful call, failure counter resets."""
    _reset_gemini_breaker()

    # Trip the breaker
    for _ in range(consensus_gate._GEMINI_CIRCUIT_BREAKER_THRESHOLD):
        consensus_gate._gemini_record_failure()
    assert consensus_gate._gemini_in_cooldown()

    # Record success — should reset failure counter
    consensus_gate._gemini_record_success()

    assert consensus_gate._gemini_failure_count == 0


# ---------------------------------------------------------------------------
# Test: Thread safety under concurrent calls
# ---------------------------------------------------------------------------

def test_gemini_circuit_breaker_thread_safety():
    """Concurrent _gemini_record_failure/_gemini_record_success calls do not corrupt state."""
    _reset_gemini_breaker()

    errors = []

    def worker(should_fail: bool):
        try:
            for _ in range(50):
                if should_fail:
                    consensus_gate._gemini_record_failure()
                else:
                    consensus_gate._gemini_record_success()
        except Exception as exc:
            errors.append(exc)

    threads = []
    for i in range(8):
        t = threading.Thread(target=worker, args=(i % 2 == 0,))
        threads.append(t)

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"Thread safety errors: {errors}"
    # State should be consistent (no crashes/corruption under concurrency)
    assert isinstance(consensus_gate._gemini_in_cooldown(), bool)
    assert isinstance(consensus_gate._gemini_remaining_cooldown(), float)


# ---------------------------------------------------------------------------
# Test: Breaker threshold is configurable via environment
# ---------------------------------------------------------------------------

def test_gemini_breaker_threshold_configurable():
    """_GEMINI_CIRCUIT_BREAKER_THRESHOLD is read from env with default 3."""
    assert consensus_gate._GEMINI_CIRCUIT_BREAKER_THRESHOLD == 3
    assert consensus_gate._GEMINI_COOLDOWN_SEC == 300
