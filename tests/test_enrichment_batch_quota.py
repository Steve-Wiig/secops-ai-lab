"""Integration test for enrichment_scheduler._check_batch_quota with
a real SQLite temp DB.

Covers:
- Sufficient quota for all providers → no exception
- Insufficient quota for a needed provider → ValueError
- Provider not configured in quota_ledger → ProviderNotConfiguredError
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.enrichment_scheduler import (  # noqa: E402
    _check_batch_quota,
    clear_cache,
    ProviderNotConfiguredError,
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


def test_check_batch_quota_sufficient_no_exception():
    """All providers have sufficient remaining quota → no exception raised."""
    conn = _make_temp_db()
    try:
        cursor = conn.cursor()
        _check_batch_quota(
            sq_conn=conn,
            providers_in_batch=["gemini", "wazuh"],
            providers_needed=["gemini", "wazuh"],
            cursor=cursor,
        )
        # No exception means quota check passed.
    finally:
        conn.close()


def test_check_batch_quota_insufficient_raises_valueerror():
    """Provider with insufficient remaining quota → ValueError."""
    conn = _make_temp_db()
    try:
        cursor = conn.cursor()
        # wazuh has 500 remaining, cost is 400 → sufficient by default.
        # Override wazuh remaining to 50 to simulate insufficient quota.
        cursor.execute(
            "UPDATE quota_ledger SET remaining = 50 WHERE provider = 'wazuh'"
        )
        conn.commit()
        # Invalidate the fetch cache so the UPDATE is visible.
        clear_cache()
        with pytest.raises(ValueError, match="Insufficient quota"):
            _check_batch_quota(
                sq_conn=conn,
                providers_in_batch=["gemini", "wazuh"],
                providers_needed=["wazuh"],
                cursor=cursor,
            )
    finally:
        conn.close()


def test_check_batch_quota_provider_not_configured():
    """Provider missing from quota_ledger → ProviderNotConfiguredError."""
    conn = _make_temp_db()
    try:
        cursor = conn.cursor()
        with pytest.raises(ProviderNotConfiguredError, match="not configured"):
            _check_batch_quota(
                sq_conn=conn,
                providers_in_batch=["unknown_provider"],
                providers_needed=[],
                cursor=cursor,
            )
    finally:
        conn.close()


def test_check_batch_quota_empty_batch_no_exception():
    """Empty batch → no exception, no providers to check."""
    conn = _make_temp_db()
    try:
        cursor = conn.cursor()
        _check_batch_quota(
            sq_conn=conn,
            providers_in_batch=[],
            providers_needed=[],
            cursor=cursor,
        )
    finally:
        conn.close()
