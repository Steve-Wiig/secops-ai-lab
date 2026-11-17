"""Tests verifying observability hook emission for record_* functions.

Covers:
- record_llm_call()        (latency, model, success/failure metrics)
- record_sandbox_spawn()   (spawn duration, success/failure counters)
- record_writeback()       (success vs failure counters per adapter)
- record_quota_consumption() (counter increments and histogram values)
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.observability import (  # noqa: E402
    METRIC_LLM_CALLS,
    METRIC_LLM_ERRORS,
    METRIC_LLM_LATENCY,
    METRIC_QUOTA_CONSUMPTION,
    METRIC_QUOTA_REMAINING,
    METRIC_SANDBOX_SPAWN,
    METRIC_SANDBOX_SPAWNS,
    METRIC_WRITEBACK_FAILURE,
    METRIC_WRITEBACK_SUCCESS,
    metrics,
    record_llm_call,
    record_quota_consumption,
    record_sandbox_spawn,
    record_writeback,
)


# ---------------------------------------------------------------------------
# Fixture: reset the global metrics registry between tests
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_metrics():
    """Clear all counters and histograms before each test."""
    metrics._counters.clear()
    metrics._histograms.clear()
    yield


# ---------------------------------------------------------------------------
# F1: record_llm_call()
# ---------------------------------------------------------------------------

class TestRecordLlmCall:
    """Verify record_llm_call emits correct metric values."""

    def test_records_latency_histogram(self):
        """Latency value is observed on the llm_call_latency_sec histogram."""
        record_llm_call("openrouter", "nvidia/nemotron:free", 1.234, True)
        snap = metrics.histogram(METRIC_LLM_LATENCY).snapshot()
        assert snap["count"] == 1
        assert snap["min"] == 1.234
        assert snap["max"] == 1.234
        assert snap["avg"] == 1.234

    def test_increments_llm_calls_counter(self):
        """Total LLM call counter increments by 1 per call."""
        record_llm_call("openrouter", "model-a", 0.5, True)
        record_llm_call("openrouter", "model-a", 0.5, True)
        assert metrics.counter(METRIC_LLM_CALLS).value() == 2

    def test_increments_error_counter_on_failure(self):
        """Error counter increments only when success=False."""
        record_llm_call("openrouter", "model-a", 0.5, True)
        record_llm_call("openrouter", "model-a", 0.5, False)
        assert metrics.counter(METRIC_LLM_ERRORS).value() == 1

    def test_no_error_counter_on_success(self):
        """Error counter stays at 0 when all calls succeed."""
        record_llm_call("openrouter", "model-a", 0.5, True)
        record_llm_call("gemini", "gemini-pro", 0.3, True)
        assert metrics.counter(METRIC_LLM_ERRORS).value() == 0

    def test_emits_correct_tags(self):
        """Log extra fields contain provider and model."""
        with patch("engine.observability.logger") as mock_logger:
            record_llm_call("openrouter", "nvidia/nemotron:free", 0.5, True)
            mock_logger.info.assert_called_once()
            _, kwargs = mock_logger.info.call_args
            extra = kwargs["extra"]
            assert extra["provider"] == "openrouter"
            assert extra["model"] == "nvidia/nemotron:free"
            assert extra["success"] is True


# ---------------------------------------------------------------------------
# F2: record_sandbox_spawn()
# ---------------------------------------------------------------------------

class TestRecordSandboxSpawn:
    """Verify record_sandbox_spawn captures duration and success/failure."""

    def test_records_spawn_duration_histogram(self):
        """Spawn latency is observed on sandbox_spawn_time_sec histogram."""
        record_sandbox_spawn(2.5, True)
        snap = metrics.histogram(METRIC_SANDBOX_SPAWN).snapshot()
        assert snap["count"] == 1
        assert snap["min"] == 2.5
        assert snap["max"] == 2.5

    def test_increments_spawns_counter(self):
        """Total sandbox spawns counter increments per call."""
        record_sandbox_spawn(1.0, True)
        record_sandbox_spawn(2.0, True)
        record_sandbox_spawn(3.0, False)
        assert metrics.counter(METRIC_SANDBOX_SPAWNS).value() == 3

    def test_increments_failure_counter_on_failure(self):
        """Sandbox spawn failure counter increments only on failure."""
        record_sandbox_spawn(1.0, True)
        record_sandbox_spawn(2.0, False)
        record_sandbox_spawn(3.0, False)
        assert metrics.counter("sandbox_spawn_failures_total").value() == 2

    def test_no_failure_counter_on_success(self):
        """Failure counter stays at 0 when all spawns succeed."""
        record_sandbox_spawn(1.0, True)
        record_sandbox_spawn(2.0, True)
        assert metrics.counter("sandbox_spawn_failures_total").value() == 0

    def test_emits_correct_log_fields(self):
        """Log extra fields contain metric, value, success."""
        with patch("engine.observability.logger") as mock_logger:
            record_sandbox_spawn(1.5, True)
            mock_logger.info.assert_called_once()
            _, kwargs = mock_logger.info.call_args
            extra = kwargs["extra"]
            assert extra["metric"] == METRIC_SANDBOX_SPAWN
            assert extra["value"] == 1.5
            assert extra["success"] is True


# ---------------------------------------------------------------------------
# F3: record_writeback()
# ---------------------------------------------------------------------------

class TestRecordWriteback:
    """Verify record_writeback distinguishes success vs failure per adapter."""

    def test_increments_success_counter(self):
        """Successful writeback increments writeback_success_total."""
        record_writeback("wazuh", True)
        record_writeback("thehive", True)
        assert metrics.counter(METRIC_WRITEBACK_SUCCESS).value() == 2
        assert metrics.counter(METRIC_WRITEBACK_FAILURE).value() == 0

    def test_increments_failure_counter(self):
        """Failed writeback increments writeback_failure_total."""
        record_writeback("wazuh", False)
        record_writeback("thehive", False)
        assert metrics.counter(METRIC_WRITEBACK_FAILURE).value() == 2
        assert metrics.counter(METRIC_WRITEBACK_SUCCESS).value() == 0

    def test_mixed_success_failure_per_adapter(self):
        """Both counters reflect per-call outcome regardless of adapter."""
        record_writeback("wazuh", True)
        record_writeback("wazuh", False)
        record_writeback("thehive", True)
        record_writeback("thehive", False)
        assert metrics.counter(METRIC_WRITEBACK_SUCCESS).value() == 2
        assert metrics.counter(METRIC_WRITEBACK_FAILURE).value() == 2

    def test_emits_adapter_and_success_in_log(self):
        """Log extra fields contain adapter and success flag."""
        with patch("engine.observability.logger") as mock_logger:
            record_writeback("wazuh", True)
            mock_logger.info.assert_called_once()
            _, kwargs = mock_logger.info.call_args
            extra = kwargs["extra"]
            assert extra["adapter"] == "wazuh"
            assert extra["success"] is True


# ---------------------------------------------------------------------------
# F4: record_quota_consumption()
# ---------------------------------------------------------------------------

class TestRecordQuotaConsumption:
    """Verify record_quota_consumption reflects counter and histogram values."""

    def test_increments_consumption_counter(self):
        """Quota consumption counter increments by token amount."""
        record_quota_consumption(100, "openrouter", 900)
        record_quota_consumption(200, "openrouter", 700)
        assert metrics.counter(METRIC_QUOTA_CONSUMPTION).value() == 300

    def test_records_remaining_histogram(self):
        """Remaining tokens observed on quota_remaining_tokens histogram."""
        record_quota_consumption(50, "openrouter", 950)
        record_quota_consumption(50, "openrouter", 900)
        snap = metrics.histogram(METRIC_QUOTA_REMAINING).snapshot()
        assert snap["count"] == 2
        assert snap["min"] == 900.0
        assert snap["max"] == 950.0
        assert snap["avg"] == 925.0

    def test_emits_correct_log_fields(self):
        """Log extra fields contain metric, value, provider, remaining."""
        with patch("engine.observability.logger") as mock_logger:
            record_quota_consumption(100, "openrouter", 900)
            mock_logger.info.assert_called_once()
            _, kwargs = mock_logger.info.call_args
            extra = kwargs["extra"]
            assert extra["metric"] == METRIC_QUOTA_CONSUMPTION
            assert extra["value"] == 100
            assert extra["provider"] == "openrouter"
            assert extra["remaining"] == 900

    def test_zero_tokens_noop_counter(self):
        """Zero-token consumption does not change counter (inc(0))."""
        record_quota_consumption(0, "openrouter", 1000)
        assert metrics.counter(METRIC_QUOTA_CONSUMPTION).value() == 0
