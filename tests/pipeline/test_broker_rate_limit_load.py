"""Broker rate limit load test (Track A3).

Spawns 200 concurrent socket connections to the development budget broker
within a 1-second window and verifies that exactly _RATE_LIMIT_MAX_CONNECTIONS
(100) are accepted while the remainder are rejected.

Property verified:
  - Rate limiting enforces max 100 concurrent connections per 60s window
  - Excess connections receive rejection response (RATE_LIMITED)
  - p99 acceptance latency measured under load

Note: The broker code returns "RATE_LIMITED" for rate-limited connections
(not "BUDGET_CONTROL_FAILURE" as mentioned in some design docs). This test
validates actual implementation behavior.

Baseline metrics (to be updated after Linux CI run):
  - p99 acceptance latency: TBD ms
  - Accepted connections: 100 / 200
  - Rejected connections: 100 / 200
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

# Stub installed only when real fcntl unavailable (Windows, minimal envs). Real module used when present to avoid poisoning other tests' session.
try:
    import fcntl
except ImportError:
    sys.modules["fcntl"] = SimpleNamespace(flock=lambda *a, **k: None)

from engine.development_budget_broker import (
    DevelopmentBudgetBroker,
    _RATE_LIMIT_MAX_CONNECTIONS,
)
from overnight.budget_manager import APIBudgetManager

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Linux-only feature (AF_UNIX/Symlinks/bwrap)")


def _make_budget(tmp_path: Path) -> APIBudgetManager:
    return APIBudgetManager(
        limits={
            "openrouter": {"per_minute": 1000, "per_hour": 1000, "per_day": 1000},
            "gemini": {"per_minute": 1000, "per_hour": 1000, "per_day": 1000},
        },
        usage_file=tmp_path / "api_usage.json",
        lock_file=tmp_path / "api_usage.lock",
    )


def _send_request(socket_path: Path, timeout: float = 5.0) -> dict:
    """Send a single reserve request and return the parsed response."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(socket_path))
        sock.sendall(b'{"op":"reserve","provider":"openrouter","model":"test"}\n')
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    return json.loads(data.split(b"\n", 1)[0])


def _worker(socket_path: Path, results: list, errors: list, start_barrier: threading.Barrier):
    """Worker thread: wait for barrier, then send request and record result."""
    start_barrier.wait()  # All threads start simultaneously
    send_time = time.monotonic()
    try:
        resp = _send_request(socket_path)
        latency = time.monotonic() - send_time
        results.append((resp, latency))
    except Exception as e:
        errors.append(str(e))


def test_broker_rate_limit_load(tmp_path):
    """Load test: 200 concurrent connections, expect 100 accepted, 100 rejected.

    Spawns 200 threads that simultaneously connect to the broker within
    a 1-second window. Verifies rate limiting allows exactly
    _RATE_LIMIT_MAX_CONNECTIONS (100) connections and rejects the rest.

    Baseline metrics recorded in docstring — update after Linux CI run.
    """
    budget = _make_budget(tmp_path)
    socket_path = tmp_path / "budget.sock"

    broker = DevelopmentBudgetBroker(
        budget=budget,
        socket_path=socket_path,
    )
    broker.start()
    try:
        # Give broker a moment to start listening
        time.sleep(0.2)

        n_connections = 200
        results: list = []
        errors: list = []
        barrier = threading.Barrier(n_connections)

        threads = []
        for _ in range(n_connections):
            t = threading.Thread(
                target=_worker,
                args=(socket_path, results, errors, barrier),
            )
            threads.append(t)

        # Start all threads rapidly (within ~1 second window)
        start_wall = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        elapsed = time.monotonic() - start_wall

        # Analyze results
        accepted = sum(1 for r, _ in results if r.get("ok") is True)
        rate_limited = sum(
            1 for r, _ in results if r.get("ok") is False and r.get("error") == "RATE_LIMITED"
        )
        other_errors = len(results) - accepted - rate_limited

        # Measure p99 latency
        latencies = sorted([lat for _, lat in results])
        p99_latency = latencies[int(len(latencies) * 0.99)] if latencies else 0.0

        # Assertions
        assert accepted == _RATE_LIMIT_MAX_CONNECTIONS, \
            f"Expected {_RATE_LIMIT_MAX_CONNECTIONS} accepted, got {accepted}"
        assert rate_limited == n_connections - _RATE_LIMIT_MAX_CONNECTIONS, \
            f"Expected {n_connections - _RATE_LIMIT_MAX_CONNECTIONS} rate-limited, got {rate_limited}"
        assert other_errors == 0, \
            f"Unexpected non-rate-limit errors: {other_errors}"
        assert len(errors) == 0, f"Connection errors: {errors[:5]}"
        assert elapsed < 1.0, f"Connections should be established within 1s, took {elapsed:.2f}s"

        # Log baseline metrics
        print(
            f"\n[BASELINE] broker_rate_limit_load: "
            f"accepted={accepted}, rejected={rate_limited}, "
            f"p99_latency={p99_latency*1000:.1f}ms, "
            f"elapsed={elapsed:.2f}s"
        )

    finally:
        broker.stop()

