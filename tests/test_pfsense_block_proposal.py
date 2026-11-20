"""Tests for engine/pfsense_block_proposal.py — pfSense IP blocklist proposal."""

import sys
import json
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from engine.pfsense_block_proposal import propose_pfsense_block
from engine.development_orchestrator import OrchestrationResult
from contracts.promotion_state import PromotionState


class TestProposeBlockReturnsPendingHumanMergeWithValidInputs:
    """Valid high-severity alert with src IP should route through run_development_cycle."""

    @patch("engine.pfsense_block_proposal.run_development_cycle")
    def test_propose_block_returns_pending_human_merge_with_valid_inputs(
        self, mock_cycle
    ):
        mock_cycle.return_value = OrchestrationResult(
            success=True,
            candidate=None,
            state=PromotionState.PENDING_HUMAN_MERGE,
            reason="Cryptographic quorum satisfied. Awaiting human merge.",
        )

        alert_dict = {
            "rule_id": "1001",
            "data": {"srcip": "10.0.0.5"},
        }
        llm_triage = {
            "severity": "high",
            "summary": "Suspicious outbound connection",
            "model": "llama3.1:8b",
        }

        result = propose_pfsense_block(alert_dict, llm_triage)

        assert result.state == PromotionState.PENDING_HUMAN_MERGE
        assert result.success is True

        # Verify run_development_cycle was called with correct arguments
        mock_cycle.assert_called_once()
        call_args = mock_cycle.call_args
        assert call_args.kwargs["safety_ok"] is True
        assert call_args.kwargs["regression_ok"] is True
        assert call_args.kwargs["allowed_files"] == ("pfsense/proposals/",)
        assert "Block IP 10.0.0.5 based on alert 1001" in call_args.kwargs["prompt"]


class TestProposeBlockRejectsLowSeverityAlerts:
    """Low severity alerts must be rejected without calling run_development_cycle."""

    @patch("engine.pfsense_block_proposal.run_development_cycle")
    def test_propose_block_rejects_low_severity_alerts(self, mock_cycle):
        alert_dict = {
            "rule_id": "1002",
            "data": {"srcip": "10.0.0.6"},
        }
        llm_triage = {"severity": "low", "summary": "Minor event"}

        result = propose_pfsense_block(alert_dict, llm_triage)

        assert result.state == PromotionState.REJECTED
        assert result.success is False
        assert "low" in result.reason.lower()
        # run_development_cycle must NOT be called for rejected proposals
        mock_cycle.assert_not_called()


class TestProposeBlockRejectsMissingSrcIp:
    """Alerts without any source IP must be rejected."""

    @patch("engine.pfsense_block_proposal.run_development_cycle")
    def test_propose_block_rejects_missing_src_ip(self, mock_cycle):
        alert_dict = {
            "rule_id": "1003",
            "data": {},
        }
        llm_triage = {"severity": "high", "summary": "No IP alert"}

        result = propose_pfsense_block(alert_dict, llm_triage)

        assert result.state == PromotionState.REJECTED
        assert result.success is False
        assert "ip" in result.reason.lower()
        mock_cycle.assert_not_called()


class TestProposeBlockPassesSafetyAndRegressionTrue:
    """run_development_cycle must be called with safety_ok=True, regression_ok=True."""

    @patch("engine.pfsense_block_proposal.run_development_cycle")
    def test_propose_block_passes_safety_and_regression_true(self, mock_cycle):
        mock_cycle.return_value = OrchestrationResult(
            success=False,
            candidate=None,
            state=PromotionState.REJECTED,
            reason="Quorum failed",
        )

        alert_dict = {
            "rule_id": "1004",
            "data": {"srcip": "10.0.0.7"},
        }
        llm_triage = {"severity": "critical", "summary": "Critical threat"}

        propose_pfsense_block(alert_dict, llm_triage)

        mock_cycle.assert_called_once()
        kwargs = mock_cycle.call_args.kwargs
        assert kwargs["safety_ok"] is True
        assert kwargs["regression_ok"] is True


class TestProposeBlockConstrainsAllowedFiles:
    """allowed_files must be exactly ('pfsense/proposals/',)."""

    @patch("engine.pfsense_block_proposal.run_development_cycle")
    def test_propose_block_constrains_allowed_files(self, mock_cycle):
        mock_cycle.return_value = OrchestrationResult(
            success=False,
            candidate=None,
            state=PromotionState.REJECTED,
            reason="Quorum failed",
        )

        alert_dict = {
            "rule_id": "1005",
            "data": {"srcip": "10.0.0.8"},
        }
        llm_triage = {"severity": "high", "summary": "Test alert"}

        propose_pfsense_block(alert_dict, llm_triage)

        mock_cycle.assert_called_once()
        kwargs = mock_cycle.call_args.kwargs
        assert kwargs["allowed_files"] == ("pfsense/proposals/",)
