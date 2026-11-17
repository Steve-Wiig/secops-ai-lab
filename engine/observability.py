"""Shared observability infrastructure for SOC Autopilot.

Provides:
- Structured JSON logging with correlation IDs for request tracing.
- Metrics emission hooks (counters/histograms) for LLM latency, quota
  consumption, sandbox spawn time, and writeback success/failure ratio.
- Health check functions for Redis, OpenRouter, quota ledger DB, and
  budget broker socket liveness.

No new dependencies beyond stdlib.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Correlation ID context (thread-local for simple request tracing)
# ---------------------------------------------------------------------------

_correlation_id: threading.local = threading.local()


def get_correlation_id() -> str:
    """Return the current correlation ID, generating one if none exists."""
    cid = getattr(_correlation_id, "value", None)
    if cid is None:
        cid = str(uuid.uuid4())
        _correlation_id.value = cid
    return cid


def set_correlation_id(cid: str) -> None:
    """Explicitly set the correlation ID for the current thread."""
    _correlation_id.value = cid


@contextmanager
def correlation_context(cid: Optional[str] = None) -> str:
    """Context manager that sets a correlation ID for the duration of the block.

    Returns the correlation ID in use.
    """
    previous = getattr(_correlation_id, "value", None)
    new_cid = cid or str(uuid.uuid4())
    _correlation_id.value = new_cid
    try:
        yield new_cid
    finally:
        if previous is None:
            _correlation_id.value = None  # type: ignore[attr-defined]
        else:
            _correlation_id.value = previous


def correlate(func: Callable) -> Callable:
    """Decorator: bind a fresh correlation ID to the wrapped call."""
    def wrapper(*args, **kwargs):
        with correlation_context() as cid:
            logger.info(
                "call_start",
                extra={"correlation_id": cid, "function": func.__name__},
            )
            start = time.monotonic()
            try:
                result = func(*args, **kwargs)
                elapsed = time.monotonic() - start
                logger.info(
                    "call_end",
                    extra={"correlation_id": cid, "function": func.__name__,
                           "elapsed_sec": round(elapsed, 4), "status": "success"},
                )
                return result
            except Exception as exc:
                elapsed = time.monotonic() - start
                logger.exception(
                    "call_error",
                    extra={"correlation_id": cid, "function": func.__name__,
                           "elapsed_sec": round(elapsed, 4),
                           "exception_type": type(exc).__name__,
                           "exception_message": str(exc)},
                )
                raise
    return wrapper


# ---------------------------------------------------------------------------
# Structured JSON logger setup
# ---------------------------------------------------------------------------

class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects with correlation ID."""

    def format(self, record: logging.LogRecord) -> str:
        log_data: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "correlation_id": getattr(record, "correlation_id", get_correlation_id()),
        }
        # Include any extra fields passed via logging.Logger.debug/info/etc(extra=...)
        for key, value in record.__dict__.items():
            if key not in (
                "name", "msg", "args", "created", "filename", "funcName",
                "levelname", "levelno", "lineno", "module", "msecs",
                "message", "pathname", "process", "processName",
                "relativeCreated", "thread", "threadName", "exc_info",
                "exc_text", "stack_info", "asctime",
                "correlation_id",
            ):
                log_data[key] = value
        if record.exc_info:
            log_data["exception_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            log_data["exception_message"] = str(record.exc_info[1]) if record.exc_info[1] else None
            log_data["stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(log_data, separators=(",", ":"))


def configure_structured_logging(level: int = logging.INFO) -> None:
    """Install a JSON-formatted stream handler on the root logger.

    Safe to call multiple times; removes existing handlers first to avoid
    duplicate output.
    """
    root = logging.getLogger()
    # Remove existing handlers to avoid duplicate logging
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level)


# ---------------------------------------------------------------------------
# Metrics (counters and histograms)
# ---------------------------------------------------------------------------

class _Counter:
    """Thread-safe counter metric."""

    def __init__(self, name: str, description: str = "") -> None:
        self.name = name
        self.description = description
        self._value = 0
        self._lock = threading.Lock()

    def inc(self, amount: int = 1) -> None:
        with self._lock:
            self._value += amount

    def value(self) -> int:
        with self._lock:
            return self._value

    def __repr__(self) -> str:
        return f"Counter({self.name}={self.value()})"


class _Histogram:
    """Thread-safe histogram metric with rolling window of observations."""

    def __init__(self, name: str, description: str = "", max_window: int = 1000) -> None:
        self.name = name
        self.description = description
        self._values: Deque[float] = deque(maxlen=max_window)
        self._lock = threading.Lock()

    def observe(self, value: float) -> None:
        with self._lock:
            self._values.append(value)

    def snapshot(self) -> Dict[str, float]:
        with self._lock:
            if not self._values:
                return {"count": 0, "sum": 0.0, "avg": 0.0, "min": 0.0, "max": 0.0}
            vals = list(self._values)
            return {
                "count": len(vals),
                "sum": sum(vals),
                "avg": sum(vals) / len(vals),
                "min": min(vals),
                "max": max(vals),
            }

    def __repr__(self) -> str:
        return f"Histogram({self.name}={self.snapshot()})"


class MetricsRegistry:
    """Thread-safe registry of counters and histograms."""

    def __init__(self) -> None:
        self._counters: Dict[str, _Counter] = {}
        self._histograms: Dict[str, _Histogram] = {}
        self._lock = threading.Lock()

    def counter(self, name: str, description: str = "") -> _Counter:
        with self._lock:
            if name not in self._counters:
                self._counters[name] = _Counter(name, description)
            return self._counters[name]

    def histogram(self, name: str, description: str = "") -> _Histogram:
        with self._lock:
            if name not in self._histograms:
                self._histograms[name] = _Histogram(name, description)
            return self._histograms[name]

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "counters": {name: c.value() for name, c in self._counters.items()},
                "histograms": {name: h.snapshot() for name, h in self._histograms.items()},
            }


# Global metrics registry instance.
metrics = MetricsRegistry()

# Pre-registered metrics for Pass 2 Tier A2.
METRIC_LLM_LATENCY = "llm_call_latency_sec"
METRIC_LLM_CALLS = "llm_calls_total"
METRIC_LLM_ERRORS = "llm_errors_total"
METRIC_QUOTA_CONSUMPTION = "quota_consumption_rate"
METRIC_QUOTA_REMAINING = "quota_remaining_tokens"
METRIC_QUOTA_LOCKS = "quota_locks_total"
METRIC_SANDBOX_SPAWN = "sandbox_spawn_time_sec"
METRIC_SANDBOX_SPAWNS = "sandbox_spawns_total"
METRIC_WRITEBACK_SUCCESS = "writeback_success_total"
METRIC_WRITEBACK_FAILURE = "writeback_failure_total"


def record_llm_call(provider: str, model: str, latency_sec: float, success: bool) -> None:
    """Emit metrics for an LLM call."""
    metrics.histogram(METRIC_LLM_LATENCY).observe(latency_sec)
    metrics.counter(METRIC_LLM_CALLS).inc()
    tags = f'provider="{provider}" model="{model}"'
    logger.info(
        "llm_call",
        extra={
            "metric": METRIC_LLM_LATENCY,
            "value": round(latency_sec, 4),
            "provider": provider,
            "model": model,
            "success": success,
        },
    )
    if not success:
        metrics.counter(METRIC_LLM_ERRORS).inc()


def record_quota_consumption(tokens: int, provider: str, remaining: int) -> None:
    """Emit metrics for quota consumption."""
    metrics.counter(METRIC_QUOTA_CONSUMPTION).inc(tokens)
    metrics.histogram(METRIC_QUOTA_REMAINING).observe(float(remaining))
    logger.info(
        "quota_consumption",
        extra={
            "metric": METRIC_QUOTA_CONSUMPTION,
            "value": tokens,
            "provider": provider,
            "remaining": remaining,
        },
    )


def record_sandbox_spawn(latency_sec: float, success: bool) -> None:
    """Emit metrics for sandbox spawn."""
    metrics.histogram(METRIC_SANDBOX_SPAWN).observe(latency_sec)
    metrics.counter(METRIC_SANDBOX_SPAWNS).inc()
    if not success:
        metrics.counter("sandbox_spawn_failures_total").inc()
    logger.info(
        "sandbox_spawn",
        extra={
            "metric": METRIC_SANDBOX_SPAWN,
            "value": round(latency_sec, 4),
            "success": success,
        },
    )


def record_writeback(adapter: str, success: bool) -> None:
    """Emit metrics for writeback success/failure ratio."""
    if success:
        metrics.counter(METRIC_WRITEBACK_SUCCESS).inc()
    else:
        metrics.counter(METRIC_WRITEBACK_FAILURE).inc()
    logger.info(
        "writeback",
        extra={
            "adapter": adapter,
            "success": success,
            "metric": METRIC_WRITEBACK_SUCCESS if success else METRIC_WRITEBACK_FAILURE,
        },
    )


@contextmanager
def measure_latency(histogram_name: str, description: str = ""):
    """Context manager to observe elapsed time on a histogram."""
    start = time.monotonic()
    try:
        yield
    finally:
        elapsed = time.monotonic() - start
        metrics.histogram(histogram_name, description).observe(elapsed)


# ---------------------------------------------------------------------------
# Health checks
# ---------------------------------------------------------------------------

class HealthStatus:
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    DEGRADED = "degraded"


def health_redis(redis_client) -> Dict[str, Any]:
    """Check Redis connectivity by issuing a PING.

    Args:
        redis_client: A redis.Redis instance (or compatible) with a ping() method.

    Returns:
        A dict with status, latency_ms, and optional error details.
    """
    start = time.monotonic()
    try:
        redis_client.ping()
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        return {
            "component": "redis",
            "status": HealthStatus.HEALTHY,
            "latency_ms": latency_ms,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:  # noqa: BLE001 - health check must not raise
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        logger.error("Redis health check failed",
                     extra={"correlation_id": get_correlation_id(),
                            "exception_type": type(exc).__name__,
                            "exception_message": str(exc)})
        return {
            "component": "redis",
            "status": HealthStatus.UNHEALTHY,
            "latency_ms": latency_ms,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def health_openrouter(timeout_sec: float = 10.0) -> Dict[str, Any]:
    """Check OpenRouter API reachability via a lightweight GET to the models catalog.

    Args:
        timeout_sec: HTTP request timeout in seconds.

    Returns:
        A dict with status, latency_ms, and optional error details.
    """
    import urllib.request
    from urllib.error import URLError, HTTPError

    url = "https://openrouter.ai/api/v1/models"
    start = time.monotonic()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "soc-autopilot-health"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            _ = resp.read(1)  # just confirm connectivity
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        return {
            "component": "openrouter",
            "status": HealthStatus.HEALTHY,
            "latency_ms": latency_ms,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    except (URLError, HTTPError, OSError) as exc:
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        logger.error("OpenRouter health check failed",
                     extra={"correlation_id": get_correlation_id(),
                            "exception_type": type(exc).__name__,
                            "exception_message": str(exc)})
        return {
            "component": "openrouter",
            "status": HealthStatus.UNHEALTHY,
            "latency_ms": latency_ms,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def health_quota_ledger(db_path: str | os.PathLike[str]) -> Dict[str, Any]:
    """Check quota ledger DB integrity by opening and running a trivial query.

    Args:
        db_path: Path to the SQLite quota ledger database file.

    Returns:
        A dict with status and optional error details.
    """
    import sqlite3

    start = time.monotonic()
    try:
        conn = sqlite3.connect(str(db_path), timeout=5)
        try:
            cur = conn.execute("SELECT 1")
            cur.fetchone()
        finally:
            conn.close()
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        return {
            "component": "quota_ledger",
            "status": HealthStatus.HEALTHY,
            "latency_ms": latency_ms,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    except sqlite3.Error as exc:
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        logger.error("Quota ledger health check failed",
                     extra={"correlation_id": get_correlation_id(),
                            "exception_type": type(exc).__name__,
                            "exception_message": str(exc)})
        return {
            "component": "quota_ledger",
            "status": HealthStatus.UNHEALTHY,
            "latency_ms": latency_ms,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def health_budget_broker(socket_path: str | os.PathLike[str]) -> Dict[str, Any]:
    """Check budget broker socket liveness by attempting a socket connect.

    Args:
        socket_path: Path to the Unix domain socket.

    Returns:
        A dict with status and optional error details.
    """
    import socket as _socket
    import stat

    start = time.monotonic()
    try:
        path = str(socket_path)
        if not os.path.exists(path):
            return {
                "component": "budget_broker",
                "status": HealthStatus.UNHEALTHY,
                "error": "socket path does not exist",
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
        st = os.stat(path)
        if not stat.S_ISSOCK(st.st_mode):
            return {
                "component": "budget_broker",
                "status": HealthStatus.UNHEALTHY,
                "error": "path is not a Unix domain socket",
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
        sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
        sock.settimeout(5.0)
        try:
            sock.connect(path)
        finally:
            sock.close()
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        return {
            "component": "budget_broker",
            "status": HealthStatus.HEALTHY,
            "latency_ms": latency_ms,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    except (OSError, _socket.error) as exc:
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        logger.error("Budget broker health check failed",
                     extra={"correlation_id": get_correlation_id(),
                            "exception_type": type(exc).__name__,
                            "exception_message": str(exc)})
        return {
            "component": "budget_broker",
            "status": HealthStatus.UNHEALTHY,
            "latency_ms": latency_ms,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def run_all_health_checks(
    redis_client=None,
    quota_db_path: str | os.PathLike[str] | None = None,
    budget_socket_path: str | os.PathLike[str] | None = None,
    check_openrouter: bool = True,
    check_gemini: bool = True,
) -> Dict[str, Any]:
    """Run all configured health checks and return an aggregated report.

    Returns:
        A dict with overall status and per-component results.
    """
    results: list[Dict[str, Any]] = []

    if redis_client is not None:
        results.append(health_redis(redis_client))

    if check_openrouter:
        results.append(health_openrouter())

    if quota_db_path is not None:
        results.append(health_quota_ledger(quota_db_path))

    if budget_socket_path is not None:
        results.append(health_budget_broker(budget_socket_path))

    if check_gemini:
        try:
            from engine.consensus_gate import health_gemini
            results.append(health_gemini())
        except Exception:
            results.append({
                "component": "gemini",
                "status": HealthStatus.UNHEALTHY,
                "latency_ms": 0,
                "error_type": "check_failed",
                "error_message": "Gemini health check failed",
                "checked_at": datetime.now(timezone.utc).isoformat(),
            })

    overall = HealthStatus.HEALTHY
    for r in results:
        if r.get("status") == HealthStatus.UNHEALTHY:
            overall = HealthStatus.UNHEALTHY
        elif r.get("status") == HealthStatus.DEGRADED and overall == HealthStatus.HEALTHY:
            overall = HealthStatus.DEGRADED

    return {
        "status": overall,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "components": results,
    }
