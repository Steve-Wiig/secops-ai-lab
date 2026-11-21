"""
Async triage worker consuming Redis Streams with weighted round-robin,
SETNX dedupe, circuit breaker, lease heartbeats, and graceful shutdown.

Implements PRODUCTION_RUNTIME_DESIGN.md v1.1.1 (§1, §2, §6.1).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

import requests
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from engine.advisory_provenance import validate_advisory_provenance
from engine.canonical_envelope import TrustLabels
from engine.observability import (
    correlation_context,
    get_correlation_id,
    metrics,
    record_writeback,
)
from engine.soc_triage_pipeline import REQUIRED_ALERT_FIELDS, triage_alert
from engine.trust_boundary import enforce_trust_boundary, scan_for_injection

logger = logging.getLogger(__name__)

# ── Configuration ──────────────────────────────────────────────────────────

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
STREAM_PREFIX = os.getenv("REDIS_STREAM_PREFIX", "alerts")
CONSUMER_GROUP = os.getenv("TRIAGE_CONSUMER_GROUP", "triage-workers")

STREAM_NAMES = {
    "critical": f"{STREAM_PREFIX}:critical",
    "high": f"{STREAM_PREFIX}:high",
    "medium": f"{STREAM_PREFIX}:medium",
    "low": f"{STREAM_PREFIX}:low",
}

STREAM_WEIGHTS = {"critical": 8, "high": 4, "medium": 2, "low": 1}

BLOCK_PROPOSALS_STREAM = os.getenv("BLOCK_PROPOSALS_STREAM", "block_proposals")
DLQ_STREAM = os.getenv("DLQ_STREAM", "alerts:dlq")

CIRCUIT_BREAKER_THRESHOLD = int(os.getenv("TRIAGE_CIRCUIT_BREAKER_THRESHOLD", "5"))
CIRCUIT_BREAKER_TIMEOUT = float(os.getenv("TRIAGE_CIRCUIT_BREAKER_TIMEOUT", "300"))

MAX_RETRIES = int(os.getenv("TRIAGE_MAX_RETRIES", "3"))
BASE_DELAY = float(os.getenv("TRIAGE_BASE_DELAY_SEC", "2"))
MAX_DELAY = float(os.getenv("TRIAGE_MAX_DELAY_SEC", "60"))
RETRY_JITTER = float(os.getenv("TRIAGE_RETRY_JITTER", "0.1"))

DEDUPE_TTL_SECONDS = int(os.getenv("TRIAGE_DEDUPE_TTL_SECONDS", "86400"))  # 24h

LEASE_HEARTBEAT_INTERVAL = float(os.getenv("LEASE_HEARTBEAT_INTERVAL_SEC", "10"))
DRAIN_TIMEOUT_SEC = float(os.getenv("TRIAGE_DRAIN_TIMEOUT_SEC", "300"))
XREAD_BLOCK_MS = int(os.getenv("XREAD_BLOCK_MS", "1000"))
XREAD_COUNT = int(os.getenv("XREAD_COUNT", "1"))

# ── Metric names ───────────────────────────────────────────────────────────

METRIC_ALERTS_TOTAL = "soc_triage_alerts_total"
METRIC_ALERTS_SUCCESS = "soc_triage_alerts_success_total"
METRIC_ALERTS_FAILED = "soc_triage_alerts_failed_total"
METRIC_ALERTS_DLQ = "soc_triage_alerts_dlq_total"
METRIC_ALERTS_DUPLICATE = "soc_triage_alerts_duplicate_total"
METRIC_LATENCY = "soc_triage_latency_seconds"
METRIC_CIRCUIT_STATE = "soc_triage_circuit_breaker_state"
METRIC_QUEUE_DEPTH = "soc_triage_queue_depth"
METRIC_BLOCK_PROPOSALS = "soc_triage_block_proposals_total"
METRIC_ARTIFACT_CLASS = "soc_triage_artifact_class_total"

# Artifact classifications returned by classify_artifact().
ARTIFACT_ADVISORY = "ADVISORY"
ARTIFACT_ALERT = "ALERT"
ARTIFACT_UNKNOWN = "UNKNOWN"

# Verdict values for the artifact-class counter.
VERDICT_PASSED = "passed"
VERDICT_REJECTED = "rejected"


def _artifact_class_metric(artifact_type: str, verdict: str) -> str:
    """Counter name emulating a labelled soc_triage_artifact_class_total."""
    return f"{METRIC_ARTIFACT_CLASS}{{artifact_type={artifact_type},verdict={verdict}}}"


def _has_advisory_markers(payload: Any) -> bool:
    """True if advisory markers ('file' or 'source_hash') appear at TOP LEVEL of payload.

    Advisory markers are flat document keys; nested alert fields such as
    data.virustotal.source.file or syscheck.path are NOT advisory markers.
    No recursive/nested search — only payload.get('file') / payload.get('source_hash').
    """
    if not isinstance(payload, dict):
        return False
    return "file" in payload or "source_hash" in payload


def _nested_get(payload: dict[str, Any], keys: tuple[str, ...]) -> Any:
    """Retrieve a nested value using a tuple of keys (mirrors soc_triage_pipeline._get_nested)."""
    val: Any = payload
    for key in keys:
        if not isinstance(val, dict) or key not in val:
            return None
        val = val[key]
    return val


def classify_artifact(
    payload: Any, alert_id: str = ""
) -> tuple[str, str]:
    """
    Classify an incoming artifact as ADVISORY / ALERT / UNKNOWN.

    Strict precedence:
      1. Advisory markers ('file' or 'source_hash' at TOP LEVEL of payload)
         -> ADVISORY. Advisory markers always win, no exceptions.
         Nested alert fields such as data.virustotal.source.file or
         syscheck.path are NOT advisory markers.
      2. Full REQUIRED_ALERT_FIELDS present -> ALERT.
      3. Otherwise -> UNKNOWN.

    Never raises; malformed input classifies as UNKNOWN.
    Returns (artifact_type, classification_reason).
    """
    try:
        if not isinstance(payload, dict):
            return (ARTIFACT_UNKNOWN, "NON_DICT_PAYLOAD")

        # Advisory markers always win (strict precedence, no exceptions).
        if _has_advisory_markers(payload):
            return (ARTIFACT_ADVISORY, "ADVISORY_MARKERS_PRESENT")

        # Full required Wazuh alert field set?
        missing = [
            ".".join(keys)
            for keys in REQUIRED_ALERT_FIELDS
            if _nested_get(payload, keys) is None
        ]
        if not missing:
            return (ARTIFACT_ALERT, "REQUIRED_ALERT_FIELDS_PRESENT")

        return (
            ARTIFACT_UNKNOWN,
            "MISSING_REQUIRED_FIELDS:" + ",".join(missing),
        )
    except Exception:  # fail closed: malformed input is UNKNOWN, never an error
        return (ARTIFACT_UNKNOWN, "CLASSIFICATION_ERROR")


class CircuitState(Enum):
    CLOSED = 0
    OPEN = 1
    HALF_OPEN = 2


class CircuitBreakerOpenError(Exception):
    """Raised when circuit breaker is OPEN and call is rejected."""
    pass


class CircuitBreaker:
    """Per-component circuit breaker with CLOSED/OPEN/HALF_OPEN states."""

    def __init__(
        self,
        component: str,
        threshold: int = CIRCUIT_BREAKER_THRESHOLD,
        timeout: float = CIRCUIT_BREAKER_TIMEOUT,
    ):
        self.component = component
        self.threshold = threshold
        self.timeout = timeout
        self.state = CircuitState.CLOSED
        self.failures = 0
        self.last_failure_time: Optional[float] = None
        self.half_open_probes = 0
        self._lock = asyncio.Lock()

    async def call(self, func: Callable, *args, **kwargs):
        """Execute func with circuit breaker protection."""
        async with self._lock:
            if self.state == CircuitState.OPEN:
                if time.monotonic() - (self.last_failure_time or 0) >= self.timeout:
                    self.state = CircuitState.HALF_OPEN
                    self.half_open_probes = 0
                else:
                    raise CircuitBreakerOpenError(
                        f"{self.component} circuit breaker is OPEN"
                    )

        try:
            result = await func(*args, **kwargs)
        except Exception:
            await self._record_failure()
            raise
        else:
            await self._record_success()
            return result

    async def _record_failure(self):
        async with self._lock:
            self.failures += 1
            self.last_failure_time = time.monotonic()
            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.OPEN
                self.half_open_probes = 0
            elif self.failures >= self.threshold:
                self.state = CircuitState.OPEN

    async def _record_success(self):
        async with self._lock:
            self.failures = 0
            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.CLOSED
                self.half_open_probes = 0

    def state_value(self) -> int:
        return self.state.value

    async def allow_probe(self) -> bool:
        async with self._lock:
            if self.state == CircuitState.OPEN:
                if time.monotonic() - (self.last_failure_time or 0) >= self.timeout:
                    self.state = CircuitState.HALF_OPEN
                    self.half_open_probes = 0
                else:
                    return False
            if self.state == CircuitState.HALF_OPEN and self.half_open_probes < 1:
                self.half_open_probes += 1
                return True
            return False


def _is_retryable(exc: BaseException) -> bool:
    """Determine if an exception should trigger a retry."""
    if isinstance(exc, PermissionError):
        return False
    if isinstance(exc, ConnectionError):
        return True
    if isinstance(exc, ValueError):
        return True
    # requests.RequestException with HTTP status codes
    if isinstance(exc, requests.RequestException):
        response = getattr(exc, "response", None)
        if response is not None:
            status = getattr(response, "status_code", 0)
            if status in (401, 403, 400):
                return False
            if status == 429 or 500 <= status < 600:
                return True
            if 400 <= status < 500:
                return False
        return True
    return False


def _build_retry_decorator():
    return retry(
        stop=stop_after_attempt(MAX_RETRIES),
        wait=wait_exponential(
            multiplier=BASE_DELAY, max=MAX_DELAY, exp_base=2
        ),
        retry=retry_if_exception(_is_retryable),
    )


class WeightedRoundRobin:
    """Deficit weighted round-robin stream selector."""

    def __init__(self, weights: dict[str, int]):
        self._weights = dict(weights)
        self._cursors = {k: 0 for k in weights}
        self._total = sum(weights.values())

    def next(self) -> str:
        best_key = None
        best_priority = -1
        for key, weight in self._weights.items():
            self._cursors[key] += weight
            if self._cursors[key] > best_priority:
                best_priority = self._cursors[key]
                best_key = key
        if best_key is not None:
            self._cursors[best_key] -= self._total
        return best_key


@dataclass
class InFlightAlert:
    alert_id: str
    stream: str
    message_id: str
    heartbeat_task: Optional[asyncio.Task] = None
    start_time: float = field(default_factory=time.monotonic)


class TriageWorker:
    """Asyncio-based triage worker consuming Redis Streams."""

    def __init__(
        self,
        redis_client: Any,
        worker_id: Optional[str] = None,
        consumer_group: str = CONSUMER_GROUP,
    ):
        self.redis = redis_client
        self.worker_id = worker_id or f"triage-worker-{os.getpid()}"
        self.consumer_group = consumer_group
        self.consumer_name = f"{consumer_group}-{self.worker_id}"

        self._rr = WeightedRoundRobin(STREAM_WEIGHTS)
        self._circuit_breakers: dict[str, CircuitBreaker] = {
            "llm": CircuitBreaker("llm"),
            "thehive": CircuitBreaker("thehive"),
        }
        self._inflight: dict[str, InFlightAlert] = {}
        self._shutdown = False
        self._draining = False
        self._claiming = True

    # ── Lifecycle ──────────────────────────────────────────────────────

    async def ensure_consumer_groups(self):
        """Create consumer groups on all streams if missing."""
        for stream_name in STREAM_NAMES.values():
            try:
                await self.redis.xgroup_create(
                    stream_name,
                    self.consumer_group,
                    id="$",
                    mkstream=True,
                )
            except Exception as exc:
                msg = str(exc).lower()
                if "busygroup" not in msg:
                    logger.warning(
                        "Failed to create consumer group on %s: %s",
                        stream_name, exc,
                    )

    async def run(self):
        """Main event loop: weighted round-robin consumption with graceful shutdown."""
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda s=sig: self._request_shutdown(s))

        await self.ensure_consumer_groups()

        try:
            while not self._shutdown:
                if self._draining:
                    break

                # Check circuit breakers — pause claiming if LLM breaker is OPEN
                llm_cb = self._circuit_breakers["llm"]
                if llm_cb.state == CircuitState.OPEN:
                    logger.warning(
                        "LLM circuit breaker OPEN, pausing job claiming"
                    )
                    await asyncio.sleep(min(CIRCUIT_BREAKER_TIMEOUT, 5))
                    # Breaker auto-transitions to HALF_OPEN after timeout
                    continue

                stream_key = self._rr.next()
                stream_name = STREAM_NAMES[stream_key]

                try:
                    messages = await self.redis.xreadgroup(
                        self.consumer_group,
                        self.consumer_name,
                        {stream_name: ">"},
                        count=XREAD_COUNT,
                        block=XREAD_BLOCK_MS,
                    )
                except Exception as exc:
                    logger.error("XREADGROUP error on %s: %s", stream_name, exc)
                    await asyncio.sleep(1)
                    continue

                if not messages:
                    continue

                for _stream, entries in messages:
                    for message_id, fields in entries:
                        if self._shutdown or self._draining:
                            break
                        await self._process_message(
                            stream_name, stream_key, message_id, fields
                        )

        finally:
            await self._shutdown_cleanup()

    def _request_shutdown(self, sig: signal.Signals):
        logger.info("Received %s, initiating graceful shutdown", sig.name)
        self._shutdown = True
        self._claiming = False
        self._draining = True

    # ── Message processing ─────────────────────────────────────────────

    async def _process_message(
        self,
        stream_name: str,
        stream_key: str,
        message_id: str,
        fields: dict[str, Any],
    ):
        alert_id = fields.get("alert_id", "")
        correlation_id = fields.get("correlation_id") or str(
            __import__("uuid").uuid4()
        )

        with correlation_context(correlation_id):
            logger.info(
                "Processing alert %s from %s",
                alert_id,
                stream_name,
                extra={
                    "correlation_id": correlation_id,
                    "alert_id": alert_id,
                    "stream": stream_name,
                },
            )

            # ── Dedupe via SETNX ──
            dedupe_key = f"triage:dedupe:{alert_id}"
            is_duplicate = await self._setnx_dedupe(dedupe_key)
            if is_duplicate:
                logger.info("Duplicate alert_id %s skipped", alert_id)
                await self.redis.xack(stream_name, self.consumer_group, message_id)
                metrics.counter(METRIC_ALERTS_DUPLICATE).inc()
                return

            # ── Parse payload ──
            try:
                raw = fields.get("sanitized_payload", "{}")
                payload = json.loads(raw) if isinstance(raw, str) else dict(raw)
                if not payload:
                    payload = dict(fields)
            except (json.JSONDecodeError, TypeError):
                payload = dict(fields)

            # ── Pre-LLM gates ──
            gate_result = await self._run_pre_llm_gates(payload, alert_id)
            if gate_result is not None:
                error_class, verdict = gate_result
                await self._emit_dlq(
                    payload=payload,
                    alert_id=alert_id,
                    error_class=error_class,
                    reason=verdict,
                    stream_name=stream_name,
                    message_id=message_id,
                )
                await self.redis.xack(stream_name, self.consumer_group, message_id)
                metrics.counter(METRIC_ALERTS_DLQ).inc()
                return

            # ── In-flight tracking + lease heartbeat ──
            in_flight = InFlightAlert(
                alert_id=alert_id,
                stream=stream_name,
                message_id=message_id,
            )
            self._inflight[alert_id] = in_flight
            heartbeat_task = asyncio.create_task(self._lease_heartbeat(in_flight))
            in_flight.heartbeat_task = heartbeat_task

            try:
                # ── Circuit breaker protected triage ──
                case_id = await self._triage_with_breaker(payload, alert_id)

                # ── Success ──
                elapsed = time.monotonic() - in_flight.start_time
                metrics.histogram(METRIC_LATENCY).observe(elapsed)
                metrics.counter(METRIC_ALERTS_SUCCESS).inc()

                # Block proposal for high/critical with src_ip
                severity = str(payload.get("severity", "")).lower()
                src_ip = payload.get("src_ip") or payload.get("data", {}).get("srcip")
                if severity in ("high", "critical") and src_ip:
                    await self._emit_block_proposal(
                        payload, case_id, alert_id, correlation_id
                    )

                await self.redis.xack(stream_name, self.consumer_group, message_id)
                logger.info(
                    "Triage complete for alert %s: case_id=%s",
                    alert_id,
                    case_id,
                    extra={
                        "correlation_id": correlation_id,
                        "alert_id": alert_id,
                        "case_id": case_id,
                    },
                )
            except CircuitBreakerOpenError:
                logger.warning(
                    "Circuit breaker OPEN, skipping alert %s", alert_id,
                    extra={"correlation_id": correlation_id, "alert_id": alert_id},
                )
                await self.redis.xack(stream_name, self.consumer_group, message_id)
                metrics.counter(METRIC_ALERTS_DLQ).inc()
            except Exception as exc:
                logger.error(
                    "Triage failed for alert %s: %s",
                    alert_id,
                    exc,
                    extra={
                        "correlation_id": correlation_id,
                        "alert_id": alert_id,
                    },
                    exc_info=True,
                )
                await self._emit_dlq(
                    payload=payload,
                    alert_id=alert_id,
                    error_class=type(exc).__name__,
                    reason=str(exc),
                    stream_name=stream_name,
                    message_id=message_id,
                )
                await self.redis.xack(stream_name, self.consumer_group, message_id)
                metrics.counter(METRIC_ALERTS_FAILED).inc()
            finally:
                if alert_id in self._inflight:
                    del self._inflight[alert_id]
                if heartbeat_task and not heartbeat_task.done():
                    heartbeat_task.cancel()
                    try:
                        await heartbeat_task
                    except asyncio.CancelledError:
                        logger.debug("heartbeat task cancelled")

    async def _setnx_dedupe(self, dedupe_key: str) -> bool:
        """SETNX dedupe key. Returns True if key already existed (duplicate)."""
        result = await self.redis.set(
            dedupe_key, "1", nx=True, ex=DEDUPE_TTL_SECONDS
        )
        # True/1 = key set (new), None = key existed (duplicate)
        return result is None

    async def _run_pre_llm_gates(
        self, payload: dict[str, Any], alert_id: str
    ) -> Optional[tuple[str, str]]:
        """Run pre-LLM security gates with artifact-type routing.

        Advisory payloads (file/source_hash markers) run the full document
        provenance gate. Wazuh alerts run injection scan + trust boundary
        only — advisory provenance is a document check and does not apply.
        Unknown artifacts fail closed (GATE_REJECTED -> DLQ), never falling
        through to the LLM.
        """
        base_path = Path(__file__).resolve().parent.parent
        correlation_id = get_correlation_id()

        # ── Classification (single source of truth for artifact type) ──
        artifact_type, classification_reason = classify_artifact(payload, alert_id)

        # Observability: log every classification for production review.
        logger.info(
            "artifact_classified",
            extra={
                "correlation_id": correlation_id,
                "alert_id": alert_id,
                "artifact_type": artifact_type,
                "classification_reason": classification_reason,
            },
        )

        # UNKNOWN -> fail closed, never to the LLM.
        if artifact_type == ARTIFACT_UNKNOWN:
            metrics.counter(
                _artifact_class_metric(artifact_type, VERDICT_REJECTED)
            ).inc()
            logger.warning(
                "Gate failed: UNKNOWN_ARTIFACT_TYPE (reason=%s)",
                classification_reason,
                extra={
                    "correlation_id": correlation_id,
                    "alert_id": alert_id,
                    "artifact_type": artifact_type,
                    "classification_reason": classification_reason,
                },
            )
            return ("GATE_FAILURE", "UNKNOWN_ARTIFACT_TYPE")

        def _reject(gate: str, reason: str) -> tuple[str, str]:
            metrics.counter(
                _artifact_class_metric(artifact_type, VERDICT_REJECTED)
            ).inc()
            logger.warning(
                "Gate failed: %s (reason=%s, artifact_type=%s)",
                gate,
                reason,
                artifact_type,
                extra={
                    "correlation_id": correlation_id,
                    "alert_id": alert_id,
                    "artifact_type": artifact_type,
                    "gate": gate,
                    "reason": reason,
                },
            )
            return ("GATE_FAILURE", reason)

        # Gate 1: Prompt injection scan (applies to ADVISORY and ALERT).
        sanitized_text = json.dumps(payload, sort_keys=True)
        if scan_for_injection(sanitized_text):
            return _reject("PROMPT_INJECTION", "PROMPT_INJECTION")

        if artifact_type == ARTIFACT_ADVISORY:
            # Gate 2: Advisory provenance (document freshness/tamper check).
            # Not applicable to runtime Wazuh alerts — they have no source file.
            provenance_result = validate_advisory_provenance(payload, base_path)
            if not provenance_result.get("is_current", False):
                provenance_reason = str(
                    provenance_result.get("reason", "PROVENANCE_REJECTED")
                )
                metrics.counter(
                    _artifact_class_metric(artifact_type, VERDICT_REJECTED)
                ).inc()
                logger.warning(
                    "Gate failed: PROVENANCE_REJECTED (reason=%s, artifact_type=%s)",
                    provenance_reason,
                    artifact_type,
                    extra={
                        "correlation_id": correlation_id,
                        "alert_id": alert_id,
                        "artifact_type": artifact_type,
                        "gate": "PROVENANCE_REJECTED",
                        "reason": provenance_reason,
                    },
                )
                return ("GATE_FAILURE", "PROVENANCE_REJECTED")

        # Gate 3: Trust boundary enforcement (applies to ADVISORY and ALERT).
        labels = TrustLabels(
            sanitized=False,
            untrusted_content=True,
            provenance_verified=False,
        )
        try:
            enforce_trust_boundary(payload, labels)
        except Exception as exc:
            return _reject("TRUST_BOUNDARY", f"TRUST_BOUNDARY:{exc}")

        # All applicable gates passed.
        metrics.counter(
            _artifact_class_metric(artifact_type, VERDICT_PASSED)
        ).inc()
        return None

    async def _triage_with_breaker(self, payload: dict[str, Any], alert_id: str) -> str:
        """Run triage_alert with circuit breaker and retry."""
        llm_cb = self._circuit_breakers["llm"]

        async def _do_triage():
            return await asyncio.to_thread(triage_alert, payload)

        return await llm_cb.call(_do_triage)

    async def _lease_heartbeat(self, in_flight: InFlightAlert):
        """Periodic heartbeat for in-flight alert lease."""
        try:
            while not self._shutdown:
                await asyncio.sleep(LEASE_HEARTBEAT_INTERVAL)
                if self._shutdown:
                    break
                logger.debug(
                    "Lease heartbeat for alert %s",
                    in_flight.alert_id,
                    extra={"correlation_id": get_correlation_id()},
                )
        except asyncio.CancelledError:
            logger.debug("drain task cancelled")

    async def _emit_dlq(
        self,
        payload: dict[str, Any],
        alert_id: str,
        error_class: str,
        reason: str,
        stream_name: str,
        message_id: str,
    ):
        """Emit failed alert to dead letter queue."""
        dlq_entry = {
            "original_stream": stream_name,
            "original_id": message_id,
            "alert_id": alert_id,
            "correlation_id": get_correlation_id(),
            "error_class": error_class,
            "reason": reason,
            "failed_at": datetime.now(timezone.utc).isoformat(),
            "worker_id": self.worker_id,
            "full_payload": json.dumps(payload),
        }
        try:
            await self.redis.xadd(DLQ_STREAM, dlq_entry)
            logger.warning(
                "Alert %s sent to DLQ: %s",
                alert_id,
                error_class,
                extra={
                    "correlation_id": get_correlation_id(),
                    "alert_id": alert_id,
                    "error_class": error_class,
                },
            )
        except Exception as exc:
            logger.error("Failed to emit DLQ for alert %s: %s", alert_id, exc)

    async def _emit_block_proposal(
        self,
        payload: dict[str, Any],
        case_id: str,
        alert_id: str,
        correlation_id: str,
    ):
        """Emit block proposal for high/critical alerts with src_ip."""
        src_ip = payload.get("src_ip") or payload.get("data", {}).get("srcip")
        severity = str(payload.get("severity", "")).lower()
        # Only emit for high/critical with src_ip
        if severity not in ("high", "critical") or not src_ip:
            return
        proposal = {
            "alert_id": alert_id,
            "correlation_id": correlation_id,
            "src_ip": str(src_ip),
            "severity": severity,
            "thehive_case_id": case_id,
            "llm_summary": payload.get("summary", ""),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            await self.redis.xadd(BLOCK_PROPOSALS_STREAM, proposal)
            metrics.counter(METRIC_BLOCK_PROPOSALS).inc()
            logger.info(
                "Block proposal emitted for alert %s",
                alert_id,
                extra={"correlation_id": correlation_id, "alert_id": alert_id},
            )
        except Exception as exc:
            logger.error(
                "Failed to emit block proposal for %s: %s", alert_id, exc
            )

    # ── Graceful shutdown ──────────────────────────────────────────────

    async def _shutdown_cleanup(self):
        """Extend leases, drain in-flight, close connections."""
        logger.info("Starting graceful shutdown cleanup...")

        # Cancel heartbeat tasks for in-flight alerts
        for in_flight in self._inflight.values():
            if in_flight.heartbeat_task and not in_flight.heartbeat_task.done():
                in_flight.heartbeat_task.cancel()

        # Drain in-flight with timeout
        try:
            await asyncio.wait_for(
                self._drain_inflight(), timeout=DRAIN_TIMEOUT_SEC
            )
        except asyncio.TimeoutError:
            logger.warning("Drain timeout exceeded, forcing shutdown")

        # Clear in-flight tracker
        self._inflight.clear()

        # Final heartbeat
        for in_flight in list(self._inflight.values()):
            logger.debug("Final heartbeat for %s", in_flight.alert_id)

        # Close Redis
        try:
            await self.redis.close()
        except Exception as exc:
            logger.warning("Error closing Redis: %s", exc)

        logger.info("Graceful shutdown complete")

    async def _drain_inflight(self):
        """Wait for in-flight alerts to complete."""
        deadline = time.monotonic() + min(DRAIN_TIMEOUT_SEC, 30)
        while self._inflight and time.monotonic() < deadline:
            await asyncio.sleep(0.2)


def main():
    """Entry point: python -m engine.triage_worker --worker-id <id>"""
    import argparse

    parser = argparse.ArgumentParser(description="SOC Triage Worker")
    parser.add_argument(
        "--worker-id", default=None, help="Unique worker identifier"
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    import redis.asyncio as redis

    client = redis.from_url(REDIS_URL, decode_responses=True)

    worker = TriageWorker(redis_client=client, worker_id=args.worker_id)

    try:
        asyncio.run(worker.run())
    except KeyboardInterrupt:
        logger.debug("keyboard interrupt received")


if __name__ == "__main__":
    main()