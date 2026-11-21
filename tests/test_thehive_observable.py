"""Tests for TheHiveWritebackAdapter.create_observable().

These tests instantiate a REAL TheHiveWritebackAdapter and mock only the HTTP
transport (requests.Session.post). The adapter object itself is never mocked --
that is exactly what hid the original AttributeError bug (a Mock auto-creates
missing methods).
"""

import importlib
import json
import os
from unittest.mock import MagicMock, patch

import pytest

# The adapter and pipeline read THEHIVE_URL / THEHIVE_API_KEY from the
# environment, so pin them before importing the pipeline module.
os.environ["THEHIVE_URL"] = "http://thehive.example.com"
os.environ["THEHIVE_API_KEY"] = "test-api-key-12345"

import engine.soc_triage_pipeline as _soc_triage_pipeline
importlib.reload(_soc_triage_pipeline)
from engine.soc_triage_pipeline import triage_alert  # noqa: E402
from engine.inference_service import InferenceResult  # noqa: E402
from engine.writeback.thehive import TheHiveWritebackAdapter  # noqa: E402
from requests.sessions import Session as RealSession  # noqa: E402

VALID_YARA = (
    "rule test_malware {\n"
    "  strings:\n"
    "    $a = { AA BB CC }\n"
    "  condition:\n"
    "    $a\n"
    "}"
)

VALID_WAZUH = (
    '<rule id="100201"><level>10</level>'
    "<match>new log pattern</match>"
    "</rule>"
)

VALID_ALERT = {
    "rule": {"id": "1001", "description": "Brute force attempt"},
    "timestamp": "2026-11-20T10:00:00Z",
    "agent": {"name": "agent-01"},
    "data": {"srcip": "10.0.0.1"},
}

LLM_WITH_YARA = json.dumps({
    "severity": "high",
    "summary": "Malware detected",
    "recommended_action": "Isolate host",
    "iocs": ["10.0.0.1"],
    "yara_rule": VALID_YARA,
})


def _make_response(status_code: int = 201, json_data=None, text: str = "{}") -> MagicMock:
    """Build a fake requests.Response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data if json_data is not None else {}
    resp.text = text
    return resp


def _adapter() -> TheHiveWritebackAdapter:
    """Real adapter backed by a real (non-patched) requests.Session."""
    return TheHiveWritebackAdapter(session=RealSession())


class TestCreateObservable:
    def test_create_observable_exists_on_real_class(self):
        """The method must be callable on the real class, not a Mock artifact."""
        assert callable(TheHiveWritebackAdapter.create_observable)
        adapter = _adapter()
        assert callable(adapter.create_observable)

    def test_create_observable_posts_to_correct_endpoint(self):
        adapter = _adapter()
        real_session = adapter._session
        with patch.object(
            real_session, "post", return_value=_make_response(201, {"id": "obs-1"})
        ) as mock_post:
            adapter.create_observable(case_id="case-1", data_type="yara", data=VALID_YARA)

        called_url = mock_post.call_args.args[0]
        assert called_url == "http://thehive.example.com/api/case/case-1/artifact"

    def test_create_observable_sends_datatype_and_data(self):
        adapter = _adapter()
        real_session = adapter._session
        with patch.object(
            real_session, "post", return_value=_make_response(201, {"id": "obs-1"})
        ) as mock_post:
            adapter.create_observable(case_id="case-1", data_type="yara", data=VALID_YARA)

        sent = mock_post.call_args.kwargs["json"]
        assert sent["caseId"] == "case-1"
        assert sent["dataType"] == "yara"
        assert sent["data"] == VALID_YARA

    def test_create_observable_returns_id_from_response(self):
        adapter = _adapter()
        real_session = adapter._session
        with patch.object(
            real_session, "post", return_value=_make_response(201, {"id": "obs-42"})
        ):
            obs_id = adapter.create_observable(case_id="case-1", data_type="yara", data=VALID_YARA)

        assert obs_id == "obs-42"

    def test_create_observable_reuses_auth_headers(self):
        adapter = _adapter()
        real_session = adapter._session
        with patch.object(
            real_session, "post", return_value=_make_response(201, {"id": "obs-1"})
        ) as mock_post:
            adapter.create_observable(case_id="case-1", data_type="yara", data=VALID_YARA)

        headers = mock_post.call_args.kwargs["headers"]
        assert headers["Authorization"] == "Bearer test-api-key-12345"
        assert headers["Content-Type"] == "application/json"

    def test_create_observable_raises_on_http_error(self):
        adapter = _adapter()
        real_session = adapter._session
        with patch.object(
            real_session, "post", return_value=_make_response(500, text="boom")
        ):
            with pytest.raises(RuntimeError, match="TheHive API error"):
                adapter.create_observable(case_id="case-1", data_type="yara", data=VALID_YARA)

    def test_create_observable_raises_on_auth_failure(self):
        adapter = _adapter()
        real_session = adapter._session
        for status in (401, 403):
            with patch.object(
                real_session, "post", return_value=_make_response(status, text="unauthorized")
            ):
                with pytest.raises(RuntimeError):
                    adapter.create_observable(case_id="case-1", data_type="yara", data=VALID_YARA)

    def test_create_observable_fails_closed_on_sanitization_rejection(self):
        adapter = _adapter()
        real_session = adapter._session
        # A live secret-like string must be rejected before any HTTP call.
        bad_data = "sk-" + "A" * 24
        with patch.object(real_session, "post") as mock_post:
            with pytest.raises(ValueError):
                adapter.create_observable(case_id="case-1", data_type="yara", data=bad_data)
        mock_post.assert_not_called()

    def test_create_observable_wazuh_rule_succeeds(self):
        adapter = _adapter()
        real_session = adapter._session
        with patch.object(
            real_session, "post", return_value=_make_response(201, {"id": "obs-wazuh"})
        ) as mock_post:
            obs_id = adapter.create_observable(
                case_id="case-1", data_type="wazuh-rule", data=VALID_WAZUH
            )

        assert obs_id == "obs-wazuh"
        sent = mock_post.call_args.kwargs["json"]
        assert sent["dataType"] == "wazuh-rule"
        assert sent["data"] == VALID_WAZUH

    def test_pipeline_call_sites_succeed_with_real_adapter(self):
        """Regression: triage_alert with a real adapter + mocked HTTP actually
        POSTs the YARA observable (Phases 2/3 now work end to end)."""
        real_session = RealSession()
        adapter = TheHiveWritebackAdapter(session=real_session)
        case_resp = _make_response(201, {"id": "case-1"})
        obs_resp = _make_response(201, {"id": "obs-1"})

        mock_llm = InferenceResult(
            model_id="test-model",
            model_version="v1",
            provider_id="test-provider",
            raw_output=LLM_WITH_YARA,
            latency_ms=100,
        )

        with patch(
            "engine.soc_triage_pipeline.InferenceService.generate",
            return_value=mock_llm,
        ), patch(
            "engine.soc_triage_pipeline.create_adapter", return_value=adapter
        ), patch.object(
            real_session, "post", side_effect=[case_resp, obs_resp]
        ) as mock_post:
            case_id = triage_alert(VALID_ALERT)

        assert case_id == "case-1"
        artifact_calls = [
            c for c in mock_post.call_args_list
            if c.args and "/artifact" in c.args[0]
        ]
        assert len(artifact_calls) == 1, "expected exactly one observable artifact POST"
        assert artifact_calls[0].args[0] == (
            "http://thehive.example.com/api/case/case-1/artifact"
        )
        sent = artifact_calls[0].kwargs["json"]
        assert sent["dataType"] == "yara"
        assert sent["data"] == VALID_YARA
