"""Integration tests for observability health check functions.

Covers:
- health_redis()            (healthy + unhealthy via a mocked redis client)
- health_openrouter()       (healthy + unhealthy via mocked urllib.request.urlopen)
- health_quota_ledger()     (healthy + unhealthy via a real SQLite temp DB)
- health_budget_broker()    (healthy + unhealthy via a real Unix domain socket)
"""
from __future__ import annotations

import os
import socket as _socket_module
import sqlite3
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# Mark all AF_UNIX socket tests as linux-only
pytestmark = pytest.mark.linux_only

from engine.observability import (  # noqa: E402
    health_budget_broker,
    health_openrouter,
    health_quota_ledger,
    health_redis,
)


# ---------------------------------------------------------------------------
# health_redis()
# ---------------------------------------------------------------------------

def test_health_redis_healthy():
    """Redis PING succeeds -> healthy with latency."""
    redis_client = MagicMock()
    redis_client.ping.return_value = True

    result = health_redis(redis_client)

    assert result["component"] == "redis"
    assert result["status"] == "healthy"
    assert isinstance(result["latency_ms"], (int, float))
    assert result["latency_ms"] >= 0
    redis_client.ping.assert_called_once()


def test_health_redis_unhealthy():
    """Redis PING raises -> unhealthy with error details, no exception propagates."""
    redis_client = MagicMock()
    redis_client.ping.side_effect = ConnectionError("redis down")

    result = health_redis(redis_client)

    assert result["component"] == "redis"
    assert result["status"] == "unhealthy"
    assert result["error_type"] == "ConnectionError"
    assert result["error_message"] == "redis down"
    assert isinstance(result["latency_ms"], (int, float))


# ---------------------------------------------------------------------------
# health_openrouter()
# ---------------------------------------------------------------------------

def test_health_openrouter_healthy():
    """OpenRouter models catalog reachable -> healthy."""
    mock_resp = MagicMock()
    mock_resp.read.return_value = b"{}"
    with patch("urllib.request.urlopen", return_value=mock_resp):
        result = health_openrouter(timeout_sec=5)

    assert result["component"] == "openrouter"
    assert result["status"] == "healthy"
    assert isinstance(result["latency_ms"], (int, float))


def test_health_openrouter_unhealthy():
    """OpenRouter unreachable -> unhealthy, no exception propagates."""
    from urllib.error import URLError

    with patch("urllib.request.urlopen", side_effect=URLError("network down")):
        result = health_openrouter(timeout_sec=5)

    assert result["component"] == "openrouter"
    assert result["status"] == "unhealthy"
    assert result["error_type"] == "URLError"
    assert isinstance(result["latency_ms"], (int, float))


# ---------------------------------------------------------------------------
# health_quota_ledger()
# ---------------------------------------------------------------------------

def test_health_quota_ledger_healthy(tmp_path):
    """Quota ledger DB opens and answers SELECT 1 -> healthy."""
    db_path = str(tmp_path / "quota_ledger.db")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS quota_ledger (adapter_id TEXT PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()

    result = health_quota_ledger(db_path)

    assert result["component"] == "quota_ledger"
    assert result["status"] == "healthy"
    assert isinstance(result["latency_ms"], (int, float))


def test_health_quota_ledger_unhealthy(tmp_path):
    """Quota ledger DB path not openable -> unhealthy, no exception propagates."""
    db_path = str(tmp_path / "no_such_dir" / "quota_ledger.db")

    result = health_quota_ledger(db_path)

    assert result["component"] == "quota_ledger"
    assert result["status"] == "unhealthy"
    assert "error_type" in result
    assert "error_message" in result


# ---------------------------------------------------------------------------
# health_budget_broker()
# ---------------------------------------------------------------------------

def test_health_budget_broker_healthy(tmp_path):
    """Budget broker Unix socket accepts a connect -> healthy."""
    if not hasattr(_socket_module, "AF_UNIX"):
        pytest.skip("AF_UNIX not available on this platform")

    sock_path = str(tmp_path / "budget_broker.sock")
    listener = _socket_module.socket(_socket_module.AF_UNIX, _socket_module.SOCK_STREAM)
    listener.bind(sock_path)
    listener.listen(1)
    try:
        result = health_budget_broker(sock_path)
        assert result["component"] == "budget_broker"
        assert result["status"] == "healthy"
        assert isinstance(result["latency_ms"], (int, float))
    finally:
        listener.close()
        os.unlink(sock_path)


def test_health_budget_broker_path_missing(tmp_path):
    """Socket path does not exist -> unhealthy."""
    sock_path = str(tmp_path / "does_not_exist.sock")

    result = health_budget_broker(sock_path)

    assert result["component"] == "budget_broker"
    assert result["status"] == "unhealthy"
    assert result["error"] == "socket path does not exist"


def test_health_budget_broker_not_a_socket(tmp_path):
    """Path exists but is not a Unix domain socket -> unhealthy."""
    sock_path = str(tmp_path / "not_a_socket")
    Path(sock_path).write_text("not a socket")

    result = health_budget_broker(sock_path)

    assert result["component"] == "budget_broker"
    assert result["status"] == "unhealthy"
    assert result["error"] == "path is not a Unix domain socket"
