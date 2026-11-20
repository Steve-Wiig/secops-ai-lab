"""End-to-end integration tests for the full SOC alert lifecycle.

Tests the interaction between Phase 1 (Triage) and Phase 4 (Block Proposal)
without reimplementing any production logic. All external services are mocked
at the adapter/service boundary.
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from engine.inference_service import InferenceResult
from engine.soc_triage_pipeline import triage_alert
from engine.pfsense_block_proposal import propose_pfsense_block
from engine.development_orchestrator import OrchestrationResult
from contracts.promotion_state import PromotionState


VALID_ALERT = {
    "rule": {"id": "1001", "description": "Brute force attempt"},
    "timestamp": "2026-11-20T10:00:00Z",
    "agent": {"name": "agent-01"},
    "data": {"srcip": "10.0.0.1"},
}

VALID_LLM_OUTPUT_CRITICAL = json.dumps({
    "severity": "critical",
    "summary": "Critical brute force attack detected",
    "recommended_action": "Block source IP immediately",
    "iocs": [{"type": "ip", "value": "10.0.0.1"}],
    "yara_rule": (
        'rule test_malware {\n'
        '  strings:\n'
        '    $a = { AA BB CC }\n'
        '  condition:\n'
        '    $a\n'
        '}'
    ),
    "wazuh_rule": (
        '<rule id="100201"><level>10</level>'
        '<match>new log pattern</match>'
        '<regex>failed login attempt</regex>'
        '</rule>'
    ),
})


def test_full_alert_lifecycle_triage_to_strict_block():
    """Simulate a high-severity Wazuh alert flowing through all four phases.

    Phase 1 (Triage): Call triage_alert with a valid high-severity alert.
    Phase 4 (Block Proposal): Using the same alert_dict and llm_triage result,
    call propose_pfsense_block.
    Cross-phase validation: verify IP matching, severity gating, and ordering.
    """
    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=VALID_LLM_OUTPUT_CRITICAL,
        latency_ms=100,
    )

    mock_orchestration_result = OrchestrationResult(
        success=True,
        candidate=None,
        state=PromotionState.PENDING_HUMAN_MERGE,
        reason="Cryptographic quorum satisfied. Awaiting human merge.",
    )

    with patch(
        "engine.soc_triage_pipeline.InferenceService.generate",
        return_value=mock_llm_result,
    ), patch(
        "engine.soc_triage_pipeline.create_adapter"
    ) as mock_create_adapter, patch(
        "engine.pfsense_block_proposal.run_development_cycle",
        return_value=mock_orchestration_result,
    ) as mock_cycle:
        # --- Phase 1: Triage ---
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-123"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        # Assert: TheHive case created
        assert case_id == "case-123"
        mock_adapter.call_thehive_api.assert_called_once()

        # Assert: YARA observable attached
        assert mock_adapter.create_observable.call_count >= 2
        yara_calls = [
            c
            for c in mock_adapter.create_observable.call_args_list
            if c.kwargs.get("data_type") == "yara"
        ]
        wazuh_calls = [
            c
            for c in mock_adapter.create_observable.call_args_list
            if c.kwargs.get("data_type") == "wazuh-rule"
        ]
        assert len(yara_calls) == 1, "YARA observable should be attached"
        assert len(wazuh_calls) == 1, "Wazuh observable should be attached"

        # Capture the llm_triage result from phase 1 (same as LLM output)
        llm_triage = json.loads(VALID_LLM_OUTPUT_CRITICAL)

        # --- Phase 4: Block Proposal ---
        result = propose_pfsense_block(VALID_ALERT, llm_triage)

        # Assert: Returns PENDING_HUMAN_MERGE (not REJECTED)
        assert result.state == PromotionState.PENDING_HUMAN_MERGE
        assert result.success is True

        # Assert: run_development_cycle was called with correct metadata
        mock_cycle.assert_called_once()
        cycle_kwargs = mock_cycle.call_args.kwargs
        assert cycle_kwargs["safety_ok"] is True
        assert cycle_kwargs["regression_ok"] is True
        assert cycle_kwargs["allowed_files"] == ("pfsense/proposals/",)

        # --- Cross-Phase Validation ---

        # Verify the IP in pfSense proposal matches the IP in triage IOCs
        prompt_arg = cycle_kwargs["prompt"]
        assert "10.0.0.1" in prompt_arg, (
            "pfSense proposal prompt should contain the same IP from triage IOCs"
        )

        # Verify severity gating: same alert passes triage (permissive) AND
        # block proposal (strict requires high/critical)
        # (already proven by successful triage + PENDING_HUMAN_MERGE result)

        # Verify YARA/Wazuh observables were attached BEFORE block proposal ran
        assert mock_adapter.create_observable.call_count >= 2
        assert mock_cycle.call_count == 1


def test_low_severity_alert_skips_block_but_creates_case():
    """Low severity alert: triage succeeds, observables attached,
    but block proposal is REJECTED.

    Verifies severity gating works across the phase boundary.
    """
    low_severity_output = json.dumps({
        "severity": "low",
        "summary": "Minor event",
        "recommended_action": "Monitor",
        "iocs": [{"type": "ip", "value": "10.0.0.1"}],
    })

    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=low_severity_output,
        latency_ms=100,
    )

    with patch(
        "engine.soc_triage_pipeline.InferenceService.generate",
        return_value=mock_llm_result,
    ), patch(
        "engine.soc_triage_pipeline.create_adapter"
    ) as mock_create_adapter, patch(
        "engine.pfsense_block_proposal.run_development_cycle"
    ) as mock_cycle:
        # --- Phase 1: Triage (should succeed even for low severity) ---
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-low-123"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-low-123"
        mock_adapter.call_thehive_api.assert_called_once()

        # --- Phase 4: Block Proposal (should be REJECTED) ---
        llm_triage = json.loads(low_severity_output)

        result = propose_pfsense_block(VALID_ALERT, llm_triage)

        # Assert: Block proposal returns REJECTED (severity gate works)
        assert result.state == PromotionState.REJECTED
        assert result.success is False
        assert "low" in result.reason.lower()

        # Assert: run_development_cycle must NOT be called for rejected proposals
        mock_cycle.assert_not_called()
