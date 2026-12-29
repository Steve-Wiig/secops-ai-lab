"""Tests for engine/wazuh_normalize.py — real normalizer, no I/O, no mocks of the object under test."""

import copy
import uuid

import pytest

from engine.wazuh_normalize import (
    CANONICAL_ALERT_SCHEMA,
    FLAT_TO_CANONICAL,
    normalize_wazuh_alert,
    wazuh_level_to_severity,
)
from engine.soc_triage_pipeline import REQUIRED_ALERT_FIELDS


NESTED_ALERT = {
    "id": "wazuh-alert-001",
    "rule": {
        "id": "1001",
        "description": "Brute force attempt",
        "level": 10,
        "groups": ["sshd", "brute_force"],
    },
    "agent": {"name": "web-01", "id": "003", "ip": "10.0.0.5"},
    "timestamp": "2026-01-15T10:30:00Z",
    "data": {
        "srcip": "203.0.113.42",
        "dstip": "10.0.0.1",
        "srcport": "41234",
        "dstuser": "root",
        "virustotal": {"positives": 5, "source": {"file": "/tmp/suspicious.exe"}},
    },
    "location": "/var/log/secure",
    "decoder": {"name": "sshd"},
    "manager": {"name": "manager01"},
    "syscheck": {"path": "/etc/passwd", "event": "modified", "sha256_after": "abc123"},
    # Unallowlisted junk that must be dropped
    "evil": "<script>alert(1)</script>",
    "internal": {"drop": "me"},
    "agent_extra_field": "ignore",
}

FLAT_ALERT = {
    "rule_id": "1001",
    "description": "Brute force attempt",
    "agent": "web-01",
    "src_ip": "203.0.113.42",
    "dst_ip": "10.0.0.1",
    "timestamp": "2026-01-15T10:30:00Z",
}

FAKE_RECEIVE_TIME = "2026-01-15T10:30:00Z"
FAKE_UUID = str(uuid.uuid4())


# ── Schema documentation ───────────────────────────────────────────────

def test_canonical_schema_contains_all_contracted_paths():
    """CANONICAL_ALERT_SCHEMA documents every path the contract requires."""
    contracted = [
        ("rule", "id"),
        ("rule", "description"),
        ("rule", "level"),
        ("rule", "groups"),
        ("agent", "name"),
        ("agent", "id"),
        ("agent", "ip"),
        ("timestamp",),
        ("id",),
        ("data", "srcip"),
        ("data", "dstip"),
        ("data", "srcport"),
        ("data", "dstuser"),
        ("location",),
        ("decoder", "name"),
        ("manager", "name"),
        ("syscheck", "path"),
        ("syscheck", "event"),
        ("syscheck", "sha256_after"),
        ("data", "virustotal", "positives"),
        ("data", "virustotal", "source", "file"),
    ]
    for path in contracted:
        assert path in CANONICAL_ALERT_SCHEMA, f"missing schema path {path}"


# ── Nested shape retention ─────────────────────────────────────────────

def test_nested_wazuh_retains_core_fields():
    """rule.id, rule.description, timestamp, agent.name all present in output."""
    payload, err = normalize_wazuh_alert(NESTED_ALERT)
    assert err is None
    assert payload is not None
    assert payload["rule"]["id"] == "1001"
    assert payload["rule"]["description"] == "Brute force attempt"
    assert payload["rule"]["level"] == 10
    assert payload["rule"]["groups"] == ["sshd", "brute_force"]
    assert payload["agent"]["name"] == "web-01"
    assert payload["agent"]["id"] == "003"
    assert payload["agent"]["ip"] == "10.0.0.5"
    assert payload["timestamp"] == "2026-01-15T10:30:00Z"
    assert payload["id"] == "wazuh-alert-001"


@pytest.mark.parametrize(
    "name,alert",
    [
        (
            "network",
            {
                "rule": {"id": "1001", "description": "test"},
                "timestamp": "2026-01-15T10:30:00Z",
                "agent": {"name": "web-01"},
                "data": {"srcip": "203.0.113.42"},
            },
        ),
        (
            "fim",
            {
                "rule": {"id": "550", "description": "Integrity checksum changed"},
                "timestamp": "2026-01-15T10:30:00Z",
                "agent": {"name": "web-01"},
                "syscheck": {
                    "path": "/etc/passwd",
                    "event": "modified",
                    "sha256_after": "abc123",
                },
            },
        ),
        (
            "virustotal",
            {
                "rule": {"id": "1002", "description": "VirusTotal alert"},
                "timestamp": "2026-01-15T10:30:00Z",
                "agent": {"name": "web-01"},
                "data": {
                    "virustotal": {
                        "positives": 5,
                        "source": {"file": "/tmp/suspicious.exe"},
                    }
                },
            },
        ),
    ],
)
def test_nested_retains_srcip_and_fim_and_virustotal_paths(name, alert):
    """Parametrized over the three alert shapes: core + shape-specific paths."""
    payload, err = normalize_wazuh_alert(alert)
    assert err is None
    assert payload is not None
    assert payload["rule"]["id"] == alert["rule"]["id"]
    assert payload["rule"]["description"] == alert["rule"]["description"]
    assert payload["agent"]["name"] == "web-01"
    assert payload["timestamp"] == alert["timestamp"]

    if name == "network":
        assert payload["data"]["srcip"] == "203.0.113.42"
    elif name == "fim":
        assert payload["syscheck"]["path"] == "/etc/passwd"
        assert payload["syscheck"]["sha256_after"] == "abc123"
        assert "srcip" not in payload.get("data", {})
    elif name == "virustotal":
        assert payload["data"]["virustotal"]["positives"] == 5
        assert payload["data"]["virustotal"]["source"]["file"] == "/tmp/suspicious.exe"


# ── Timestamp / id preservation ────────────────────────────────────────

def test_original_timestamp_and_id_preserved():
    """Event timestamp and alert id are kept verbatim (never receive time / UUID)."""
    alert = {
        "id": FAKE_UUID,
        "rule": {"id": "1001", "description": "test"},
        "agent": {"name": "web-01"},
        "timestamp": FAKE_RECEIVE_TIME,
    }
    payload, err = normalize_wazuh_alert(alert)
    assert err is None
    assert payload is not None
    assert payload["id"] == FAKE_UUID
    assert payload["timestamp"] == FAKE_RECEIVE_TIME
    # Sanity: these are not freshly generated values.
    assert payload["id"] == alert["id"]
    assert payload["timestamp"] == alert["timestamp"]


# ── Sanitization: allowlist drop ───────────────────────────────────────

def test_unallowlisted_fields_dropped():
    """Fields not on CANONICAL_ALERT_SCHEMA are absent from the output."""
    payload, err = normalize_wazuh_alert(NESTED_ALERT)
    assert err is None
    assert payload is not None
    assert "evil" not in payload
    assert "internal" not in payload
    assert "agent_extra_field" not in payload
    assert "<script>" not in str(payload)


# ── Flat upconversion ──────────────────────────────────────────────────

def test_flat_input_upconverts_to_same_schema():
    """Flat and nested equivalents produce identical canonical output."""
    flat_payload, flat_err = normalize_wazuh_alert(FLAT_ALERT)

    nested_equivalent = {
        "rule": {"id": "1001", "description": "Brute force attempt"},
        "agent": {"name": "web-01"},
        "data": {"srcip": "203.0.113.42", "dstip": "10.0.0.1"},
        "timestamp": "2026-01-15T10:30:00Z",
    }
    nested_payload, nested_err = normalize_wazuh_alert(nested_equivalent)

    assert flat_err is None and nested_err is None
    assert flat_payload == nested_payload
    assert flat_payload == {
        "rule": {"id": "1001", "description": "Brute force attempt"},
        "agent": {"name": "web-01"},
        "data": {"srcip": "203.0.113.42", "dstip": "10.0.0.1"},
        "timestamp": "2026-01-15T10:30:00Z",
    }

    # Flat dict-agent form also upconverts (agent is a dict already).
    flat_dict_agent = dict(FLAT_ALERT)
    flat_dict_agent["agent"] = {"name": "web-01", "ip": "10.0.0.5"}
    payload, err = normalize_wazuh_alert(flat_dict_agent)
    assert err is None
    assert payload["agent"]["name"] == "web-01"
    assert payload["agent"]["ip"] == "10.0.0.5"


# ── Fail-closed rejections ─────────────────────────────────────────────

def _strip(alert: dict, path: tuple[str, ...]) -> dict:
    """Return a copy of alert with the given nested path removed."""
    mutated = copy.deepcopy(alert)
    node = mutated
    for key in path[:-1]:
        if not isinstance(node, dict) or key not in node:
            return mutated
        node = node[key]
    if isinstance(node, dict):
        node.pop(path[-1], None)
    return mutated


@pytest.mark.parametrize("keys", REQUIRED_ALERT_FIELDS)
def test_missing_core_field_rejected(keys):
    """Removing any core required field yields (None, reason)."""
    alert = copy.deepcopy(NESTED_ALERT)
    # Some REQUIRED_ALERT_FIELDS paths (rule.id, rule.description, agent.name)
    # exist in NESTED_ALERT; timestamp exists; id exists.
    mutated = _strip(alert, keys)
    payload, err = normalize_wazuh_alert(mutated)
    assert payload is None
    assert err is not None
    assert err == f"missing_required_field:{'.'.join(keys)}"


def test_missing_timestamp_rejected():
    """Timestamp required for both nested and flat shapes; never fabricated."""
    nested_no_ts = copy.deepcopy(NESTED_ALERT)
    del nested_no_ts["timestamp"]
    payload, err = normalize_wazuh_alert(nested_no_ts)
    assert payload is None
    assert err == "missing_required_field:timestamp"

    flat_no_ts = dict(FLAT_ALERT)
    del flat_no_ts["timestamp"]
    payload, err = normalize_wazuh_alert(flat_no_ts)
    assert payload is None
    assert err == "missing_required_field:timestamp"


@pytest.mark.parametrize(
    "bad_input",
    [
        [1, 2, 3],          # list
        "not a dict",       # str
        None,               # None
        42,                 # int
        {"rule": "notadict"},  # nested wrong type -> rule.id unresolvable
        {"agent": ["web-01"]},  # agent wrong type -> agent.name unresolvable
    ],
)
def test_malformed_input_returns_reason_not_raise(bad_input):
    """Malformed input yields (None, reason); never raises."""
    try:
        payload, err = normalize_wazuh_alert(bad_input)
    except Exception as exc:  # pragma: no cover - fail-closed contract
        pytest.fail(f"normalize_wazuh_alert raised {type(exc).__name__}: {exc}")
    assert payload is None
    assert isinstance(err, str) and err


# ── Wazuh level -> internal severity banding ──────────────────────────

BANDING_CASES = [
    (0, 1),
    (1, 1),
    (2, 1),
    (3, 1),
    (4, 2),
    (5, 2),
    (6, 2),
    (7, 3),
    (8, 3),
    (9, 3),
    (10, 4),
    (11, 4),
    (12, 5),
    (13, 5),
    (14, 5),
    (15, 5),
]


@pytest.mark.parametrize("level,expected", BANDING_CASES)
def test_banding_all_levels(level, expected):
    """Every Wazuh level 0..15 bands to the approved internal severity."""
    assert wazuh_level_to_severity(level) == expected


def test_missing_level_defaults_medium():
    """None and absent rule.level default to severity 3 (medium)."""
    assert wazuh_level_to_severity(None) == 3
    assert wazuh_level_to_severity({"rule": {}}.get("rule", {}).get("level")) == 3


def test_numeric_string_level():
    """Wazuh sometimes emits rule.level as a numeric string."""
    assert wazuh_level_to_severity("10") == 4
    assert wazuh_level_to_severity("7") == 3


def test_unparseable_level_defaults_medium():
    """Unparseable levels default to severity 3 (medium) and never raise."""
    for bad in ["abc", {}, [], "7.5", object()]:
        assert wazuh_level_to_severity(bad) == 3


def test_out_of_range_clamped():
    """Out-of-range levels clamp to [0,15] first, then band (99 -> 5, -1 -> 1)."""
    assert wazuh_level_to_severity(99) == 5
    assert wazuh_level_to_severity(-1) == 1
    assert wazuh_level_to_severity(100) == 5
    assert wazuh_level_to_severity(-999) == 1
