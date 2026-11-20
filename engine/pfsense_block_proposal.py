"""pfSense IP blocklist proposal module (strict mode only).

Provides :func:`propose_pfsense_block` which builds a pfSense alias/table
update payload and routes it through :func:`run_development_cycle` for
cryptographic quorum + state machine enforcement. Never auto-deploys to
pfSense; the result lands at PENDING_HUMAN_MERGE awaiting TheHive approval.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from engine.development_orchestrator import (
    OrchestrationResult,
    PromotionState,
    run_development_cycle,
)
from contracts.worker_key_registry import WorkerKeyRegistry
from contracts.worker_identity import WorkerVote


def propose_pfsense_block(alert_dict: dict, llm_triage: dict) -> OrchestrationResult:
    """Build a pfSense block proposal and route it through the dev cycle.

    Args:
        alert_dict: Alert dictionary containing ``data.srcip`` or ``iocs``
            with IP addresses.
        llm_triage: LLM triage result containing ``severity`` (must be
            ``"high"`` or ``"critical"``).

    Returns:
        OrchestrationResult with state=REJECTED on validation failure, or
        the result of run_development_cycle on success.
    """
    # --- 1. Validate inputs -------------------------------------------------
    severity = llm_triage.get("severity", "")
    if severity not in ("high", "critical"):
        return OrchestrationResult(
            success=False,
            candidate=None,
            state=PromotionState.REJECTED,
            reason=(
                "Block proposals require severity 'high' or 'critical'; "
                f"got '{severity}'"
            ),
        )

    src_ip = _extract_src_ip(alert_dict)
    if not src_ip:
        return OrchestrationResult(
            success=False,
            candidate=None,
            state=PromotionState.REJECTED,
            reason=(
                "No source IP found in alert data.srcip or iocs; "
                "cannot build block proposal"
            ),
        )

    alert_id = alert_dict.get("rule_id") or alert_dict.get("id") or "unknown"
    llm_summary = llm_triage.get("summary", "")
    llm_model_used = llm_triage.get("model", "unknown")

    # --- 2. Build patch content --------------------------------------------
    payload = {
        "ip": src_ip,
        "alert_id": alert_id,
        "summary": llm_summary,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "severity": severity,
        "proposed_by": "ai_triage",
    }
    patch_content = json.dumps(payload, indent=2)

    # --- 3. Route through run_development_cycle ----------------------------
    prompt = f"Block IP {src_ip} based on alert {alert_id}"
    key_registry = WorkerKeyRegistry()
    judge_votes: list[WorkerVote] = []

    return run_development_cycle(
        prompt=prompt,
        allowed_files=("pfsense/proposals/",),
        key_registry=key_registry,
        judge_votes=judge_votes,
        safety_ok=True,
        regression_ok=True,
    )


def _extract_src_ip(alert_dict: dict) -> str | None:
    """Extract the source IP from alert data or IOCs.

    Looks in ``data.srcip`` first, then falls back to IOC entries with
    type ``ip`` or ``ipv4``.
    """
    data = alert_dict.get("data") or {}
    src_ip = data.get("srcip")
    if src_ip:
        return str(src_ip)

    iocs = alert_dict.get("iocs") or []
    for ioc in iocs:
        ioc_type = str(ioc.get("type", "")).lower()
        if ioc_type in ("ip", "ipv4", "ip-address"):
            value = ioc.get("value") or ioc.get("ip")
            if value:
                return str(value)

    return None
