"""Hash chain crash simulation test (Track A2).

Simulates a crash mid-batch during hash chain sealing and verifies
that chain integrity is maintained on restart.

Uses a real SQLite temp database (not mock) with psycopg2 mocked at
the module level so engine.hash_chain_sealer can be imported.

Property verified:
  - First batch is durable in audit_chain after simulated crash
  - Second batch remains in handoffs (not in audit_chain)
  - Chain hash integrity is maintained (genesis -> batch1 linkage)
  - Restart processes remaining handoffs without duplication
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import logging
import pytest

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Mock psycopg2 so engine.hash_chain_sealer can be imported (not installed)
# ---------------------------------------------------------------------------

class _MockCursor:
    """Placeholder so type annotations resolve."""
    pass


class _MockConnection:
    """Placeholder so type annotations resolve."""
    pass


class _MockExtras:
    @staticmethod
    def execute_values(cursor, sql, rows):
        """Bulk insert: iterate rows and execute individual INSERTs via cursor."""
        if hasattr(cursor, 'execute_values'):
            cursor.execute_values(sql, rows)
        else:
            # Fallback: execute each row individually
            for row in rows:
                cursor.execute(sql, row)


# Stub installed only when real psycopg2 unavailable (Windows, minimal envs). Real module used when present to avoid poisoning other tests' session.
try:
    import psycopg2
    import psycopg2.extensions
    import psycopg2.extras
except ImportError:
    sys.modules["psycopg2"] = SimpleNamespace(
        extensions=SimpleNamespace(cursor=_MockCursor),
        extras=_MockExtras,
        connect=lambda *a, **k: None,
        Error=Exception,
        ProgrammingError=Exception,
        OperationalError=Exception,
        IntegrityError=Exception,
    )
    sys.modules["psycopg2.extensions"] = SimpleNamespace(cursor=_MockCursor)
    sys.modules["psycopg2.extras"] = _MockExtras

from engine.hash_chain_sealer import (  # noqa: E402
    DEFAULT_BATCH_SIZE,
    GENESIS_HASH,
    _process_pending_batches,
    compute_chain_hashes,
    create_pending_cursor,
    fetch_pending_batches,
    insert_chain_links,
    seal_audit_chain_with_connection,
)


# ---------------------------------------------------------------------------
# SQLite-backed psycopg2-compatible adapters
# ---------------------------------------------------------------------------

class SQLiteCursor:
    """Wraps sqlite3.Cursor to present a psycopg2-compatible interface."""

    def __init__(self, sqlite_conn: sqlite3.Connection):
        self._conn = sqlite_conn
        self._cur = sqlite_conn.cursor()
        self._closed = False
        self.connection = SimpleNamespace(encoding="UTF8")

    def execute(self, sql: str, params: tuple = ()) -> None:
        if isinstance(sql, bytes):
            sql = sql.decode("utf-8")
        self._cur.execute(sql, params)

    def fetchone(self) -> tuple | None:
        return self._cur.fetchone()

    def fetchmany(self, size: int) -> list[tuple]:
        return self._cur.fetchmany(size)

    def close(self) -> None:
        if not self._closed:
            self._cur.close()
            self._closed = True

    def execute_values(self, sql: str, rows: list[tuple]) -> None:
        """Bulk insert: convert psycopg2 %s placeholders to SQLite ? and execute each row."""
        # psycopg2 execute_values with "VALUES %s" expands to multiple value groups.
        # For SQLite, replace %s with appropriate ? placeholders per row.
        if "%s" in sql:
            # Count columns per row
            n_cols = len(rows[0]) if rows else 0
            placeholders = ",".join(["?"] * n_cols)
            # Replace "VALUES %s" with "VALUES (placeholders)" and execute per row
            base_sql = sql.replace("VALUES %s", f"VALUES ({placeholders})")
            for row in rows:
                self._cur.execute(base_sql, row)
        else:
            for row in rows:
                self._cur.execute(sql, row)

    def mogrify(self, template: bytes, args: tuple) -> bytes:
        """Interpolate args into a bytes template, replacing %s placeholders.

        psycopg2's execute_values calls cur.mogrify() to build parameterized
        query fragments. We mimic this for SQLite by escaping string values
        and substituting them into the template.
        """
        result = template
        for arg in args:
            if arg is None:
                replacement = b"NULL"
            elif isinstance(arg, str):
                escaped = arg.replace("'", "''")
                replacement = ("'" + escaped + "'").encode("utf-8")
            elif isinstance(arg, bytes):
                replacement = arg
            else:
                replacement = str(arg).encode("utf-8")
            result = result.replace(b"%s", replacement, 1)
        return result

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


class SQLiteConnection:
    """Wraps sqlite3.Connection to present a psycopg2-compatible interface."""

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._closed = False

    def cursor(self, name: str | None = None, withhold: bool = False) -> SQLiteCursor:
        # name/withhold are psycopg2 server-side cursor params; SQLite
        # doesn't need them but we accept them for interface compatibility.
        return SQLiteCursor(self._conn)

    def commit(self) -> None:
        if not self._closed:
            self._conn.commit()

    def rollback(self) -> None:
        if not self._closed:
            self._conn.rollback()

    def close(self) -> None:
        if not self._closed:
            self._conn.close()
            self._closed = True


# ---------------------------------------------------------------------------
# Database schema setup
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS handoffs (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_chain (
    chain_seq INTEGER PRIMARY KEY,
    table_name TEXT NOT NULL,
    row_id INTEGER NOT NULL,
    row_ts TEXT NOT NULL,
    canonical_payload_sha256 TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    row_hash TEXT NOT NULL
);
"""

INSERT_HANDOFF_SQL = """
INSERT INTO handoffs (id, ts, payload_sha256) VALUES (?, ?, ?)
"""


def _sha256_hex(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _setup_db(db_path: str, n_rows: int) -> None:
    """Create schema and insert N handoff rows with valid payload_sha256."""
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_SQL)
    for i in range(1, n_rows + 1):
        payload_sha = _sha256_hex(f"payload-{i}")
        conn.execute(INSERT_HANDOFF_SQL, (i, f"2024-01-01 00:00:{i:02d}", payload_sha))
    conn.commit()
    conn.close()


def _count_audit_chain(db_path: str) -> int:
    conn = sqlite3.connect(db_path)
    cur = conn.execute("SELECT COUNT(*) FROM audit_chain")
    count = cur.fetchone()[0]
    conn.close()
    return count


def _count_handoffs(db_path: str) -> int:
    conn = sqlite3.connect(db_path)
    cur = conn.execute("SELECT COUNT(*) FROM handoffs")
    count = cur.fetchone()[0]
    conn.close()
    return count


def _get_last_chain_state(db_path: str) -> tuple[int, str]:
    conn = sqlite3.connect(db_path)
    cur = conn.execute(
        "SELECT chain_seq, row_hash FROM audit_chain ORDER BY chain_seq DESC LIMIT 1"
    )
    row = cur.fetchone()
    conn.close()
    if row is None:
        return 0, GENESIS_HASH
    return row[0], row[1]


def _verify_chain_integrity(db_path: str) -> bool:
    """Verify that every row_hash chains correctly from genesis."""
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT chain_seq, previous_hash, row_hash, canonical_payload_sha256 "
        "FROM audit_chain ORDER BY chain_seq ASC"
    ).fetchall()
    conn.close()

    prev_hash = GENESIS_HASH
    for seq, prev, row_hash, payload_sha in rows:
        expected_prev = prev_hash
        if prev != expected_prev:
            return False
        # Recompute row_hash
        hasher = hashlib.sha256()
        hasher.update(str(seq).encode("utf-8"))
        hasher.update(prev.encode("utf-8"))
        hasher.update(payload_sha.encode("utf-8"))
        expected_hash = hasher.hexdigest()
        if row_hash != expected_hash:
            return False
        prev_hash = row_hash
    return True


def _get_remaining_handoffs(db_path: str) -> list[tuple]:
    """Return handoffs not yet in audit_chain (pending)."""
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        """
        SELECT h.id, h.ts, h.payload_sha256
        FROM handoffs h
        LEFT JOIN audit_chain a ON a.row_id = h.id
        WHERE a.row_id IS NULL
        ORDER BY h.ts ASC, h.id ASC
        """
    ).fetchall()
    conn.close()
    return rows


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestHashChainCrashSimulation:
    """Crash mid-batch and verify chain integrity on restart."""

    def test_crash_mid_batch_preserves_chain_integrity(self):
        """Simulate crash after first batch commits; verify chain and restart."""
        n_rows = 6
        batch_size = n_rows // 2  # 3 per batch
        db_fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(db_fd)

        try:
            _setup_db(db_path, n_rows)

            # --- First seal: process batch 1 (3 rows), then "crash" ---
            conn1 = SQLiteConnection(db_path)
            cursor1 = conn1.cursor()
            last_seq, prev_hash = 0, GENESIS_HASH
            pending_cursor = create_pending_cursor(conn1)
            batches = list(fetch_pending_batches(pending_cursor, batch_size))
            assert len(batches) == 2, f"Expected 2 batches, got {len(batches)}"

            # Process first batch
            batch1 = batches[0]
            rows1, seq1, hash1 = compute_chain_hashes(batch1, last_seq, prev_hash)
            insert_cursor1 = conn1.cursor()
            insert_chain_links(insert_cursor1, rows1)
            insert_cursor1.close()
            conn1.commit()

            # Verify batch 1 is durable
            chain_count = _count_audit_chain(db_path)
            assert chain_count == batch_size, \
                f"Batch 1 should have {batch_size} chain links, got {chain_count}"

            # --- Simulate crash: close connection before batch 2 ---
            cursor1.close()
            conn1.close()

            # --- Verify chain integrity after crash ---
            last_seq_after, prev_hash_after = _get_last_chain_state(db_path)
            assert last_seq_after == batch_size, \
                f"Last seq should be {batch_size}, got {last_seq_after}"
            assert prev_hash_after != GENESIS_HASH, \
                "Chain should have advanced beyond genesis"
            assert _verify_chain_integrity(db_path), \
                "Chain hash integrity must be maintained"

            # --- Verify second batch still in handoffs ---
            remaining = _get_remaining_handoffs(db_path)
            assert len(remaining) == batch_size, \
                f"Batch 2 ({batch_size} rows) should still be pending, got {len(remaining)}"

            # --- Restart: process remaining without duplication ---
            conn2 = SQLiteConnection(db_path)
            cursor2 = conn2.cursor()
            last_seq, prev_hash = _get_last_chain_state(db_path)
            pending_cursor = create_pending_cursor(conn2)
            batches2 = list(fetch_pending_batches(pending_cursor, batch_size))
            assert len(batches2) == 1, \
                f"Expected 1 remaining batch, got {len(batches2)}"

            batch2 = batches2[0]
            rows2, seq2, hash2 = compute_chain_hashes(
                batch2, last_seq, prev_hash
            )
            insert_cursor2 = conn2.cursor()
            insert_chain_links(insert_cursor2, rows2)
            insert_cursor2.close()
            conn2.commit()
            cursor2.close()

            # --- Verify all rows processed, no duplication ---
            total_chain = _count_audit_chain(db_path)
            assert total_chain == n_rows, \
                f"All {n_rows} rows should be in audit_chain, got {total_chain}"
            remaining_after = _get_remaining_handoffs(db_path)
            assert len(remaining_after) == 0, \
                "No pending handoffs should remain after restart"

            # --- Verify full chain integrity ---
            assert _verify_chain_integrity(db_path), \
                "Full chain hash integrity must be maintained after restart"

            conn2.close()

        finally:
            # Cleanup
            try:
                os.unlink(db_path)
            except OSError as e:
                logger.warning("suppressed OSError during cleanup: %s", e)

    def test_crash_before_first_batch_commit(self):
        """If crash occurs before any commit, no chain links are persisted."""
        n_rows = 4
        batch_size = 2
        db_fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(db_fd)

        try:
            _setup_db(db_path, n_rows)

            conn = SQLiteConnection(db_path)
            pending_cursor = create_pending_cursor(conn)
            batches = list(fetch_pending_batches(pending_cursor, batch_size))
            assert len(batches) == 2

            # Process first batch but DON'T commit
            batch1 = batches[0]
            rows1, seq1, hash1 = compute_chain_hashes(batch1, 0, GENESIS_HASH)
            with conn.cursor() as insert_cursor:
                insert_chain_links(insert_cursor, rows1)
            # Simulate crash: close without committing
            conn.close()

            # Verify nothing was committed
            chain_count = _count_audit_chain(db_path)
            assert chain_count == 0, \
                "No chain links should be persisted before commit"
            remaining = _get_remaining_handoffs(db_path)
            assert len(remaining) == n_rows, \
                "All handoffs should still be pending"

        finally:
            try:
                os.unlink(db_path)
            except OSError as e:
                logger.warning("suppressed OSError during cleanup: %s", e)

    def test_full_batch_processing_no_crash(self):
        """When no crash occurs, all rows are processed in one seal call."""
        n_rows = 5
        db_fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(db_fd)

        try:
            _setup_db(db_path, n_rows)

            conn = SQLiteConnection(db_path)
            last_seq, prev_hash = 0, GENESIS_HASH
            pending_cursor = create_pending_cursor(conn)
            batches = list(fetch_pending_batches(pending_cursor, n_rows))
            assert len(batches) == 1

            batch = batches[0]
            rows, seq, hash_val = compute_chain_hashes(batch, last_seq, prev_hash)
            with conn.cursor() as insert_cursor:
                insert_chain_links(insert_cursor, rows)
            conn.commit()

            chain_count = _count_audit_chain(db_path)
            assert chain_count == n_rows
            assert _verify_chain_integrity(db_path)

            conn.close()

        finally:
            try:
                os.unlink(db_path)
            except OSError as e:
                logger.warning("suppressed OSError during cleanup: %s", e)


class TestHashChainGenesisLinkage:
    """Verify genesis hash linkage in chain integrity."""

    def test_genesis_to_batch1_linkage(self):
        """First row in chain must reference GENESIS_HASH as previous_hash."""
        n_rows = 3
        db_fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(db_fd)

        try:
            _setup_db(db_path, n_rows)

            conn = SQLiteConnection(db_path)
            pending_cursor = create_pending_cursor(conn)
            batches = list(fetch_pending_batches(pending_cursor, n_rows))
            batch = batches[0]
            rows, seq, hash_val = compute_chain_hashes(batch, 0, GENESIS_HASH)
            with conn.cursor() as insert_cursor:
                insert_chain_links(insert_cursor, rows)
            conn.commit()

            # Verify first row's previous_hash is GENESIS_HASH
            conn2 = sqlite3.connect(db_path)
            first_row = conn2.execute(
                "SELECT previous_hash FROM audit_chain WHERE chain_seq = 1"
            ).fetchone()
            conn2.close()
            assert first_row is not None
            assert first_row[0] == GENESIS_HASH, \
                f"First row previous_hash should be GENESIS_HASH, got {first_row[0]}"

            conn.close()

        finally:
            try:
                os.unlink(db_path)
            except OSError as e:
                logger.warning("suppressed OSError during cleanup: %s", e)
