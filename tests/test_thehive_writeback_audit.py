import json
import pytest
import argparse
from unittest.mock import patch, MagicMock
from pathlib import Path
from datetime import datetime, timezone, timedelta

from engine.writeback.thehive import TheHiveWritebackAdapter
from engine.writeback.authorization import create_authorization, Authorization


def _make_args(**kwargs):
    """Helper to create argparse.Namespace with defaults."""
    defaults = {
        "case_data": json.dumps({"title": "Test", "description": "Desc"}),
        "api_key": "test-key",
        "url": "https://thehive.example.com",
        "mode": "draft",
        "authorization_token": None,
        "log_path": None,
    }
    defaults.update(kwargs)
    return argparse.Namespace(**defaults)


def _create_valid_auth_token(parameters: dict, action: str = "ENRICH", target: str = "thehive", ttl_minutes: int = 5) -> str:
    """Create a valid JSON authorization token string."""
    auth = create_authorization(
        decision_id="dec-123",
        incident_id="inc-456",
        action=action,
        target=target,
        parameters=parameters,
        ttl_minutes=ttl_minutes,
    )
    return json.dumps(auth.model_dump())


class TestTheHiveWritebackAudit:
    """Regression tests for TheHive writeback hardening."""

    def test_draft_mode_never_calls_http(self):
        """Draft mode must not make any HTTP call."""
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="draft")
        with patch.object(adapter, "call_thehive_api") as mock_api:
            result = adapter.main(args)
            assert result == 0
            mock_api.assert_not_called()

    def test_draft_mode_does_not_log_success(self):
        """Draft mode must not log a SUCCESS entry."""
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="draft", log_path="/tmp/test_draft.log")
        with patch.object(adapter, "log_handoff") as mock_log:
            result = adapter.main(args)
            assert result == 0
            mock_log.assert_not_called()

    def test_live_missing_token_fails_closed(self):
        """Live mode without authorization token returns exit code 1."""
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="live", authorization_token=None)
        result = adapter.main(args)
        assert result == 1

    def test_live_malformed_token_fails_closed(self):
        """Live mode with malformed token returns exit code 1."""
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="live", authorization_token="not-json")
        result = adapter.main(args)
        assert result == 1

    def test_live_expired_auth_fails_closed(self):
        """Live mode with expired authorization returns exit code 1."""
        expired_auth = create_authorization(
            decision_id="dec-123",
            incident_id="inc-456",
            action="ENRICH",
            target="thehive",
            parameters={"key": "value"},
            ttl_minutes=-10,
        )
        token = json.dumps(expired_auth.model_dump())
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="live", authorization_token=token)
        result = adapter.main(args)
        assert result == 1

    def test_live_wrong_target_fails_closed(self):
        """Live mode with wrong target returns exit code 1."""
        token = _create_valid_auth_token(
            parameters={"key": "value"},
            target="so_cases",
        )
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="live", authorization_token=token)
        result = adapter.main(args)
        assert result == 1

    def test_live_wrong_action_fails_closed(self):
        """Live mode with disallowed action returns exit code 1."""
        token = _create_valid_auth_token(
            parameters={"key": "value"},
            action="NO_ACTION",
        )
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="live", authorization_token=token)
        result = adapter.main(args)
        assert result == 1

    def test_live_parameter_mismatch_fails_closed(self):
        """Live mode with parameter hash mismatch returns exit code 1."""
        token = _create_valid_auth_token(
            parameters={"correct": "value"},
        )
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="live", authorization_token=token)
        result = adapter.main(args)
        assert result == 1

    def test_live_success_with_valid_auth(self):
        """Live mode with valid auth returns case ID and logs SUCCESS."""
        payload = {"title": "Test", "description": "Desc"}
        token = _create_valid_auth_token(parameters=payload)
        adapter = TheHiveWritebackAdapter()
        args = _make_args(mode="live", authorization_token=token, log_path="/tmp/test_live.log")
        with patch.object(adapter, "call_thehive_api", return_value="case-789") as mock_api, \
             patch.object(adapter, "log_handoff") as mock_log:
            result = adapter.main(args)
            assert result == "case-789"
            mock_api.assert_called_once()
            mock_log.assert_called_once_with(Path("/tmp/test_live.log"), "case-789", "live")
