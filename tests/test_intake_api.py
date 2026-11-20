"""Tests for engine/intake_api.py — all mocked at the Redis client boundary."""
import json
import hashlib
import hmac as hmac_mod
import os
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Configure test env before importing the app module (read at call time).
os.environ.setdefault("WAZUH_SHARED_SECRET", "test-secret-key")
os.environ.setdefault("WAZUH_SOURCE_CIDRS", "127.0.0.1/32,10.0.0.0/8")

from engine.intake_api import app  # noqa: E402

client = TestClient(app)

LOCAL_IP = "127.0.0.1"


def _headers_with_sig(body: bytes, secret: str = "test-secret-key") -> dict:
    return {
        "x-wazuh-signature": "sha256=" + hmac_mod.new(
            secret.encode("utf-8"), body, hashlib.sha256
        ).hexdigest(),
        "x-forwarded-for": LOCAL_IP,
    }


BASE_ALERT = {
    "agent": {"name": "web-01"},
    "rule_id": "1001",
    "timestamp": "2025-01-15T10:30:00Z",
    "src_ip": "203.0.113.42",
    "rule": {"level": 4},
    "description": "Test alert",
}


def _alert_with_level(level: int) -> dict:
    alert = dict(BASE_ALERT)
    alert["rule"] = {"level": level}
    return alert


# (rule_level, expected_stream, expected_maxlen)
SEVERITY_CASES = [
    (5, "alerts:critical", 10000),
    (4, "alerts:high", 20000),
    (3, "alerts:medium", 50000),
    (2, "alerts:low", 100000),
    (0, "alerts:low", 100000),
]


@pytest.fixture
def mock_redis_client():
    mock = MagicMock()
    mock.ping.return_value = True
    mock.xadd.return_value = "1000-0"
    with patch("engine.intake_api.get_redis_client", return_value=mock):
        yield mock


# --- Valid request / all severity streams ---

@pytest.mark.parametrize("level,stream,maxlen", SEVERITY_CASES)
def test_valid_signed_request_enqueues(mock_redis_client, level, stream, maxlen):
    alert = _alert_with_level(level)
    body = json.dumps(alert).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text
    data = resp.json()
    assert "correlation_id" in data
    assert data["stream"] == stream
    assert "alert_id" in data
    assert len(data["alert_id"]) == 32

    mock_redis_client.xadd.assert_called_once()
    call_args = mock_redis_client.xadd.call_args
    assert call_args[0][0] == stream
    payload = call_args[0][1]
    assert payload["alert_id"] == data["alert_id"]
    assert payload["correlation_id"] == data["correlation_id"]
    assert payload["severity"] == str(level)
    assert payload["priority"] == str(
        {5: 1, 4: 2, 3: 3, 2: 4, 0: 5}[level]
    )
    assert payload["attempt"] == "0"
    assert "raw_alert" in payload
    assert "sanitized_payload" in payload
    assert payload["src_ip"] == "203.0.113.42"
    assert payload["agent_name"] == "web-01"
    assert payload["rule_id"] == "1001"
    assert "received_at" in payload
    assert call_args[1]["maxlen"] == maxlen


# --- Auth failures (no enqueue) ---

def test_missing_signature_rejected_401_no_enqueue(mock_redis_client):
    body = json.dumps(BASE_ALERT).encode("utf-8")
    headers = {"x-forwarded-for": LOCAL_IP}  # no signature header
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 401
    mock_redis_client.xadd.assert_not_called()


def test_tampered_body_rejected_401_no_enqueue(mock_redis_client):
    body = json.dumps(BASE_ALERT).encode("utf-8")
    wrong_body = b'{"tampered": true}'
    headers = _headers_with_sig(wrong_body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 401
    mock_redis_client.xadd.assert_not_called()


def test_ip_outside_allowlist_rejected_403_no_enqueue(mock_redis_client):
    body = json.dumps(BASE_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    headers["x-forwarded-for"] = "1.2.3.4"  # outside allowlist
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 403
    mock_redis_client.xadd.assert_not_called()


def test_unset_secret_fails_closed_503_no_enqueue(mock_redis_client, monkeypatch):
    monkeypatch.delenv("WAZUH_SHARED_SECRET", raising=False)
    body = json.dumps(BASE_ALERT).encode("utf-8")
    headers = _headers_with_sig(body, secret="whatever")  # secret is unset anyway
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 503
    mock_redis_client.xadd.assert_not_called()


# --- Validation failures ---

def test_malformed_json_rejected_400(mock_redis_client):
    body = b"not json{{{"
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 400
    mock_redis_client.xadd.assert_not_called()


# --- Deterministic alert_id ---

def test_deterministic_alert_id_stable_across_calls(mock_redis_client):
    body = json.dumps(BASE_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    resp1 = client.post("/api/alerts", content=body, headers=headers)
    resp2 = client.post("/api/alerts", content=body, headers=headers)
    assert resp1.status_code == 202
    assert resp2.status_code == 202
    assert resp1.json()["alert_id"] == resp2.json()["alert_id"]


# --- Health endpoints ---

def test_health_live_200_without_redis():
    resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "alive"}


def test_health_ready_503_when_redis_down():
    mock = MagicMock()
    mock.ping.side_effect = ConnectionError("redis down")
    with patch("engine.intake_api.get_redis_client", return_value=mock):
        resp = client.get("/health/ready")
    assert resp.status_code == 503


# --- Redis failure path ---

def test_redis_failure_returns_503_not_202():
    mock = MagicMock()
    mock.ping.return_value = True
    mock.xadd.side_effect = ConnectionError("redis xadd failed")
    body = json.dumps(BASE_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    with patch("engine.intake_api.get_redis_client", return_value=mock):
        resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 503
