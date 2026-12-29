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
from engine.soc_triage_pipeline import REQUIRED_ALERT_FIELDS  # noqa: E402
from engine.triage_worker import classify_artifact  # noqa: E402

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


# (rule_level, expected_severity, expected_stream, expected_priority, expected_maxlen)
SEVERITY_CASES = [
    (12, 5, "alerts:critical", 1, 10000),
    (10, 4, "alerts:high", 2, 20000),
    (7, 3, "alerts:medium", 3, 50000),
    (2, 1, "alerts:low", 5, 100000),
    (0, 1, "alerts:low", 5, 100000),
]


@pytest.fixture
def mock_redis_client():
    mock = MagicMock()
    mock.ping.return_value = True
    mock.xadd.return_value = "1000-0"
    with patch("engine.intake_api.get_redis_client", return_value=mock):
        yield mock


# --- Valid request / all severity streams ---

@pytest.mark.parametrize(
    "level,expected_severity,expected_stream,expected_priority,expected_maxlen",
    SEVERITY_CASES,
)
def test_valid_signed_request_enqueues(
    mock_redis_client,
    level,
    expected_severity,
    expected_stream,
    expected_priority,
    expected_maxlen,
):
    alert = _alert_with_level(level)
    body = json.dumps(alert).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text
    data = resp.json()
    assert "correlation_id" in data
    assert data["stream"] == expected_stream
    assert "alert_id" in data
    assert len(data["alert_id"]) == 32

    mock_redis_client.xadd.assert_called_once()
    call_args = mock_redis_client.xadd.call_args
    assert call_args[0][0] == expected_stream
    payload = call_args[0][1]
    assert payload["alert_id"] == data["alert_id"]
    assert payload["correlation_id"] == data["correlation_id"]
    assert payload["severity"] == str(expected_severity)
    assert payload["priority"] == str(expected_priority)
    assert payload["attempt"] == "0"
    assert "raw_alert" in payload
    assert "sanitized_payload" in payload
    assert payload["src_ip"] == "203.0.113.42"
    assert payload["agent_name"] == "web-01"
    assert payload["rule_id"] == "1001"
    assert "received_at" in payload
    assert call_args[1]["maxlen"] == expected_maxlen


# --- New banding contract tests ---

@pytest.mark.parametrize(
    "level,stream",
    [
        (7, "alerts:medium"),
        (10, "alerts:high"),
        (12, "alerts:critical"),
        (2, "alerts:low"),
    ],
)
def test_level_routes_to_correct_stream(mock_redis_client, level, stream):
    """Wazuh level bands to the correct severity stream (not clamped to critical)."""
    alert = _alert_with_level(level)
    body = json.dumps(alert).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text

    # xadd call args: (stream_name, fields_dict)
    call_args = mock_redis_client.xadd.call_args
    assert call_args[0][0] == stream


def test_fim_level7_no_longer_critical(mock_redis_client):
    """FIM rule.level 7 -> alerts:medium (banding), NOT alerts:critical (old clamp)."""
    alert = dict(FIM_ALERT)
    body = json.dumps(alert).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text

    call_args = mock_redis_client.xadd.call_args
    assert call_args[0][0] == "alerts:medium", call_args[0][0]
    fields = call_args[0][1]
    assert fields["severity"] == "3"
    from engine.queue_priority import severity_to_priority

    assert fields["priority"] == str(severity_to_priority(3))


def test_severity_and_priority_fields_consistent(mock_redis_client):
    """XADD severity matches banding and priority matches severity_to_priority."""
    from engine.queue_priority import severity_to_priority

    expected = {
        7: (3, 3),   # level -> (severity, priority)
        10: (4, 2),
        12: (5, 1),
        2: (1, 5),
    }
    for level, (sev, prio) in expected.items():
        mock_redis_client.reset_mock()
        alert = _alert_with_level(level)
        body = json.dumps(alert).encode("utf-8")
        headers = _headers_with_sig(body)
        resp = client.post("/api/alerts", content=body, headers=headers)
        assert resp.status_code == 202, resp.text

        fields = _xadd_fields(mock_redis_client)
        assert fields["severity"] == str(sev), (level, fields)
        assert fields["priority"] == str(prio), (level, fields)
        assert fields["priority"] == str(severity_to_priority(sev))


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


# --- /metrics endpoint tests ---

def test_metrics_endpoint_returns_prometheus_format():
    """GET /metrics returns 200 with text/plain content-type and Prometheus-format body."""
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    assert "version=0.0.4" in resp.headers["content-type"]
    # Body should be valid Prometheus exposition (may be empty if no metrics registered yet)
    assert isinstance(resp.text, str)


def test_metrics_includes_all_registered_metrics():
    """All metrics from engine/observability registry appear in /metrics output."""
    # Register a known metric so the registry is non-empty
    from engine.observability import metrics as obs_metrics
    obs_metrics.counter("test_metrics_present_total").inc(7)

    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "test_metrics_present_total" in resp.text
    assert "7" in resp.text


def test_metrics_no_authentication_required():
    """GET /metrics requires no auth headers — returns 200 without any auth headers."""
    resp = client.get("/metrics")
    assert resp.status_code == 200


def test_metrics_empty_registry_returns_200():
    """GET /metrics returns 200 with empty body when registry has no metrics."""
    from engine.observability import metrics as obs_metrics
    with patch.object(obs_metrics, "snapshot", return_value={"counters": {}, "histograms": {}}):
        resp = client.get("/metrics")
    assert resp.status_code == 200


def test_metrics_updates_after_intake(mock_redis_client):
    """POST /api/alerts then GET /metrics shows incremented soc_intake_alerts_total counter."""
    from engine.observability import metrics as obs_metrics

    # Reset counter baseline for deterministic test
    obs_metrics.counter("soc_intake_alerts_total").inc(0)  # ensure registered

    body = json.dumps(BASE_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "soc_intake_alerts_total" in metrics_resp.text


# ── Fixtures: realistic nested Wazuh alert shapes ──────────────────────

NESTED_WAZUH_ALERT = {
    "id": "wazuh-alert-001",
    "rule": {
        "id": "1002",
        "description": "Repeated authentication failures",
        "level": 10,
        "groups": ["sshd", "brute_force"],
    },
    "agent": {"name": "web-01", "id": "003", "ip": "10.0.0.5"},
    "timestamp": "2026-01-15T10:30:00Z",
    "data": {"srcip": "203.0.113.42", "dstuser": "root"},
    "decoder": {"name": "sshd"},
    "manager": {"name": "manager01"},
}

FIM_ALERT = {
    "id": "wazuh-alert-fim-001",
    "rule": {"id": "550", "description": "Integrity checksum changed", "level": 7},
    "agent": {"name": "web-01", "id": "003"},
    "timestamp": "2026-01-15T10:31:00Z",
    "data": {
        "syscheck": {
            "path": "/etc/passwd",
            "event": "modified",
            "sha256_after": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        }
    },
    # No data.srcip — FIM/syscheck alerts have no source IP
}

VIRUSTOTAL_ALERT = {
    "id": "wazuh-alert-vt-001",
    "rule": {"id": "1002", "description": "VirusTotal alert", "level": 12},
    "agent": {"name": "web-01", "id": "003"},
    "timestamp": "2026-01-15T10:32:00Z",
    "data": {
        "virustotal": {
            "positives": 41,
            "source": {"file": "/tmp/suspicious.exe"},
        }
    },
}

FLAT_WAZUH_ALERT = {
    "rule_id": "1002",
    "description": "Repeated authentication failures",
    "agent": "web-01",
    "src_ip": "203.0.113.42",
    "timestamp": "2026-01-15T10:30:00Z",
}


def _xadd_fields(mock_redis_client):
    """Return the fields dict passed to the most recent xadd call."""
    assert mock_redis_client.xadd.called
    return mock_redis_client.xadd.call_args[0][1]


# ── New contract tests ─────────────────────────────────────────────────

def test_contract_normalizer_output_satisfies_pipeline_required_fields(
    mock_redis_client,
):
    """KEY TEST: POST a nested alert; sanitized_payload satisfies
    REQUIRED_ALERT_FIELDS and classify_artifact returns ALERT."""
    body = json.dumps(NESTED_WAZUH_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text

    fields = _xadd_fields(mock_redis_client)
    assert fields["alert_id"] == resp.json()["alert_id"]

    sanitized = json.loads(fields["sanitized_payload"])

    # (a) every REQUIRED_ALERT_FIELDS path resolves to a non-None value
    for keys in REQUIRED_ALERT_FIELDS:
        val: object = sanitized
        for key in keys:
            assert isinstance(val, dict) and key in val, (
                f"missing required path {'.'.join(keys)}"
            )
            val = val[key]
        assert val is not None, f"required path {'.'.join(keys)} is None"

    # (b) classify_artifact (real, unmocked) classifies as ALERT
    artifact_type, reason = classify_artifact(sanitized, fields["alert_id"])
    assert artifact_type == "ALERT", (artifact_type, reason)
    assert reason == "REQUIRED_ALERT_FIELDS_PRESENT"


def test_fim_alert_enqueues_and_classifies_alert(mock_redis_client):
    """FIM/syscheck alert without data.srcip still enqueues and classifies ALERT."""
    body = json.dumps(FIM_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text

    fields = _xadd_fields(mock_redis_client)
    sanitized = json.loads(fields["sanitized_payload"])
    assert "srcip" not in sanitized.get("data", {})

    artifact_type, reason = classify_artifact(sanitized, fields["alert_id"])
    assert artifact_type == "ALERT", (artifact_type, reason)


def test_virustotal_alert_enqueues_and_classifies_alert(mock_redis_client):
    """VirusTotal alert: nested data.virustotal.source.file is NOT an advisory marker."""
    body = json.dumps(VIRUSTOTAL_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text

    fields = _xadd_fields(mock_redis_client)
    sanitized = json.loads(fields["sanitized_payload"])
    assert sanitized["data"]["virustotal"]["source"]["file"] == "/tmp/suspicious.exe"
    assert sanitized["data"]["virustotal"]["positives"] == 41

    artifact_type, reason = classify_artifact(sanitized, fields["alert_id"])
    assert artifact_type == "ALERT", (artifact_type, reason)
    assert reason == "REQUIRED_ALERT_FIELDS_PRESENT"


def test_flat_alert_upconverts_and_enqueues(mock_redis_client):
    """Legacy flat intake shape upconverts to the same canonical nested schema."""
    body = json.dumps(FLAT_WAZUH_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 202, resp.text

    fields = _xadd_fields(mock_redis_client)
    sanitized = json.loads(fields["sanitized_payload"])
    assert sanitized["rule"]["id"] == "1002"
    assert sanitized["rule"]["description"] == "Repeated authentication failures"
    assert sanitized["agent"]["name"] == "web-01"
    assert sanitized["data"]["srcip"] == "203.0.113.42"
    assert sanitized["timestamp"] == "2026-01-15T10:30:00Z"

    artifact_type, _ = classify_artifact(sanitized, fields["alert_id"])
    assert artifact_type == "ALERT"


def test_alert_id_deterministic_across_receive_times(mock_redis_client):
    """The same alert posted twice yields the same alert_id regardless of
    intake receive time (received_at is a separate stream field)."""
    body = json.dumps(NESTED_WAZUH_ALERT).encode("utf-8")
    headers = _headers_with_sig(body)

    resp1 = client.post("/api/alerts", content=body, headers=headers)
    resp2 = client.post("/api/alerts", content=body, headers=headers)
    assert resp1.status_code == 202
    assert resp2.status_code == 202
    assert resp1.json()["alert_id"] == resp2.json()["alert_id"]
    assert len(resp1.json()["alert_id"]) == 32

    fields1 = _xadd_fields(mock_redis_client)
    # received_at differs between calls but is not part of alert_id
    assert fields1["received_at"] is not None


def test_rejected_alert_returns_400_and_does_not_enqueue(mock_redis_client):
    """An alert missing a required core field (timestamp) returns 400 and
    is never XADD'd."""
    alert = dict(NESTED_WAZUH_ALERT)
    del alert["timestamp"]
    body = json.dumps(alert).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 400, resp.text
    mock_redis_client.xadd.assert_not_called()


def test_flat_alert_without_timestamp_rejected(mock_redis_client):
    """Flat shape missing timestamp is rejected with 400, no enqueue."""
    alert = dict(FLAT_WAZUH_ALERT)
    del alert["timestamp"]
    body = json.dumps(alert).encode("utf-8")
    headers = _headers_with_sig(body)
    resp = client.post("/api/alerts", content=body, headers=headers)
    assert resp.status_code == 400, resp.text
    mock_redis_client.xadd.assert_not_called()
