"""Unit test for Wazuh proposals audit timer retry bound (P3-3, QW-6).

Verifies that _queue_audit_entry with max_retries=3 stops retrying after
3 consecutive DB failures, and that the timer is cancelled on successful flush.

Property verified: Under persistent DB failure, the audit timer stops rescheduling
after max_retries attempts are exhausted — entries move to dead-letter queue.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

import engine.writeback.wazuh_proposals as wp


class TestWazuhTimerBound:
    """Verify audit timer retry bounding behavior."""

    def setup_method(self):
        """Reset module-level state before each test."""
        wp._audit_batch.clear()
        wp._dead_letter_queue.clear()
        wp._audit_flush_timer = None
        wp._db_initialized = False
        wp._db_connection = None
        wp._batch_mode_enabled = True  # Required for audit queueing

    def teardown_method(self):
        """Cancel any pending timer after each test."""
        if wp._audit_flush_timer is not None:
            wp._audit_flush_timer.cancel()
            wp._audit_flush_timer = None

    def test_queue_audit_entry_accepts_max_retries_param(self):
        """_queue_audit_entry must accept max_retries parameter (default 3)."""
        wp._queue_audit_entry(1, "SUBMIT", None, "pending", "cli")
        assert len(wp._audit_batch) == 1
        entry = wp._audit_batch[0]
        # Entry format: (..., retry_count, max_retries)
        assert entry[7] == 3  # max_retries defaults to 3

    def test_queue_audit_entry_uses_custom_max_retries(self):
        """_queue_audit_entry must honor custom max_retries value."""
        wp._queue_audit_entry(1, "SUBMIT", None, "pending", "cli", max_retries=1)
        entry = wp._audit_batch[0]
        assert entry[7] == 1

    def test_flush_audit_batch_stops_after_max_retries_exhausted(self):
        """Persistent DB failure: timer stops after max_retries, entries go to dead-letter."""
        wp._queue_audit_entry(1, "SUBMIT", None, "pending", "cli", max_retries=3)

        # Mock _get_connection to always raise sqlite3.Error
        with patch.object(wp, "_get_connection", side_effect=wp.sqlite3.Error("DB down")):
            # max_retries=3 means: initial attempt (retry_count=0) + 3 retries = 4 total
            # Call 1: retry_count 0 -> re-queue with 1
            wp._flush_audit_batch()
            # Call 2: retry_count 1 -> re-queue with 2
            wp._flush_audit_batch()
            # Call 3: retry_count 2 -> re-queue with 3
            wp._flush_audit_batch()
            # Call 4: retry_count 3 -> 3 < 3 is False -> dead-letter
            wp._flush_audit_batch()

        # Entry should have been retried 3 times then moved to dead-letter queue
        assert len(wp._audit_batch) == 0, "Batch should be empty after retries exhausted"
        assert len(wp._dead_letter_queue) == 1, "Entry should be in dead-letter queue"

        # Verify retry count reached max_retries
        dlq_entry = wp._dead_letter_queue[0]
        assert dlq_entry[6] == 3, f"Expected retry_count=3, got {dlq_entry[6]}"
        assert dlq_entry[7] == 3, f"Expected max_retries=3, got {dlq_entry[7]}"

    def test_flush_audit_batch_cancels_timer_on_success(self):
        """Successful flush must cancel any existing flush timer."""
        # Pre-set a timer mock. Mock _schedule_audit_flush so queueing
        # doesn't overwrite our timer with a real threading.Timer.
        timer_mock = MagicMock()
        timer_mock.is_alive.return_value = True
        wp._audit_flush_timer = timer_mock

        with patch.object(wp, "_schedule_audit_flush"):
            wp._queue_audit_entry(1, "SUBMIT", None, "pending", "cli")

            # Mock successful DB connection
            mock_conn = MagicMock()
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value = mock_cursor
            mock_cursor.executemany.return_value = None
            mock_conn.commit.return_value = None

            with patch.object(wp, "_get_connection", return_value=mock_conn):
                wp._flush_audit_batch()

        # The pre-existing timer's cancel() must have been called
        timer_mock.cancel.assert_called_once()
        assert len(wp._audit_batch) == 0, "Batch should be cleared after successful flush"

    def test_flush_audit_batch_retries_within_limit(self):
        """DB failure: entries retried up to max_retries, not beyond."""
        call_count = 0

        def flaky_connection():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise wp.sqlite3.Error("Transient failure")
            mock_conn = MagicMock()
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value = mock_cursor
            mock_cursor.executemany.return_value = None
            mock_conn.commit.return_value = None
            return mock_conn

        wp._queue_audit_entry(1, "SUBMIT", None, "pending", "cli", max_retries=3)

        with patch.object(wp, "_get_connection", side_effect=flaky_connection):
            wp._flush_audit_batch()  # First attempt fails, entry re-queued with retry_count=1
            wp._flush_audit_batch()  # Second attempt succeeds

        assert len(wp._audit_batch) == 0, "Batch should be empty after successful retry"
        assert len(wp._dead_letter_queue) == 0, "No entries should reach dead-letter queue"


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-v"]))
