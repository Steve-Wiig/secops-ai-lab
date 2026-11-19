"""Integration test for hash_chain_sealer cursor leak fix (AUDIT [15], QW-4).

Verifies that server-side cursors are properly closed even when an exception
occurs mid-batch processing. Uses mocked database connections to avoid
requiring a live PostgreSQL instance.

Property verified: No cursor objects remain open after an exception is raised
during batch processing — every created cursor is closed via try/finally or
context manager.
"""

import sys
from unittest.mock import MagicMock, patch

import pytest

# Stub installed only when real psycopg2 unavailable (Windows, minimal envs). Real module used when present to avoid poisoning other tests' session.
try:
    import psycopg2
    import psycopg2.extensions
    import psycopg2.extras
except ImportError:
    sys.modules["psycopg2"] = MagicMock()
    sys.modules["psycopg2.extensions"] = MagicMock()
    sys.modules["psycopg2.extras"] = MagicMock()

from engine.hash_chain_sealer import (  # noqa: E402
    create_pending_cursor,
    seal_audit_chain_with_connection,
)


class TestHashChainCursorLeak:
    """Verify cursor lifecycle management in hash_chain_sealer."""

    def test_create_pending_cursor_closes_on_execute_failure(self):
        """Cursor must be closed when execute() raises — no leak on error."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.execute.side_effect = RuntimeError("Simulated query failure")

        with pytest.raises(RuntimeError, match="Simulated query failure"):
            create_pending_cursor(mock_conn)

        # Cursor.close() must have been called on the exception path
        mock_cursor.close.assert_called_once()

    def test_create_pending_cursor_returns_open_cursor_on_success(self):
        """Cursor must be returned (not closed) when execute() succeeds."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.execute.return_value = None

        result = create_pending_cursor(mock_conn)

        assert result is mock_cursor
        mock_cursor.close.assert_not_called()

    def test_seal_audit_chain_with_connection_closes_pending_cursor_on_failure(self):
        """Pending cursor must be closed when _process_pending_batches raises."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pending_cursor = MagicMock()

        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.__enter__ = MagicMock(return_value=mock_cursor)
        mock_cursor.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchone.return_value = (0, "0" * 64)

        with patch("engine.hash_chain_sealer.create_pending_cursor") as mock_create:
            mock_create.return_value = mock_pending_cursor
            mock_pending_cursor.__enter__ = MagicMock(return_value=mock_pending_cursor)
            mock_pending_cursor.__exit__ = MagicMock(return_value=False)

            with patch(
                "engine.hash_chain_sealer._process_pending_batches",
                side_effect=RuntimeError("Batch processing failed"),
            ):
                with pytest.raises(RuntimeError, match="Batch processing failed"):
                    seal_audit_chain_with_connection(
                        mock_conn, lock_id=37001, batch_size=100
                    )

            # The context manager __exit__ must have been called (closes cursor)
            mock_pending_cursor.__exit__.assert_called_once()

    def test_seal_audit_chain_with_connection_closes_main_cursor_on_failure(self):
        """Main cursor must be closed via context manager when sealer fails."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()

        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.__enter__ = MagicMock(return_value=mock_cursor)
        mock_cursor.__exit__ = MagicMock(return_value=False)
        mock_cursor.fetchone.return_value = (0, "0" * 64)

        with patch("engine.hash_chain_sealer.create_pending_cursor") as mock_create:
            mock_pending = MagicMock()
            mock_pending.__enter__ = MagicMock(return_value=mock_pending)
            mock_pending.__exit__ = MagicMock(return_value=False)
            mock_create.return_value = mock_pending

            with patch(
                "engine.hash_chain_sealer._process_pending_batches",
                side_effect=RuntimeError("Boom"),
            ):
                with pytest.raises(RuntimeError):
                    seal_audit_chain_with_connection(mock_conn, lock_id=37001)

            # Main cursor context manager __exit__ called → cursor closed
            mock_cursor.__exit__.assert_called_once()


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-v"]))
