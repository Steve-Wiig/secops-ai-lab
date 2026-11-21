"""SOC Block Worker — Redis Streams consumer for pfSense block proposals.

Consumes from the ``block_proposals`` stream using consumer group
``block-workers``. Each proposal is routed through
:func:`engine.pfsense_block_proposal.propose_pfsense_block` which enforces
the strict-mode cryptographic pipeline. Strict mode only — no permissive
fallback.

Sequential (non-async) processing: one proposal at a time.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import redis

from contracts.promotion_state import PromotionState
from engine.observability import correlation_context, get_correlation_id, metrics
from engine.pfsense_block_proposal import propose_pfsense_block

logger = logging.getLogger(__name__)

# ── Configuration ──────────────────────────────────────────────────────────

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
STREAM_NAME = os.getenv("BLOCK_PROPOSALS_STREAM", "block_proposals")
DLQ_STREAM = os.getenv("DLQ_STREAM", "alerts:dlq")
CONSUMER_GROUP = os.getenv("BLOCK_CONSUMER_GROUP", "block-workers")
DEDUP_TTL_SECONDS = int(os.getenv("BLOCK_DEDUPE_TTL_SECONDS", "86400"))  # 24 h
XREAD_BLOCK_MS = int(os.getenv("BLOCK_XREAD_BLOCK_MS", "1000"))
XREAD_COUNT = int(os.getenv("BLOCK_XREAD_COUNT", "1"))

# ── Metric names ───────────────────────────────────────────────────────────

METRIC_PROPOSALS_TOTAL = "soc_block_proposals_total"
METRIC_PROPOSAL_LATENCY = "soc_block_proposal_latency_seconds"
METRIC_PROPOSALS_DUPLICATE = "soc_block_proposals_duplicate_total"

# Fields required in the stream payload before invoking the pipeline
REQUIRED_FIELDS = ("alert_id", "src_ip", "severity")


class BlockWorker:
    """Sequential Redis Streams consumer for block proposals."""

    def __init__(
        self,
        redis_client: Any,
        worker_id: Optional[str] = None,
        consumer_group: str = CONSUMER_GROUP,
    ):
        self.redis = redis_client
        self.worker_id = worker_id or f"block-worker-{os.getpid()}"
        self.consumer_group = consumer_group
        self.consumer_name = f"{consumer_group}-{self.worker_id}"
        self._shutdown = False
        self._claiming = True
        self._inflight_message_id: Optional[str] = None

    # ── Lifecycle ──────────────────────────────────────────────────────

    def ensure_consumer_group(self) -> None:
        """Create the consumer group on the stream if it does not exist."""
        try:
            self.redis.xgroup_create(
                STREAM_NAME,
                self.consumer_group,
                id="$",
                mkstream=True,
            )
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def request_shutdown(self, signum: Any, frame: Any) -> None:
        """Signal handler: stop claiming new work, drain in-flight."""
        logger.info(
            "Received signal %s, initiating graceful shutdown",
            signum,
            extra={"correlation_id": get_correlation_id()},
        )
        self._shutdown = True
        self._claiming = False

    def run(self) -> None:
        """Main loop: claim one proposal at a time until shutdown."""
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, self.request_shutdown)

        self.ensure_consumer_group()

        try:
            while not self._shutdown:
                try:
                    messages = self.redis.xreadgroup(
                        self.consumer_group,
                        self.consumer_name,
                        {STREAM_NAME: ">"},
                        count=XREAD_COUNT,
                        block=XREAD_BLOCK_MS,
                    )
                except Exception as exc:  # noqa: BLE001 — fail closed
                    logger.error(
                        "XREADGROUP error: %s",
                        exc,
                        extra={"correlation_id": get_correlation_id()},
                    )
                    time.sleep(1)
                    continue

                if not messages:
                    continue

                for _stream, entries in messages:
                    if self._shutdown:
                        break
                    for message_id, fields in entries:
                        if self._shutdown:
                            break
                        self._process_message(STREAM_NAME, message_id, fields)
        finally:
            self._shutdown_cleanup()

    # ── Message processing ─────────────────────────────────────────────

    def _process_message(
        self,
        stream_name: str,
        message_id: str,
        fields: dict[str, Any],
    ) -> None:
        """Process a single block proposal message."""
        correlation_id = fields.get("correlation_id") or str(uuid.uuid4())

        with correlation_context(correlation_id):
            self._inflight_message_id = message_id
            start_time = time.monotonic()

            try:
                logger.info(
                    "Processing block proposal %s",
                    message_id,
                    extra={
                        "correlation_id": correlation_id,
                        "message_id": message_id,
                    },
                )

                # ── Dedupe via SETNX (§2.1) ──
                proposal_id = (
                    fields.get("proposal_id")
                    or fields.get("alert_id")
                    or ""
                )
                dedupe_key = f"block:dedupe:{proposal_id}"

                if self._is_duplicate(dedupe_key):
                    logger.info(
                        "Duplicate proposal_id %s skipped",
                        proposal_id,
                        extra={
                            "correlation_id": correlation_id,
                            "proposal_id": proposal_id,
                        },
                    )
                    self.redis.xack(stream_name, self.consumer_group, message_id)
                    metrics.counter(METRIC_PROPOSALS_DUPLICATE).inc()
                    return

                # ── Parse and validate payload ──
                alert_dict, llm_triage = self._build_payloads(fields)
                if alert_dict is None:
                    self._emit_dlq(
                        fields=fields,
                        message_id=message_id,
                        error_class="INVALID_PAYLOAD",
                        reason="Missing required fields: alert_id, src_ip, severity",
                        stream_name=stream_name,
                        original_id=message_id,
                    )
                    self.redis.xack(stream_name, self.consumer_group, message_id)
                    metrics.counter(METRIC_PROPOSALS_TOTAL).inc()
                    return

                # ── Strict mode: propose_pfsense_block (§3) ──
                result = propose_pfsense_block(alert_dict, llm_triage)

                elapsed = time.monotonic() - start_time
                metrics.histogram(METRIC_PROPOSAL_LATENCY).observe(elapsed)

                if result.state == PromotionState.PENDING_HUMAN_MERGE:
                    logger.info(
                        "Block proposal %s submitted: %s",
                        proposal_id,
                        result.reason,
                        extra={
                            "correlation_id": correlation_id,
                            "proposal_id": proposal_id,
                            "state": result.state.value,
                        },
                    )
                    metrics.counter(METRIC_PROPOSALS_TOTAL).inc()
                elif result.state == PromotionState.REJECTED:
                    logger.warning(
                        "Block proposal %s rejected: %s",
                        proposal_id,
                        result.reason,
                        extra={
                            "correlation_id": correlation_id,
                            "proposal_id": proposal_id,
                            "state": result.state.value,
                            "reason": result.reason,
                        },
                    )
                    metrics.counter(METRIC_PROPOSALS_TOTAL).inc()
                else:
                    logger.error(
                        "Block proposal %s unexpected state: %s",
                        proposal_id,
                        result.state,
                        extra={
                            "correlation_id": correlation_id,
                            "proposal_id": proposal_id,
                            "state": result.state.value,
                        },
                    )
                    metrics.counter(METRIC_PROPOSALS_TOTAL).inc()
                    self._emit_dlq(
                        fields=fields,
                        message_id=message_id,
                        error_class="BLOCK_PROPOSAL_FAILED",
                        reason=result.reason,
                        stream_name=stream_name,
                        original_id=message_id,
                    )

                # ── ACK regardless of outcome (§4) ──
                self.redis.xack(stream_name, self.consumer_group, message_id)

            except Exception as exc:  # noqa: BLE001 — fail closed
                elapsed = time.monotonic() - start_time
                try:
                    metrics.histogram(METRIC_PROPOSAL_LATENCY).observe(elapsed)
                except Exception as metrics_exc:
                    logger.debug("block_worker metrics histogram failed: %s", metrics_exc)
                logger.error(
                    "Block proposal %s failed: %s",
                    message_id,
                    exc,
                    extra={"correlation_id": correlation_id},
                    exc_info=True,
                )
                metrics.counter(METRIC_PROPOSALS_TOTAL).inc()
                self._emit_dlq(
                    fields=fields,
                    message_id=message_id,
                    error_class=type(exc).__name__,
                    reason=str(exc),
                    stream_name=stream_name,
                    original_id=message_id,
                )
                try:
                    self.redis.xack(stream_name, self.consumer_group, message_id)
                except Exception:
                    logger.error(
                        "Failed to XACK message %s after error",
                        message_id,
                        extra={"correlation_id": correlation_id},
                    )
            finally:
                self._inflight_message_id = None

    # ── Helpers ────────────────────────────────────────────────────────

    def _is_duplicate(self, dedupe_key: str) -> bool:
        """SETNX dedupe (§2.1). Returns True if key already existed (duplicate).

        The key is kept for its full TTL regardless of the proposal outcome.
        """
        result = self.redis.set(
            dedupe_key, "1", nx=True, ex=DEDUP_TTL_SECONDS
        )
        # True/1 = key set (new), None = key existed (duplicate)
        return result is None

    def _build_payloads(
        self, fields: dict[str, Any]
    ) -> tuple[Optional[dict], dict]:
        """Build alert_dict and llm_triage from stream fields.

        Returns (None, {}) if required fields are missing.
        """
        for field in REQUIRED_FIELDS:
            if not fields.get(field):
                return None, {}

        alert_id = fields.get("alert_id", "")
        src_ip = fields.get("src_ip", "")
        severity = fields.get("severity", "")

        alert_dict = {
            "rule_id": alert_id,
            "id": alert_id,
            "data": {"srcip": src_ip},
            "iocs": [],
            "severity": severity,
        }

        llm_triage = {
            "severity": severity,
            "summary": fields.get("llm_summary", ""),
            "model": fields.get("llm_model", "unknown"),
        }

        return alert_dict, llm_triage

    def _emit_dlq(
        self,
        fields: dict[str, Any],
        message_id: str,
        error_class: str,
        reason: str,
        stream_name: str,
        original_id: str,
    ) -> None:
        """Emit a failed message to the dead letter queue."""
        dlq_entry = {
            "original_stream": stream_name,
            "original_id": original_id,
            "error_class": error_class,
            "reason": reason,
            "failed_at": datetime.now(timezone.utc).isoformat(),
            "worker_id": self.worker_id,
            "full_payload": json.dumps(fields),
        }
        try:
            self.redis.xadd(DLQ_STREAM, dlq_entry)
            logger.warning(
                "Message %s sent to DLQ: %s",
                message_id,
                error_class,
                extra={
                    "correlation_id": get_correlation_id(),
                    "error_class": error_class,
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Failed to emit DLQ for %s: %s",
                message_id,
                exc,
                extra={"correlation_id": get_correlation_id()},
            )

    def _shutdown_cleanup(self) -> None:
        """Drain in-flight (single job) and close Redis (§2.5)."""
        logger.info("Starting graceful shutdown cleanup...")

        try:
            self.redis.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Error closing Redis: %s", exc)
        logger.info("Graceful shutdown complete")


def main() -> None:
    """Entry point: python -m engine.block_worker --worker-id <id>"""
    parser = argparse.ArgumentParser(description="SOC Block Worker")
    parser.add_argument(
        "--worker-id", default=None, help="Unique worker identifier"
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    client = redis.from_url(REDIS_URL, decode_responses=True)
    worker = BlockWorker(redis_client=client, worker_id=args.worker_id)

    try:
        worker.run()
    except KeyboardInterrupt:
        logger.debug("keyboard interrupt received")


if __name__ == "__main__":
    main()