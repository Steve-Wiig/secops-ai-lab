"""FastAPI webhook receiver for Wazuh alerts.

Authenticates incoming webhooks (HMAC-SHA256 + source IP allowlist),
sanitizes payloads via engine/intake_wazuh.py, and enqueues alerts
to Redis Streams partitioned by severity (Appendix A schema).

Fail-closed at every boundary: auth before parsing, Redis failure -> 503.
"""
from __future__ import annotations

import hashlib
import hmac as hmac_mod
import ipaddress
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import redis
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CollectorRegistry, CONTENT_TYPE_LATEST, Counter as PromCounter, Gauge as PromGauge, generate_latest

from engine.wazuh_normalize import (
    normalize_wazuh_alert,
    wazuh_level_to_severity,
)
from engine.queue_priority import severity_to_priority
from engine.observability import (
    correlation_context,
    get_correlation_id,
    logger,
    metrics as obs_metrics,
)

app = FastAPI(title="SOC Triage Intake API")

_redis_client: redis.Redis | None = None

STREAM_PREFIX = "alerts"
MAXLEN_BY_STREAM = {
    "alerts:critical": 10000,
    "alerts:high": 20000,
    "alerts:medium": 50000,
    "alerts:low": 100000,
}

# priority -> stream name (lower priority number = higher severity)
PRIORITY_TO_STREAM: dict[int, str] = {
    1: "critical",
    2: "high",
    3: "medium",
    4: "low",
    5: "low",
}

# ---------------------------------------------------------------------------
# Prometheus exposition registry for /metrics endpoint
# ---------------------------------------------------------------------------

_prom_registry = CollectorRegistry()
_prom_cache: dict[str, Any] = {}
_counter_baseline: dict[str, float] = {}


def _get_prom_metric(name: str, mtype: str, description: str = "") -> Any:
    """Return a cached Prometheus metric, creating it on first use."""
    if name in _prom_cache:
        return _prom_cache[name]
    if mtype == "counter":
        m = PromCounter(name, description, registry=_prom_registry)
    else:
        m = PromGauge(name, description, registry=_prom_registry)
    _prom_cache[name] = m
    return m


# ---------------------------------------------------------------------------
# Config / env helpers (read at call time for testability)
# ---------------------------------------------------------------------------

def _shared_secret() -> str | None:
    return os.getenv("WAZUH_SHARED_SECRET")


def _source_cidrs() -> str:
    return os.getenv("WAZUH_SOURCE_CIDRS", "")


def _build_redis_url() -> str:
    """Build Redis URL, reusing the pattern from overnight/redis_state.py."""
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    password = os.getenv("REDIS_PASSWORD", "")
    if password and "//" in url:
        scheme, rest = url.split("//", 1)
        netloc = rest.split("/", 1)[0]
        if "@" not in netloc:
            url = f"{scheme}//:{quote(password, safe='')}@{rest}"
    return url


def get_redis_client() -> redis.Redis:
    """Return a cached Redis client (connection pattern from redis_state.py)."""
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(
            _build_redis_url(),
            decode_responses=True,
            socket_connect_timeout=2,
        )
    return _redis_client


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def severity_to_stream_name(severity: int) -> str:
    """Map numeric severity (0-5) to a Redis stream name via priority."""
    priority = severity_to_priority(severity)
    return f"{STREAM_PREFIX}:{PRIORITY_TO_STREAM[priority]}"


def compute_alert_id(agent_name: str, rule_id: str, timestamp: str, src_ip: str) -> str:
    """Deterministic alert_id = sha256(canonical), hex-truncated to 32 chars."""
    canonical = f"{agent_name or ''}|{rule_id or ''}|{timestamp or ''}|{src_ip or ''}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def client_ip(request: Request) -> str:
    """Best-effort client IP extraction (honors X-Forwarded-For)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client is not None:
        return request.client.host
    return "0.0.0.0"


def ip_allowed(ip_str: str) -> bool:
    """Check IP against WAZUH_SOURCE_CIDRS allowlist. Fail-closed when empty."""
    cidrs = _source_cidrs()
    if not cidrs:
        return False
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for cidr in cidrs.split(","):
        cidr = cidr.strip()
        if not cidr:
            continue
        try:
            if ip in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def compute_hmac(body: bytes) -> str:
    """HMAC-SHA256 over raw body using WAZUH_SHARED_SECRET."""
    secret = _shared_secret()
    if secret is None:
        return ""
    return hmac_mod.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------
# Auth middleware — runs BEFORE any payload parsing
# ---------------------------------------------------------------------------

@app.middleware("http")
async def webhook_auth(request: Request, call_next):
    # Health endpoints bypass auth entirely.
    if request.url.path in ("/health/live", "/health/ready", "/metrics"):
        return await call_next(request)

    # Fail-closed: shared secret must be configured.
    if _shared_secret() is None:
        return JSONResponse(status_code=503, content={"error": "intake_unavailable"})

    # Source IP allowlist (CIDR match).
    if not ip_allowed(client_ip(request)):
        return JSONResponse(status_code=403, content={"error": "forbidden"})

    # Read RAW body before any JSON parsing (required for HMAC verification).
    body = await request.body()

    # HMAC-SHA256: X-Wazuh-Signature: sha256=<hex>
    signature = request.headers.get("x-wazuh-signature", "")
    if not signature.startswith("sha256="):
        return JSONResponse(status_code=401, content={"error": "unauthorized"})
    provided = signature[len("sha256="):]
    expected = compute_hmac(body)
    if not hmac_mod.compare_digest(provided, expected):
        return JSONResponse(status_code=401, content={"error": "unauthorized"})

    return await call_next(request)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/health/live")
async def health_live() -> dict[str, str]:
    """Liveness probe — process alive, no dependency checks."""
    return {"status": "alive"}


@app.get("/health/ready")
async def health_ready() -> Any:
    """Readiness probe — Redis PING only; 503 when unreachable."""
    try:
        client = get_redis_client()
        client.ping()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    return {"status": "ready"}


@app.get("/metrics")
async def metrics_endpoint() -> Response:
    """Expose all observability metrics in Prometheus exposition format.

    Returns plain text with content-type `text/plain; version=0.0.4; charset=utf-8`.
    No authentication required (internal VLAN scrape, per design doc §5.2).
    """
    try:
        snap = obs_metrics.snapshot()
    except Exception:  # fail closed
        logger.exception("metrics_snapshot_failed")
        return JSONResponse(status_code=500, content={"error": "metrics_unavailable"})

    counters = snap.get("counters", {})
    histograms = snap.get("histograms", {})

    # Update Prometheus counters from internal counter values (delta-based).
    for name, value in counters.items():
        m = _get_prom_metric(name, "counter")
        baseline = _counter_baseline.get(name, 0)
        if value >= baseline:
            m.inc(value - baseline)
        _counter_baseline[name] = value

    # Expose histogram snapshot fields as gauges.
    for name, s in histograms.items():
        for suffix, key in (
            ("count", "count"),
            ("sum", "sum"),
            ("avg", "avg"),
            ("min", "min"),
            ("max", "max"),
        ):
            g = _get_prom_metric(f"{name}_{suffix}", "gauge")
            g.set(float(s.get(key, 0)))

    output = generate_latest(_prom_registry)
    return Response(content=output, media_type=CONTENT_TYPE_LATEST)


@app.post("/api/alerts")
async def receive_alert(request: Request) -> Any:
    """Receive a signed Wazuh alert and enqueue it to Redis Streams."""
    correlation_id = get_correlation_id()
    with correlation_context(correlation_id):
        # --- Parse JSON (400 on failure) ---
        try:
            body = await request.body()
            data: Any = json.loads(body)
        except (json.JSONDecodeError, ValueError, TypeError):
            logger.error("intake_invalid_json", extra={"correlation_id": correlation_id})
            obs_metrics.counter("soc_intake_alerts_rejected_total").inc()
            return JSONResponse(status_code=400, content={"error": "invalid_json"})

        if not isinstance(data, dict):
            logger.error("intake_invalid_json", extra={"correlation_id": correlation_id})
            return JSONResponse(status_code=400, content={"error": "invalid_json"})

        # --- Sanitize via engine/wazuh_normalize.py (nested-aware) ---
        sanitized_payload, err = normalize_wazuh_alert(data)
        if err or sanitized_payload is None:
            logger.error(
                "intake_sanitize_failed",
                extra={"correlation_id": correlation_id, "error": err},
            )
            obs_metrics.counter("soc_intake_alerts_rejected_total").inc()
            return JSONResponse(status_code=400, content={"error": "validation_failed"})

        # Severity is read from the canonical nested payload (rule.level).
        severity = wazuh_level_to_severity(
            sanitized_payload.get("rule", {}).get("level")
        )

        # --- Deterministic alert_id from canonical nested fields ---
        agent = sanitized_payload.get("agent") or {}
        agent_name = agent.get("name", "") if isinstance(agent, dict) else ""
        rule_id = str(sanitized_payload.get("rule", {}).get("id", ""))
        timestamp = str(sanitized_payload.get("timestamp", ""))
        src_ip = str(sanitized_payload.get("data", {}).get("srcip", ""))

        alert_id = compute_alert_id(agent_name, rule_id, timestamp, src_ip)

        # --- Route to severity stream ---
        stream_name = severity_to_stream_name(severity)
        priority = severity_to_priority(severity)

        # --- Appendix A stream payload ---
        stream_payload: dict[str, str] = {
            "alert_id": alert_id,
            "correlation_id": correlation_id,
            "raw_alert": json.dumps(data, separators=(",", ":")),
            "sanitized_payload": json.dumps(sanitized_payload, separators=(",", ":")),
            "severity": str(severity),
            "priority": str(priority),
            "src_ip": src_ip,
            "agent_name": agent_name,
            "rule_id": rule_id,
            "received_at": datetime.now(timezone.utc).isoformat(),
            "attempt": "0",
        }

        # --- XADD to Redis (503 on failure, never ack) ---
        try:
            client = get_redis_client()
            maxlen = MAXLEN_BY_STREAM[stream_name]
            client.xadd(stream_name, stream_payload, maxlen=maxlen, approximate=True)
        except Exception:
            logger.exception(
                "intake_redis_failed", extra={"correlation_id": correlation_id}
            )
            return JSONResponse(status_code=503, content={"error": "intake_unavailable"})

        logger.info(
            "intake_enqueued",
            extra={
                "correlation_id": correlation_id,
                "alert_id": alert_id,
                "stream": stream_name,
                "severity": severity,
            },
        )

        obs_metrics.counter("soc_intake_alerts_total").inc()

        return JSONResponse(
            status_code=202,
            content={
                "correlation_id": correlation_id,
                "stream": stream_name,
                "alert_id": alert_id,
            },
        )
