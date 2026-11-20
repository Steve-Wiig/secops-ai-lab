import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.inference_service import InferenceResult
from engine.soc_triage_pipeline import triage_alert


VALID_ALERT = {
    "rule": {"id": "1001", "description": "Brute force attempt"},
    "timestamp": "2026-11-20T10:00:00Z",
    "agent": {"name": "agent-01"},
    "data": {"srcip": "10.0.0.1"},
}

VALID_LLM_OUTPUT = json.dumps({
    "severity": "high",
    "summary": "Brute force attempt detected",
    "recommended_action": "Block source IP",
    "iocs": ["10.0.0.1"],
})


def test_triage_creates_thehive_case_with_llm_summary():
    """Mock LLM + mock TheHive API: verifies case creation with LLM summary."""
    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=VALID_LLM_OUTPUT,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-123"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-123"
        mock_adapter.call_thehive_api.assert_called_once()
        call_args = mock_adapter.call_thehive_api.call_args
        payload = call_args[1]["payload"]
        assert "[high] Brute force attempt" in payload["title"]
        assert "Brute force attempt detected" in payload["description"]
        assert "wazuh" in payload["tags"]
        assert "auto-triage" in payload["tags"]


def test_triage_rejects_missing_alert_fields():
    """Reject alerts missing required Wazuh fields."""
    with pytest.raises(RuntimeError):
        triage_alert({})

    with pytest.raises(RuntimeError):
        triage_alert({"rule": {"id": "1"}})

    with pytest.raises(RuntimeError):
        triage_alert({
            "rule": {"id": "1", "description": "test"},
            "timestamp": "2026-11-20T10:00:00Z",
            # missing agent.name
            "data": {"srcip": "10.0.0.1"},
        })


def test_triage_fails_closed_on_invalid_llm_response():
    """Fail closed with RuntimeError('LLM_TRIAGE_PARSE_FAILED') on bad LLM output."""
    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=InferenceResult(
                   model_id="test-model",
                   model_version="v1",
                   provider_id="test-provider",
                   raw_output="not valid json at all",
                   latency_ms=100,
               )), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_create_adapter.return_value = mock_adapter

        with pytest.raises(RuntimeError, match="LLM_TRIAGE_PARSE_FAILED"):
            triage_alert(VALID_ALERT)

        # TheHive API must not be called when LLM parsing fails
        mock_adapter.call_thehive_api.assert_not_called()


def test_triage_fails_closed_on_missing_llm_keys():
    """Fail closed when LLM response is valid JSON but missing required keys."""
    incomplete_output = json.dumps({
        "severity": "high",
        "summary": "Test summary",
        # missing recommended_action and iocs
    })

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=InferenceResult(
                   model_id="test-model",
                   model_version="v1",
                   provider_id="test-provider",
                   raw_output=incomplete_output,
                   latency_ms=100,
               )), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_create_adapter.return_value = mock_adapter

        with pytest.raises(RuntimeError, match="LLM_TRIAGE_PARSE_FAILED"):
            triage_alert(VALID_ALERT)

        mock_adapter.call_thehive_api.assert_not_called()


def test_triage_includes_iocs_in_case_custom_fields():
    """Verify IOCs from LLM response are included in case customFields."""
    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=VALID_LLM_OUTPUT,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-456"
        mock_create_adapter.return_value = mock_adapter

        triage_alert(VALID_ALERT)

        call_args = mock_adapter.call_thehive_api.call_args
        payload = call_args[1]["payload"]
        custom_fields = payload["customFields"]
        assert "iocs" in custom_fields
        assert custom_fields["iocs"] == ["10.0.0.1"]
        assert custom_fields["src_ip"] == "10.0.0.1"
        assert custom_fields["agent_name"] == "agent-01"
        assert custom_fields["rule_id"] == "1001"
        assert custom_fields["llm_model_used"] == "test-model"


def test_triage_attaches_yara_observable_when_present():
    """Mock LLM returns valid yara_rule; verify create_observable called."""
    valid_yara = (
        'rule test_malware {\n'
        '  strings:\n'
        '    $a = { AA BB CC }\n'
        '  condition:\n'
        '    $a\n'
        '}'
    )
    llm_output_with_yara = json.dumps({
        "severity": "high",
        "summary": "Malware detected",
        "recommended_action": "Isolate host",
        "iocs": ["10.0.0.1"],
        "yara_rule": valid_yara,
    })

    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=llm_output_with_yara,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-yara-1"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-yara-1"
        mock_adapter.create_observable.assert_called_once_with(
            case_id="case-yara-1",
            data_type="yara",
            data=valid_yara,
        )


def test_triage_skips_yara_when_not_in_llm_response():
    """LLM omits yara_rule; create_observable NOT called, case still created."""
    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=VALID_LLM_OUTPUT,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-no-yara"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-no-yara"
        mock_adapter.call_thehive_api.assert_called_once()
        mock_adapter.create_observable.assert_not_called()


def test_triage_skips_invalid_yara_without_failing():
    """LLM returns malformed yara_rule; warning logged, create_observable NOT called."""
    invalid_yara = "not a valid yara rule"
    llm_output_with_invalid_yara = json.dumps({
        "severity": "high",
        "summary": "Malware detected",
        "recommended_action": "Isolate host",
        "iocs": ["10.0.0.1"],
        "yara_rule": invalid_yara,
    })

    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=llm_output_with_invalid_yara,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter, \
         patch("engine.soc_triage_pipeline.logger") as mock_logger:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-invalid-yara"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-invalid-yara"
        mock_adapter.call_thehive_api.assert_called_once()
        mock_adapter.create_observable.assert_not_called()
        # Warning should have been logged
        mock_logger.warning.assert_called()


def test_triage_still_fails_on_missing_required_keys():
    """Regression: yara_rule is optional; missing required LLM keys still raises."""
    incomplete_output = json.dumps({
        "severity": "high",
        "summary": "Test summary",
        # missing recommended_action and iocs
    })

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=InferenceResult(
                   model_id="test-model",
                   model_version="v1",
                   provider_id="test-provider",
                   raw_output=incomplete_output,
                   latency_ms=100,
               )), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_create_adapter.return_value = mock_adapter

        with pytest.raises(RuntimeError, match="LLM_TRIAGE_PARSE_FAILED"):
            triage_alert(VALID_ALERT)

        mock_adapter.call_thehive_api.assert_not_called()


def test_triage_attaches_wazuh_rule_observable_when_present():
    """Mock LLM returns valid wazuh_rule; verify create_observable called with dataType wazuh-rule."""
    valid_wazuh = (
        '<rule id="100201"><level>10</level>'
        '<match>new log pattern</match>'
        '<regex>failed login attempt</regex>'
        '</rule>'
    )
    llm_output_with_wazuh = json.dumps({
        "severity": "high",
        "summary": "New log pattern detected",
        "recommended_action": "Investigate source",
        "iocs": ["10.0.0.1"],
        "wazuh_rule": valid_wazuh,
    })

    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=llm_output_with_wazuh,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-wazuh-1"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-wazuh-1"
        mock_adapter.create_observable.assert_called_once_with(
            case_id="case-wazuh-1",
            data_type="wazuh-rule",
            data=valid_wazuh,
        )


def test_triage_skips_wazuh_rule_when_not_in_llm_response():
    """LLM omits wazuh_rule; create_observable NOT called, case still created."""
    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=VALID_LLM_OUTPUT,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-no-wazuh"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-no-wazuh"
        mock_adapter.call_thehive_api.assert_called_once()
        mock_adapter.create_observable.assert_not_called()


def test_triage_skips_invalid_wazuh_rule_without_failing():
    """LLM returns malformed wazuh_rule; warning logged, no observable attached, case still created."""
    invalid_wazuh = "<rule><broken></rule>"
    llm_output_with_invalid_wazuh = json.dumps({
        "severity": "high",
        "summary": "New log pattern detected",
        "recommended_action": "Investigate source",
        "iocs": ["10.0.0.1"],
        "wazuh_rule": invalid_wazuh,
    })

    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=llm_output_with_invalid_wazuh,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter, \
         patch("engine.soc_triage_pipeline.logger") as mock_logger:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-invalid-wazuh"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-invalid-wazuh"
        mock_adapter.call_thehive_api.assert_called_once()
        mock_adapter.create_observable.assert_not_called()
        mock_logger.warning.assert_called()


def test_triage_attaches_both_yara_and_wazuh_when_both_present():
    """Both yara_rule and wazuh_rule present; both observables created independently."""
    valid_yara = (
        'rule test_malware {\n'
        '  strings:\n'
        '    $a = { AA BB CC }\n'
        '  condition:\n'
        '    $a\n'
        '}'
    )
    valid_wazuh = (
        '<rule id="100201"><level>10</level>'
        '<match>new log pattern</match>'
        '</rule>'
    )
    llm_output_both = json.dumps({
        "severity": "high",
        "summary": "Malware and new log pattern",
        "recommended_action": "Investigate source",
        "iocs": ["10.0.0.1"],
        "yara_rule": valid_yara,
        "wazuh_rule": valid_wazuh,
    })

    mock_llm_result = InferenceResult(
        model_id="test-model",
        model_version="v1",
        provider_id="test-provider",
        raw_output=llm_output_both,
        latency_ms=100,
    )

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=mock_llm_result), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_adapter.call_thehive_api.return_value = "case-both"
        mock_create_adapter.return_value = mock_adapter

        case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-both"
        assert mock_adapter.create_observable.call_count == 2
        mock_adapter.create_observable.assert_any_call(
            case_id="case-both",
            data_type="yara",
            data=valid_yara,
        )
        mock_adapter.create_observable.assert_any_call(
            case_id="case-both",
            data_type="wazuh-rule",
            data=valid_wazuh,
        )


def test_triage_still_fails_on_missing_required_keys_with_wazuh_present():
    """Regression: wazuh addition did not weaken fail-closed contract."""
    incomplete_output = json.dumps({
        "severity": "high",
        "summary": "Test summary",
        # missing recommended_action and iocs
        "wazuh_rule": '<rule id="100201" level="10"><match>x</match></rule>',
    })

    with patch("engine.soc_triage_pipeline.InferenceService.generate",
               return_value=InferenceResult(
                   model_id="test-model",
                   model_version="v1",
                   provider_id="test-provider",
                   raw_output=incomplete_output,
                   latency_ms=100,
               )), \
         patch("engine.soc_triage_pipeline.create_adapter") as mock_create_adapter:
        mock_adapter = MagicMock()
        mock_create_adapter.return_value = mock_adapter

        with pytest.raises(RuntimeError, match="LLM_TRIAGE_PARSE_FAILED"):
            triage_alert(VALID_ALERT)

        mock_adapter.call_thehive_api.assert_not_called()