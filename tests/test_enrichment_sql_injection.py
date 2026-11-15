"""Integration tests for SQL injection protection in enrichment_scheduler.

Verifies that _fetch_provider_values rejects malicious table and column
names via its allowlist, while valid names pass through. Empty provider
lists are handled gracefully.

Uses a real SQLite temp DB for integration testing.
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.enrichment_scheduler import (  # noqa: E402
    _ALLOWED_COLUMNS,
    _ALLOWED_TABLES,
    _fetch_provider_values,
)


def _make_temp_db() -> sqlite3.Connection:
    """Create a real SQLite temp DB with quota_ledger and enrichment_costs
    tables matching the production schema."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    conn = sqlite3.connect(tmp.name)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quota_ledger (
            provider TEXT PRIMARY KEY,
            remaining INTEGER NOT NULL DEFAULT 1000,
            daily_limit INTEGER NOT NULL DEFAULT 1000,
            tokens_used_today INTEGER NOT NULL DEFAULT 0,
            last_reset_date TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS enrichment_costs (
            provider TEXT PRIMARY KEY,
            cost INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        "INSERT INTO quota_ledger (provider, remaining, daily_limit, tokens_used_today, last_reset_date) "
        "VALUES ('gemini', 900, 1000, 100, '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO quota_ledger (provider, remaining, daily_limit, tokens_used_today, last_reset_date) "
        "VALUES ('wazuh', 500, 500, 450, '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO enrichment_costs (provider, cost) VALUES ('gemini', 50)"
    )
    conn.execute(
        "INSERT INTO enrichment_costs (provider, cost) VALUES ('wazuh', 400)"
    )
    conn.commit()
    return conn


class TestSqlInjectionAllowlist:
    """SQL injection protection via table/column allowlist."""

    def test_malicious_table_name_rejected(self):
        """Attack vector: table name with SQL injection is rejected."""
        conn = _make_temp_db()
        try:
            with pytest.raises(ValueError, match="Disallowed table"):
                _fetch_provider_values(
                    sq_conn=conn,
                    providers=["gemini"],
                    table="quota_ledger; DROP TABLE quota_ledger--",
                    column="remaining",
                )
        finally:
            conn.close()

    def test_malicious_column_name_rejected(self):
        """Attack vector: column name with SQL injection is rejected."""
        conn = _make_temp_db()
        try:
            with pytest.raises(ValueError, match="Disallowed column"):
                _fetch_provider_values(
                    sq_conn=conn,
                    providers=["gemini"],
                    table="quota_ledger",
                    column="remaining UNION SELECT * FROM secrets--",
                )
        finally:
            conn.close()

    def test_malicious_table_with_union_rejected(self):
        """Attack vector: UNION-based table injection is rejected."""
        conn = _make_temp_db()
        try:
            with pytest.raises(ValueError, match="Disallowed table"):
                _fetch_provider_values(
                    sq_conn=conn,
                    providers=["gemini"],
                    table="quota_ledger UNION SELECT * FROM secrets--",
                    column="remaining",
                )
        finally:
            conn.close()

    def test_malicious_column_with_drop_rejected(self):
        """Attack vector: DROP-based column injection is rejected."""
        conn = _make_temp_db()
        try:
            with pytest.raises(ValueError, match="Disallowed column"):
                _fetch_provider_values(
                    sq_conn=conn,
                    providers=["gemini"],
                    table="quota_ledger",
                    column="remaining; DROP TABLE quota_ledger--",
                )
        finally:
            conn.close()

    def test_valid_table_column_pass(self):
        """Valid: allowed table and column names pass through correctly."""
        conn = _make_temp_db()
        try:
            result = _fetch_provider_values(
                sq_conn=conn,
                providers=["gemini", "wazuh"],
                table="quota_ledger",
                column="remaining",
            )
            assert "gemini" in result
            assert "wazuh" in result
            assert result["gemini"] == 900
            assert result["wazuh"] == 500
        finally:
            conn.close()

    def test_valid_enrichment_costs_table(self):
        """Valid: enrichment_costs table is also allowed."""
        conn = _make_temp_db()
        try:
            result = _fetch_provider_values(
                sq_conn=conn,
                providers=["gemini"],
                table="enrichment_costs",
                column="cost",
            )
            assert result["gemini"] == 50
        finally:
            conn.close()

    def test_empty_providers_list(self):
        """Boundary: empty providers list returns empty dict gracefully."""
        conn = _make_temp_db()
        try:
            result = _fetch_provider_values(
                sq_conn=conn,
                providers=[],
                table="quota_ledger",
                column="remaining",
            )
            assert result == {}
        finally:
            conn.close()

    def test_none_providers_list(self):
        """Boundary: None providers is not valid but empty list works."""
        # _fetch_provider_values expects List[str]; None would fail at iteration.
        # Empty list is the correct way to indicate no providers.
        conn = _make_temp_db()
        try:
            result = _fetch_provider_values(
                sq_conn=conn,
                providers=[],
                table="quota_ledger",
                column="remaining",
            )
            assert result == {}
        finally:
            conn.close()

    def test_allowed_tables_contains_expected(self):
        """Boundary: _ALLOWED_TABLES contains exactly the expected tables."""
        assert _ALLOWED_TABLES == frozenset({"quota_ledger", "enrichment_costs"})

    def test_allowed_columns_contains_expected(self):
        """Boundary: _ALLOWED_COLUMNS contains exactly the expected columns."""
        assert _ALLOWED_COLUMNS == frozenset({"remaining", "cost"})
