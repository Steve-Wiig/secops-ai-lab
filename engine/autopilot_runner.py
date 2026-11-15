"""
The main entrypoint for the MVP SOC Autopilot spine.
Stitches Intake -> Dedup -> Brain -> Simulation into a single observable pipeline.
"""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Dict, List

from engine.canonical_envelope import EventEnvelope, TrustLabels
from engine.deterministic_dedup import cluster_alerts
from engine.investigation_controller import run_investigation, InvestigationState
from engine.observability import (
    configure_structured_logging,
    correlation_context,
    get_correlation_id,
    logger as obs_logger,
)

logger = logging.getLogger(__name__)

_SECTION_SEPARATOR = "=" * 65


def _compute_payload_hash(payload: Dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash of a JSON-serializable payload.

    Args:
        payload: The raw (or normalized) alert payload to hash.

    Returns:
        The hex-encoded SHA-256 digest of the canonicalized payload.
    """
    canonical_json = json.dumps(payload, sort_keys=True).encode()
    return hashlib.sha256(canonical_json).hexdigest()


def _build_envelope(raw_payload: Dict[str, Any], source: str) -> EventEnvelope:
    """Wrap a raw alert payload in a validated canonical EventEnvelope.

    Args:
        raw_payload: The untouched alert payload as received from the source system.
        source: Identifier of the originating system (e.g. "eve", "wazuh").

    Returns:
        A validated EventEnvelope with provenance hashes and trust labels attached.
    """
    payload_hash = _compute_payload_hash(raw_payload)
    return EventEnvelope(
        source=source,
        collector_version="1.0.0",
        transform_version="1.0.0",
        original_payload_hash=payload_hash,
        normalized_payload_hash=payload_hash,
        payload=raw_payload,
        trust_labels=TrustLabels(sanitized=True, untrusted_content=True),
    )


def _report_simulation_result(ctx: Any, cid: str) -> None:
    """Log the dry-run execution proposal and the deterministic policy decision.

    Args:
        ctx: The completed investigation context, expected to expose a
            non-null `simulation_result` attribute.
        cid: Correlation ID for request tracing.
    """
    simulation_result = ctx.simulation_result
    logger.info(
        "autopilot_simulation_result",
        extra={"correlation_id": cid, "action_type": simulation_result.action_type,
               "target_id": simulation_result.target_id,
               "affected_critical_services": simulation_result.affected_critical_services,
               "rollback_plan": simulation_result.rollback_plan,
               "live_mutation": simulation_result.live_mutation},
    )

    # DETERMINISTIC POLICY DECISION
    if simulation_result.affected_critical_services > 0:
        logger.info(
            "autopilot_policy_decision",
            extra={"correlation_id": cid, "decision": "REVIEW_REQUIRED",
                   "reason": "Human approval needed due to blast radius"},
        )
    else:
        logger.info(
            "autopilot_policy_decision",
            extra={"correlation_id": cid, "decision": "ALLOW",
                   "reason": "Safe to execute in future phases"},
        )


def _report_investigation_outcome(ctx: Any, cid: str) -> None:
    """Log the investigation results and resulting policy decision for a cluster.

    Args:
        ctx: The completed investigation context returned by run_investigation.
        cid: Correlation ID for request tracing.
    """
    logger.info(
        "autopilot_investigation_outcome",
        extra={"correlation_id": cid, "final_state": ctx.state.value,
               "iterations": ctx.iterations, "tool_calls": ctx.tool_calls},
    )

    if ctx.hypotheses:
        logger.info(
            "autopilot_investigation_hypothesis",
            extra={"correlation_id": cid, "hypothesis": ctx.hypotheses[-1]},
        )

    if ctx.simulation_result:
        _report_simulation_result(ctx, cid)
    elif ctx.state == InvestigationState.SAFE_STOP:
        logger.info(
            "autopilot_policy_decision",
            extra={"correlation_id": cid, "decision": "SAFE_STOP",
                   "reason": "Budget exhausted or degraded mode"},
        )
    else:
        logger.info(
            "autopilot_policy_decision",
            extra={"correlation_id": cid, "decision": "NO_ACTION_REQUIRED"},
        )


def process_raw_alert(raw_json: Dict[str, Any], source: str) -> None:
    """Run a single raw alert through the full Autopilot pipeline.

    The pipeline stages are: Intake (canonical envelope construction) ->
    Deterministic Dedup (clustering) -> Brain (investigation loop) ->
    Simulation/Policy (dry-run execution proposal and decision).

    Args:
        raw_json: The raw alert payload as received from the source system.
        source: Identifier of the originating system (e.g. "eve", "wazuh").
    """
    cid = get_correlation_id()
    logger.info(
        "autopilot_alert_received",
        extra={"correlation_id": cid, "source": source.upper()},
    )

    # 1 & 2. Hash the raw payload for provenance and build/validate the envelope.
    envelope = _build_envelope(raw_json, source)
    logger.info(
        "autopilot_envelope_validated",
        extra={"correlation_id": cid, "event_id": envelope.event_id,
               "trust_labels": envelope.trust_labels.model_dump()},
    )

    # 3. Deterministic Deduplication
    clusters: List[List[EventEnvelope]] = cluster_alerts([envelope])
    logger.info(
        "autopilot_dedup_complete",
        extra={"correlation_id": cid, "cluster_count": len(clusters)},
    )

    # 4. The Investigation Loop
    for cluster in clusters:
        logger.info(
            "autopilot_investigation_start",
            extra={"correlation_id": cid},
        )
        ctx = run_investigation(cluster)
        # 5. The Policy Boundary & Safe Execution
        _report_investigation_outcome(ctx, cid)

    logger.info(
        "autopilot_investigation_chain_complete",
        extra={"correlation_id": cid},
    )


def main() -> None:
    """Boot the SOC Autopilot MVP spine and process a couple of mock alerts."""
    cid = get_correlation_id()
    logger.info(
        "autopilot_spine_boot",
        extra={"correlation_id": cid},
    )

    # Mock Suricata EVE alert
    suricata_c2_alert = {
        "timestamp": "2026-09-08T14:32:01Z",
        "src_ip": "203.0.113.55",
        "dest_ip": "10.0.0.5",
        "rule": {"id": "2001", "msg": "ET MALWARE Known C2 Channel"},
        "action": "alert",
    }
    process_raw_alert(suricata_c2_alert, "eve")

    # Mock Wazuh alert
    wazuh_brute_force_alert = {
        "timestamp": "2026-09-08T14:35:00Z",
        "src_ip": "192.168.1.100",
        "dest_ip": "10.0.0.10",
        "rule": {"id": "5710", "msg": "sshd: Attempt to login using a non-existing user"},
        "action": "alert",
    }
    process_raw_alert(wazuh_brute_force_alert, "wazuh")


if __name__ == "__main__":
    configure_structured_logging()
    with correlation_context() as _cid:
        main()
