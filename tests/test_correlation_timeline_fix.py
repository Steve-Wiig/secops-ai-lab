"""Tests for the IncidentContext timeline fix.

Regression coverage for: engine/correlation_engine.py:24
IncidentContext must be constructed with the required 'timeline' field.
"""
import pytest
from pydantic import ValidationError
from datetime import datetime, timezone, timedelta
from uuid import uuid4

from engine.canonical_envelope import EventEnvelope, TrustLabels
from engine.correlation_engine import CorrelationState


def _make_envelope(src_ip=None, dst_ip=None, hostname=None, rule_id="500", timestamp=None, event_id=None) -> EventEnvelope:
    if not timestamp:
        timestamp = datetime.now(timezone.utc)
    if not event_id:
        event_id = uuid4()
    payload = {"rule": {"id": rule_id, "description": "Suspicious Activity"}}
    if src_ip:
        payload["src_ip"] = src_ip
    if dst_ip:
        payload["dst_ip"] = dst_ip
    if hostname:
        payload["hostname"] = hostname
    return EventEnvelope(
        source="wazuh",
        collector_version="1.0",
        transform_version="1.0",
        original_payload_hash="abc",
        normalized_payload_hash="def",
        trust_labels=TrustLabels(),
        payload=payload,
        received_at=timestamp,
        event_id=event_id,
    )


def test_add_events_provides_timeline():
    """Create a CorrelationState, call add_events with a test event, verify no ValidationError is raised."""
    state = CorrelationState()
    now = datetime.now(timezone.utc)
    event = _make_envelope(src_ip="10.0.0.1", timestamp=now)
    # Should not raise ValidationError
    state.add_events([event])


def test_timeline_contains_event_timestamp():
    """After add_events, verify the resulting incident's timeline contains the event's timestamp."""
    state = CorrelationState()
    now = datetime.now(timezone.utc)
    event = _make_envelope(src_ip="10.0.0.2", timestamp=now)
    incidents = state.add_events([event])
    assert len(incidents) == 1
    # timeline is List[Dict[str, Any]]; at least one entry should carry the timestamp
    found = any(
        str(now) in str(entry) or now.isoformat() in str(entry)
        for entry in incidents[0].timeline
    )
    assert found, f"Expected timeline to contain timestamp {now}, got {incidents[0].timeline}"


def test_empty_events_no_crash():
    """Verify add_events([]) doesn't crash."""
    state = CorrelationState()
    # Should not raise any exception
    state.add_events([])


def test_timeline_contains_event_id():
    """After add_events, verify the resulting incident's timeline entries contain event_id."""
    state = CorrelationState()
    now = datetime.now(timezone.utc)
    expected_event_id = uuid4()
    event = _make_envelope(src_ip="10.0.0.3", timestamp=now, event_id=expected_event_id)
    incidents = state.add_events([event])
    assert len(incidents) == 1
    assert any(
        str(entry.get("event_id")) == str(expected_event_id)
        for entry in incidents[0].timeline
    ), f"Expected timeline to contain event_id {expected_event_id}, got {incidents[0].timeline}"
