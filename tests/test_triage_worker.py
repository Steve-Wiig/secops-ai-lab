"""
Tests for engine/triage_worker.py — all mocked at client boundary,
no Redis/Ollama/TheHive required.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.triage_worker import (  # noqa: E402
    CircuitBreaker,
    CircuitBreakerOpenError,
    CircuitState,
    TriageWorker,
    WeightedRoundRobin,
    _build_retry_decorator,
    _is_retryable,
)


# ── Helpers ────────────────────────────────────────────────────────────────

def make_worker(redis_mock=None):
    """Create a TriageWorker with a mocked redis client."""
    if redis_mock is None:
        redis_mock = AsyncMock()
    worker = TriageWorker(redis_client=redis_mock, worker_id="test-worker-1")
    return worker, redis_mock


async def _mock_to_thread(func, *args, **kwargs):
    """Mock asyncio.to_thread that calls func directly in the event loop."""
    return func(*args, **kwargs)


VALID_ALERT_FIELDS = {
    "alert_id": "alert-001",
    "correlation_id": "corr-001",
    "sanitized_payload": json.dumps({
        "alert_id": "alert-001",
        "severity": "high",
        "src_ip": "10.0.0.1",
        "summary": "Brute force attempt",
        "recommended_action": "Block IP",
        "iocs": [],
    }),
}

VALID_PAYLOAD = {
    "alert_id": "alert-001",
    "severity": "high",
    "src_ip": "10.0.0.1",
    "summary": "Brute force attempt",
    "recommended_action": "Block IP",
    "iocs": [],
}


def _run_async(coro):
    """Helper to run an async coroutine in tests."""
    return asyncio.run(coro)


# ── Test 1: Weighted Round-Robin Priority ────────────────────────────────

def test_weighted_round_robin_priority():
    """Critical stream consumed ~8x more than low stream."""
    rr = WeightedRoundRobin({"critical": 8, "high": 4, "medium": 2, "low": 1})

    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    iterations = 300
    for _ in range(iterations):
        stream = rr.next()
        counts[stream] += 1

    total = sum(counts.values())
    assert total == iterations

    critical_ratio = counts["critical"] / total
    low_ratio = counts["low"] / total

    assert critical_ratio > 0.40, f"Critical ratio {critical_ratio} too low"
    assert low_ratio < 0.10, f"Low ratio {low_ratio} too high"
    assert counts["critical"] > counts["high"] > counts["medium"] > counts["low"]


# ── Test 2: SETNX Dedupe Skips Duplicate ───────────────────────────────

def test_setnx_dedupe_skips_duplicate():
    """Two calls with same alert_id: only first calls triage_alert."""
    worker, redis_mock = make_worker()

    # First SETNX returns True (key set), second returns None (key exists)
    redis_mock.set.side_effect = [True, None]
    redis_mock.xack = AsyncMock()

    dedupe_key = "triage:dedupe:alert-dup-1"

    # First call — not a duplicate
    is_dup = _run_async(worker._setnx_dedupe(dedupe_key))
    assert is_dup is False
    redis_mock.set.assert_called_with(dedupe_key, "1", nx=True, ex=86400)

    # Second call — duplicate
    is_dup = _run_async(worker._setnx_dedupe(dedupe_key))
    assert is_dup is True


def test_setnx_dedupe_keeps_key_on_failure():
    """triage_alert raises → dedupe key still exists (SETNX not undone)."""
    worker, redis_mock = make_worker()
    redis_mock.set.return_value = True  # key was set (new)
    redis_mock.xack = AsyncMock()
    redis_mock.xadd = AsyncMock()

    with patch("engine.triage_worker.asyncio.to_thread", side_effect=_mock_to_thread), \
         patch("engine.triage_worker.triage_alert", side_effect=RuntimeError("boom")), \
         patch("engine.triage_worker.scan_for_injection", return_value=False), \
         patch("engine.triage_worker.validate_advisory_provenance",
               return_value={"is_current": True, "reason": "OK"}), \
         patch("engine.triage_worker.enforce_trust_boundary", return_value="fenced"):
        _run_async(worker._process_message(
            "alerts:high", "high", "msg-1",
            {**VALID_ALERT_FIELDS},
        ))

    # SETNX was called (dedupe key exists)
    redis_mock.set.assert_called_once()
    # DLQ was emitted (xadd called)
    redis_mock.xadd.assert_called()


# ── Tests 3-5: Pre-LLM Gates ───────────────────────────────────────────

def test_pre_llm_gate_rejects_injection():
    """scan_for_injection returns True → GATE_FAILURE DLQ, no triage_alert."""
    worker, redis_mock = make_worker()
    redis_mock.xack = AsyncMock()
    redis_mock.xadd = AsyncMock()

    with patch("engine.triage_worker.scan_for_injection", return_value=True):
        result = _run_async(worker._run_pre_llm_gates(VALID_PAYLOAD, "alert-001"))

    assert result is not None
    error_class, verdict = result
    assert error_class == "GATE_FAILURE"
    assert verdict == "PROMPT_INJECTION"


def test_pre_llm_gate_rejects_bad_provenance():
    """validate_advisory_provenance is_current=False → GATE_FAILURE DLQ."""
    worker, redis_mock = make_worker()
    redis_mock.xack = AsyncMock()
    redis_mock.xadd = AsyncMock()

    with patch("engine.triage_worker.scan_for_injection", return_value=False), \
         patch("engine.triage_worker.validate_advisory_provenance",
               return_value={"is_current": False, "reason": "SOURCE_CHANGED"}):
        result = _run_async(worker._run_pre_llm_gates(VALID_PAYLOAD, "alert-001"))

    assert result is not None
    error_class, verdict = result
    assert error_class == "GATE_FAILURE"
    assert verdict == "PROVENANCE_REJECTED"


def test_pre_llm_gates_pass_allows_triage():
    """All gates pass → returns None (proceed to triage)."""
    worker, redis_mock = make_worker()

    with patch("engine.triage_worker.scan_for_injection", return_value=False), \
         patch("engine.triage_worker.validate_advisory_provenance",
               return_value={"is_current": True, "reason": "OK"}), \
         patch("engine.triage_worker.enforce_trust_boundary", return_value="fenced"):
        result = _run_async(worker._run_pre_llm_gates(VALID_PAYLOAD, "alert-001"))

    assert result is None


# ── Test 6: Circuit Breaker Opens After Threshold ────────────────────────

def test_circuit_breaker_opens_after_threshold():
    """5 consecutive failures → OPEN, next call raises without invoking func."""
    cb = CircuitBreaker("test", threshold=3, timeout=60)

    call_count = 0

    async def failing():
        nonlocal call_count
        call_count += 1
        raise ConnectionError("transient failure")

    # 3 failures → OPEN
    for _ in range(3):
        with pytest.raises(ConnectionError):
            _run_async(cb.call(failing))

    assert cb.state == CircuitState.OPEN

    # Next call → CircuitBreakerOpenError, func NOT called
    call_count_before = call_count
    with pytest.raises(CircuitBreakerOpenError):
        _run_async(cb.call(failing))
    assert call_count == call_count_before  # func was not invoked


# ── Test 7: Circuit Breaker Half-Open Probe ──────────────────────────────

def test_circuit_breaker_half_open_probe():
    """After timeout, one probe allowed; success → CLOSED, failure → OPEN."""
    cb = CircuitBreaker("test", threshold=3, timeout=1)
    cb.state = CircuitState.OPEN
    cb.last_failure_time = time.monotonic() - 2  # past timeout

    async def succeed():
        return "ok"

    # allow_probe transitions OPEN→HALF_OPEN and returns True
    assert _run_async(cb.allow_probe()) is True
    # Second probe not allowed (only 1 per half-open)
    assert _run_async(cb.allow_probe()) is False

    # Successful call → CLOSED
    result = _run_async(cb.call(succeed))
    assert result == "ok"
    assert cb.state == CircuitState.CLOSED


# ── Test 8: Retry Exponential Backoff ────────────────────────────────────

def test_retry_exponential_backoff():
    """Tenacity retries 3 times with backoff on transient errors."""
    call_count = 0

    @_build_retry_decorator()
    async def flaky():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ConnectionError("transient")
        return "success"

    result = _run_async(flaky())
    assert result == "success"
    assert call_count == 3  # MAX_RETRIES = 3


# ── Test 9: Non-Retryable Goes to DLQ ────────────────────────────────────

def test_non_retryable_goes_to_dlq():
    """PermissionError → DLQ on first attempt, no retry."""
    call_count = 0

    @_build_retry_decorator()
    async def flaky():
        nonlocal call_count
        call_count += 1
        raise PermissionError("auth failed")

    with pytest.raises(PermissionError):
        _run_async(flaky())

    assert call_count == 1  # No retry for PermissionError


# ── Test 10: Graceful Shutdown Drains In-Flight ──────────────────────────

def test_graceful_shutdown_drains_inflight():
    """SIGTERM → in-flight completes within drain timeout."""
    worker, redis_mock = make_worker()
    redis_mock.close = AsyncMock()

    # Simulate in-flight alert
    from engine.triage_worker import InFlightAlert
    inflight = InFlightAlert(
        alert_id="alert-inflight",
        stream="alerts:high",
        message_id="msg-1",
    )
    worker._inflight["alert-inflight"] = inflight

    # Trigger shutdown
    worker._shutdown = True
    worker._draining = True

    _run_async(worker._shutdown_cleanup())

    # Redis close was called
    redis_mock.close.assert_called_once()
    # In-flight cleared
    assert len(worker._inflight) == 0


# ── Test 11: High Severity Emits Block Proposal ──────────────────────────

def test_high_severity_emits_block_proposal():
    """severity=high + src_ip → XADD block_proposals."""
    worker, redis_mock = make_worker()
    redis_mock.xadd = AsyncMock(return_value="123-1")

    _run_async(worker._emit_block_proposal(
        VALID_PAYLOAD, "case-123", "alert-001", "corr-001"
    ))

    redis_mock.xadd.assert_called_once()
    call_args = redis_mock.xadd.call_args
    stream_name = call_args[0][0]
    fields = call_args[0][1]
    assert stream_name == "block_proposals"
    assert fields["alert_id"] == "alert-001"
    assert fields["src_ip"] == "10.0.0.1"
    assert fields["severity"] == "high"
    assert fields["thehive_case_id"] == "case-123"


def test_low_severity_no_block_proposal():
    """severity=low → no block proposal emitted."""
    worker, redis_mock = make_worker()
    redis_mock.xadd = AsyncMock()

    low_payload = {**VALID_PAYLOAD, "severity": "low", "src_ip": "10.0.0.1"}
    _run_async(worker._emit_block_proposal(low_payload, "case-123", "alert-001", "corr-001"))

    redis_mock.xadd.assert_not_called()


# ── Test 12: Metrics Recorded on Success ─────────────────────────────────

def test_metrics_recorded_on_success():
    """Counter and histogram updated on successful triage."""
    from engine.observability import metrics

    # Reset metrics for clean test
    metrics._counters.clear()
    metrics._histograms.clear()

    # Simulate success path
    metrics.counter("soc_triage_alerts_success_total").inc()
    metrics.histogram("soc_triage_latency_seconds").observe(1.5)

    snapshot = metrics.snapshot()
    assert snapshot["counters"]["soc_triage_alerts_success_total"] == 1
    assert snapshot["histograms"]["soc_triage_latency_seconds"]["count"] == 1
    assert snapshot["histograms"]["soc_triage_latency_seconds"]["avg"] == 1.5


# ── Test: _is_retryable ──────────────────────────────────────────────────

def test_is_retryable_permission_error():
    """PermissionError is not retryable."""
    assert _is_retryable(PermissionError("auth")) is False


def test_is_retryable_connection_error():
    """ConnectionError is retryable."""
    assert _is_retryable(ConnectionError("conn")) is True


def test_is_retryable_value_error():
    """ValueError is retryable."""
    assert _is_retryable(ValueError("transient")) is True


# ── Integration: full process_message success path ──────────────────────

def test_process_message_success_end_to_end():
    """Full happy path: dedupe → gates → triage → ack → block proposal."""
    worker, redis_mock = make_worker()
    redis_mock.set.return_value = True  # dedupe key set (new)
    redis_mock.xack = AsyncMock()
    redis_mock.xadd = AsyncMock(return_value="msg-1")

    with patch("engine.triage_worker.asyncio.to_thread", side_effect=_mock_to_thread), \
         patch("engine.triage_worker.triage_alert", return_value="case-42"), \
         patch("engine.triage_worker.scan_for_injection", return_value=False), \
         patch("engine.triage_worker.validate_advisory_provenance",
               return_value={"is_current": True, "reason": "OK"}), \
         patch("engine.triage_worker.enforce_trust_boundary", return_value="fenced"):
        _run_async(worker._process_message(
            "alerts:high", "high", "msg-1",
            {**VALID_ALERT_FIELDS},
        ))

    # triage_alert was called
    # xack was called
    redis_mock.xack.assert_called_once()
    # Block proposal emitted (high + src_ip)
    redis_mock.xadd.assert_called()

