"""Tests for engine/block_worker.py — all mocked at client boundary,
no Redis required. Runs on Windows and Linux.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.block_worker import (  # noqa: E402
    BlockWorker,
    REQUIRED_FIELDS,
)
from contracts.promotion_state import PromotionState  # noqa: E402
from engine.development_orchestrator import OrchestrationResult  # noqa: E402


# ── Helpers ────────────────────────────────────────────────────────────────

def make_worker(redis_mock=None):
    """Create a BlockWorker with a mocked redis client."""
    if redis_mock is None:
        redis_mock = MagicMock()
    worker = BlockWorker(redis_client=redis_mock, worker_id="test-worker-1")
    return worker, redis_mock


VALID_STREAM_FIELDS = {
    "alert_id": "alert-001",
    "correlation_id": "corr-001",
    "src_ip": "10.0.0.1",
    "severity": "high",
    "llm_summary": "Brute force attempt",
    "llm_model": "test-model",
}


def make_pending_result():
    return OrchestrationResult(
        success=True,
        candidate=None,
        state=PromotionState.PENDING_HUMAN_MERGE,
        reason="proposal submitted",
    )


def make_rejected_result():
    return OrchestrationResult(
        success=False,
        candidate=None,
        state=PromotionState.REJECTED,
        reason="severity too low",
    )


# ── Test 1: test_processes_block_proposal_success ────────────────────────


def test_processes_block_proposal_success():
    """PENDING_HUMAN_MERGE → XACK + metric recorded."""
    redis_mock = MagicMock()
    redis_mock.set.return_value = True  # SETNX: key is new (not duplicate)
    worker, _ = make_worker(redis_mock)

    with patch(
        "engine.block_worker.propose_pfsense_block"
    ) as mock_propose, patch("engine.block_worker.metrics") as mock_metrics:
        mock_propose.return_value = make_pending_result()

        worker._process_message(
            "block_proposals", "msg-001", dict(VALID_STREAM_FIELDS)
        )

    # propose_pfsense_block called once
    mock_propose.assert_called_once()

    # XACK called
    redis_mock.xack.assert_called_once_with(
        "block_proposals", "block-workers", "msg-001"
    )

    # Counter and histogram recorded
    mock_metrics.counter.assert_called_with("soc_block_proposals_total")
    mock_metrics.counter.return_value.inc.assert_called()
    mock_metrics.histogram.assert_called_with(
        "soc_block_proposal_latency_seconds"
    )
    mock_metrics.histogram.return_value.observe.assert_called()


# ── Test 2: test_processes_block_proposal_rejected ───────────────────────


def test_processes_block_proposal_rejected():
    """REJECTED → XACK + metric, no retry, no DLQ."""
    redis_mock = MagicMock()
    redis_mock.set.return_value = True
    worker, _ = make_worker(redis_mock)

    with patch(
        "engine.block_worker.propose_pfsense_block"
    ) as mock_propose, patch("engine.block_worker.metrics") as mock_metrics:
        mock_propose.return_value = make_rejected_result()

        worker._process_message(
            "block_proposals", "msg-001", dict(VALID_STREAM_FIELDS)
        )

    # XACK called (no retry)
    redis_mock.xack.assert_called_once_with(
        "block_proposals", "block-workers", "msg-001"
    )

    # No DLQ emission for rejected (it's a valid terminal state)
    redis_mock.xadd.assert_not_called()

    # Metric recorded
    mock_metrics.counter.assert_called_with("soc_block_proposals_total")
    mock_metrics.counter.return_value.inc.assert_called()


# ── Test 3: test_setnx_dedupe_skips_duplicate ────────────────────────────


def test_setnx_dedupe_skips_duplicate():
    """Same proposal_id twice → propose_pfsense_block called only once."""
    redis_mock = MagicMock()
    # First SETNX: True (key set, not duplicate); second SETNX: None (duplicate)
    redis_mock.set.side_effect = [True, None]
    worker, _ = make_worker(redis_mock)

    fields = dict(VALID_STREAM_FIELDS)

    with patch(
        "engine.block_worker.propose_pfsense_block"
    ) as mock_propose:
        mock_propose.return_value = make_pending_result()

        # First call — processes normally
        worker._process_message("block_proposals", "msg-001", fields)

        # Second call with same proposal_id — should skip
        worker._process_message("block_proposals", "msg-002", fields)

    # propose_pfsense_block called only once
    mock_propose.assert_called_once()

    # Both messages XACKed
    assert redis_mock.xack.call_count == 2


# ── Test 4: test_setnx_dedupe_keeps_key_on_failure ───────────────────────


def test_setnx_dedupe_keeps_key_on_failure():
    """propose_pfsense_block raises → dedupe key still exists (not deleted)."""
    redis_mock = MagicMock()
    redis_mock.set.return_value = True  # SETNX succeeds
    worker, _ = make_worker(redis_mock)

    fields = dict(VALID_STREAM_FIELDS)

    with patch(
        "engine.block_worker.propose_pfsense_block"
    ) as mock_propose:
        mock_propose.side_effect = RuntimeError("pipeline failed")

        try:
            worker._process_message("block_proposals", "msg-001", fields)
        except Exception as test_exc:
            logger.debug("test: exception caught internally by _process_message: %s", test_exc)

    # Verify SETNX was called for dedupe key with nx=True and ex=86400
    dedupe_set_calls = [
        call
        for call in redis_mock.set.call_args_list
        if "block:dedupe:" in str(call)
    ]
    assert len(dedupe_set_calls) == 1
    args, kwargs = dedupe_set_calls[0]
    assert "block:dedupe:alert-001" in args[0]
    assert kwargs.get("nx") is True
    assert kwargs.get("ex") == 86400

    # Verify no delete was called on the dedupe key (key persists)
    delete_calls = [
        call for call in redis_mock.delete.call_args_list
        if "block:dedupe:" in str(call)
    ]
    assert len(delete_calls) == 0


# ── Test 5: test_invalid_payload_goes_to_dlq ─────────────────────────────


def test_invalid_payload_goes_to_dlq():
    """Missing required fields → DLQ + XACK."""
    redis_mock = MagicMock()
    redis_mock.set.return_value = True
    worker, _ = make_worker(redis_mock)

    # Missing src_ip and severity
    invalid_fields = {
        "alert_id": "alert-001",
        "correlation_id": "corr-001",
    }

    with patch(
        "engine.block_worker.propose_pfsense_block"
    ) as mock_propose:
        worker._process_message("block_proposals", "msg-001", invalid_fields)

    # propose_pfsense_block NOT called
    mock_propose.assert_not_called()

    # DLQ emitted
    redis_mock.xadd.assert_called_once()
    dlq_args = redis_mock.xadd.call_args[0]
    assert dlq_args[0] == "alerts:dlq"
    dlq_fields = dlq_args[1]
    assert dlq_fields["error_class"] == "INVALID_PAYLOAD"

    # XACK called
    redis_mock.xack.assert_called_once_with(
        "block_proposals", "block-workers", "msg-001"
    )


# ── Test 6: test_graceful_shutdown_drains_inflight ───────────────────────


def test_graceful_shutdown_drains_inflight():
    """SIGTERM → in-flight completes, Redis closed."""
    redis_mock = MagicMock()
    redis_mock.set.return_value = True
    worker, _ = make_worker(redis_mock)

    with patch(
        "engine.block_worker.propose_pfsense_block"
    ) as mock_propose:
        mock_propose.return_value = make_pending_result()

        # Process one message (in-flight completes)
        worker._process_message(
            "block_proposals", "msg-001", dict(VALID_STREAM_FIELDS)
        )

        # Verify in-flight was tracked and cleared
        assert worker._inflight_message_id is None
        assert mock_propose.call_count == 1

        # Verify XACK called (message completed)
        redis_mock.xack.assert_called_once_with(
            "block_proposals", "block-workers", "msg-001"
        )

    # Now simulate shutdown cleanup
    worker._shutdown = True
    worker._shutdown_cleanup()

    # Verify Redis closed
    redis_mock.close.assert_called_once()


# ── Test 7: test_metrics_recorded_on_success ─────────────────────────────


def test_metrics_recorded_on_success():
    """Counter and histogram updated on successful proposal."""
    redis_mock = MagicMock()
    redis_mock.set.return_value = True
    worker, _ = make_worker(redis_mock)

    with patch(
        "engine.block_worker.propose_pfsense_block"
    ) as mock_propose, patch("engine.block_worker.metrics") as mock_metrics:
        mock_propose.return_value = make_pending_result()

        worker._process_message(
            "block_proposals", "msg-001", dict(VALID_STREAM_FIELDS)
        )

    # Counter incremented
    mock_metrics.counter.assert_called_with("soc_block_proposals_total")
    mock_metrics.counter.return_value.inc.assert_called()

    # Histogram observed
    mock_metrics.histogram.assert_called_with(
        "soc_block_proposal_latency_seconds"
    )
    mock_metrics.histogram.return_value.observe.assert_called()


# ── Test 8: test_consumer_group_created_if_missing ───────────────────────


def test_consumer_group_created_if_missing():
    """XGROUP CREATE MKSTREAM called when group does not exist."""
    redis_mock = MagicMock()
    worker, _ = make_worker(redis_mock)

    worker.ensure_consumer_group()

    redis_mock.xgroup_create.assert_called_once_with(
        "block_proposals", "block-workers", id="$", mkstream=True
    )