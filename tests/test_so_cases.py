"""Integration tests for so_cases.py ESCALATE path.

Uses the real Authorization contract via create_authorization() so the
authorization gate (action/target/incident/param-hash/expiry) is genuinely
exercised. Patches module-level requests.post because that is what
SOCasesWriteback.execute actually calls.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.writeback.authorization import create_authorization  # noqa: E402
from engine.writeback.so_cases import SOCasesWriteback, WritebackFailure  # noqa: E402

PARAMS = {"title": "Test incident"}
API_ENV = {"SOC_API_URL": "https://soc.example.com/api", "SOC_API_KEY": "test-key-123"}


def _auth(incident_id="INC-001", action="ESCALATE"):
    return create_authorization(
        decision_id="DEC-001", incident_id=incident_id,
        action=action, target="so_cases", parameters=PARAMS,
        human_verified=True,
    )


def _incident(incident_id="INC-001"):
    return SimpleNamespace(incident_id=incident_id)


def _ok_response():
    r = MagicMock()
    r.status_code = 200
    r.json.return_value = {"id": "case-12345"}
    r.raise_for_status.return_value = None
    return r


class TestSoCasesEscalatePath:
    def test_escalate_with_mocked_api_success(self):
        with patch.dict("os.environ", API_ENV), \
             patch("requests.post", return_value=_ok_response()):
            result = SOCasesWriteback().execute(_auth(), _incident(), PARAMS)
        assert "case-12345" in result
        assert "ESCALATE" in result

    def test_escalate_with_mocked_api_failure(self):
        with patch.dict("os.environ", API_ENV), \
             patch("requests.post", side_effect=ConnectionError("API unreachable")):
            result = SOCasesWriteback().execute(_auth(), _incident(), PARAMS)
        assert "FAILED" in result
        assert "API unavailable" in result

    def test_escalate_without_api_config_raises(self):
        with patch.dict("os.environ", {"SOC_API_URL": "", "SOC_API_KEY": ""}):
            with pytest.raises(WritebackFailure):
                SOCasesWriteback().execute(_auth(), _incident(), PARAMS)

    def test_escalate_records_to_mock_db_on_success(self):
        writer = SOCasesWriteback()
        with patch.dict("os.environ", API_ENV), \
             patch("requests.post", return_value=_ok_response()):
            writer.execute(_auth(), _incident(), PARAMS)
        assert "CASE-INC-001" in writer._mock_db
        assert writer._mock_db["CASE-INC-001"]["external_case_id"] == "case-12345"
