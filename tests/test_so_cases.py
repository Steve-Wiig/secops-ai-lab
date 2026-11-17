"""Integration test stub for so_cases.py ESCALATE path with mocked SOC_API_URL/SOC_API_KEY."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

# Mock requests module since it may not be installed in test environment
mock_requests = ModuleType("requests")
mock_requests.Session = type("Session", (), {"post": lambda self, *a, **k: None})
sys.modules["requests"] = mock_requests

from engine.writeback.so_cases import SOCasesWriteback, WritebackFailure  # noqa: E402


class TestSoCasesEscalatePath:
    """Integration test stub for ESCALATE path with mocked SOC_API_URL/SOC_API_KEY."""

    def test_escalate_with_mocked_api_success(self):
        """ESCALATE path succeeds when SOC API returns 200."""
        mock_response = type("MockResponse", (), {
            "status_code": 200,
            "json": lambda self: {"id": "case-12345"},
            "raise_for_status": lambda self: None,
        })()

        auth = type("Auth", (), {"action": "ESCALATE"})()
        incident = type("Incident", (), {"incident_id": "INC-001"})()

        with patch.dict(os.environ, {"SOC_API_URL": "https://soc.example.com/api", "SOC_API_KEY": "test-key-123"}):
            with patch.object(mock_requests.Session, "post", return_value=mock_response):
                writer = SOCasesWriteback()
                result = writer.execute(incident, auth, {"title": "Test incident"})
                assert "case-12345" in result
                assert "ESCALATE" in result

    def test_escalate_with_mocked_api_failure(self):
        """ESCALATE path falls back to local recording when API is unavailable."""
        mock_conn_error = type("ConnectionError", (Exception,), {})

        auth = type("Auth", (), {"action": "ESCALATE"})()
        incident = type("Incident", (), {"incident_id": "INC-002"})()

        with patch.dict(os.environ, {"SOC_API_URL": "https://soc.example.com/api", "SOC_API_KEY": "test-key-123"}):
            with patch.object(mock_requests.Session, "post", side_effect=mock_conn_error("API unreachable")):
                writer = SOCasesWriteback()
                result = writer.execute(incident, auth, {"title": "Test incident"})
                assert "INC-002" in result

    def test_escalate_without_api_config_raises(self):
        """ESCALATE path raises WritebackFailure when API not configured."""
        auth = type("Auth", (), {"action": "ESCALATE"})()
        incident = type("Incident", (), {"incident_id": "INC-003"})()

        with patch.dict(os.environ, {}, clear=True):
            writer = SOCasesWriteback()
            try:
                writer.execute(incident, auth, {"title": "Test incident"})
            except WritebackFailure:
                return
            raise AssertionError("Expected WritebackFailure when API not configured")

    def test_escalate_records_to_mock_db_on_success(self):
        """ESCALATE path records case in _mock_db on successful API call."""
        mock_response = type("MockResponse", (), {
            "status_code": 200,
            "json": lambda self: {"id": "case-999"},
            "raise_for_status": lambda self: None,
        })()

        auth = type("Auth", (), {"action": "ESCALATE"})()
        incident = type("Incident", (), {"incident_id": "INC-004"})()

        with patch.dict(os.environ, {"SOC_API_URL": "https://soc.example.com/api", "SOC_API_KEY": "test-key-123"}):
            with patch.object(mock_requests.Session, "post", return_value=mock_response):
                writer = SOCasesWriteback()
                writer.execute(incident, auth, {"title": "Test incident"})
                # Verify the case was recorded in mock_db
                assert len(writer._mock_db) > 0
