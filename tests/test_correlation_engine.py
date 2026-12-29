"""Tests for engine.correlation_engine — deterministic alert correlation.

Covers P0-3: __getattr__ silent no-op removed; missing attributes/methods
raise AttributeError with a clear message (fail loudly).
"""

import pytest

from engine.correlation_engine import (
    CorrelationEngine,
    CorrelationState,
    Alert,
    Incident,
)


def test_correlation_state_missing_attribute_raises_attribute_error():
    """Accessing an undefined attribute on CorrelationState raises AttributeError."""
    state = CorrelationState()
    with pytest.raises(AttributeError, match="object has no attribute"):
        state.nonexistent_method


def test_correlation_state_missing_method_raises_attribute_error():
    """Calling an undefined method on CorrelationState raises AttributeError."""
    state = CorrelationState()
    with pytest.raises(AttributeError, match="object has no attribute"):
        state.fake_alert_grouping()


def test_correlation_engine_missing_attribute_raises_attribute_error():
    """Accessing an undefined attribute on CorrelationEngine raises AttributeError."""
    engine = CorrelationEngine()
    with pytest.raises(AttributeError, match="object has no attribute"):
        engine.nonexistent_method


def test_correlation_engine_existing_methods_still_work():
    """Existing CorrelationState methods work after __getattr__ removal."""
    state = CorrelationState()
    assert state.get_incidents() == []
    assert state._incidents == []


def test_correlation_engine_ingest_groups_alerts():
    """CorrelationEngine.ingest groups alerts by shared entities."""
    engine = CorrelationEngine(time_window_sec=300)
    alert = {
        "rule": {"id": "R1", "description": "Test"},
        "srcip": "10.0.0.1",
        "timestamp": 1000.0,
    }
    engine.ingest(alert)
    assert len(engine.active_incidents) == 1
    assert len(engine.active_incidents[0].alerts) == 1


def test_correlation_engine_get_summary():
    """CorrelationEngine.get_summary returns expected keys."""
    engine = CorrelationEngine()
    summary = engine.get_summary()
    assert "active_incidents" in summary
    assert "closed_incidents" in summary
    assert "total_alerts_processed" in summary


def test_correlation_engine_ingest_groups_by_shared_srcip():
    """Two alerts sharing srcip are grouped into the same incident."""
    engine = CorrelationEngine(time_window_sec=300)
    alert1 = {
        "rule": {"id": "R1", "description": "Test"},
        "srcip": "10.0.0.1",
        "timestamp": 1000.0,
    }
    alert2 = {
        "rule": {"id": "R2", "description": "Test2"},
        "srcip": "10.0.0.1",
        "timestamp": 1001.0,
    }
    engine.ingest(alert1)
    engine.ingest(alert2)
    assert len(engine.active_incidents) == 1
    assert len(engine.active_incidents[0].alerts) == 2


def test_correlation_engine_ingest_groups_by_shared_destip():
    """Two alerts sharing destip are grouped into the same incident."""
    engine = CorrelationEngine(time_window_sec=300)
    alert1 = {
        "rule": {"id": "R1", "description": "Test"},
        "dstip": "10.0.0.2",
        "timestamp": 1000.0,
    }
    alert2 = {
        "rule": {"id": "R2", "description": "Test2"},
        "dstip": "10.0.0.2",
        "timestamp": 1001.0,
    }
    engine.ingest(alert1)
    engine.ingest(alert2)
    assert len(engine.active_incidents) == 1
    assert len(engine.active_incidents[0].alerts) == 2


def test_correlation_engine_ingest_groups_by_shared_file_hash():
    """Two alerts sharing file_hash are grouped into the same incident."""
    engine = CorrelationEngine(time_window_sec=300)
    alert1 = {
        "rule": {"id": "R1", "description": "Test"},
        "syscheck": {"md5": "abc123"},
        "timestamp": 1000.0,
    }
    alert2 = {
        "rule": {"id": "R2", "description": "Test2"},
        "syscheck": {"md5": "abc123"},
        "timestamp": 1001.0,
    }
    engine.ingest(alert1)
    engine.ingest(alert2)
    assert len(engine.active_incidents) == 1
    assert len(engine.active_incidents[0].alerts) == 2


def test_correlation_engine_ingest_groups_by_shared_user():
    """Two alerts sharing username are grouped into the same incident."""
    engine = CorrelationEngine(time_window_sec=300)
    alert1 = {
        "rule": {"id": "R1", "description": "Test"},
        "data": {"username": "alice"},
        "timestamp": 1000.0,
    }
    alert2 = {
        "rule": {"id": "R2", "description": "Test2"},
        "data": {"username": "alice"},
        "timestamp": 1001.0,
    }
    engine.ingest(alert1)
    engine.ingest(alert2)
    assert len(engine.active_incidents) == 1
    assert len(engine.active_incidents[0].alerts) == 2


def test_correlation_engine_ingest_no_shared_entity_creates_new_incident():
    """Alerts with no shared entities create separate incidents."""
    engine = CorrelationEngine(time_window_sec=300)
    alert1 = {"rule": {"id": "R1"}, "srcip": "10.0.0.1", "timestamp": 1000.0}
    alert2 = {"rule": {"id": "R2"}, "srcip": "10.0.0.2", "timestamp": 1001.0}
    engine.ingest(alert1)
    engine.ingest(alert2)
    assert len(engine.active_incidents) == 2


def test_correlation_engine_flush_expired_moves_old_incidents():
    """flush_expired moves incidents older than time_window to closed."""
    import time as time_mod
    engine = CorrelationEngine(time_window_sec=10)
    old_alert = {"rule": {"id": "R1"}, "srcip": "10.0.0.1", "timestamp": time_mod.time() - 20}
    new_alert = {"rule": {"id": "R2"}, "srcip": "10.0.0.2", "timestamp": time_mod.time() - 1}
    engine.ingest(old_alert)
    engine.ingest(new_alert)
    assert len(engine.active_incidents) == 2
    engine.flush_expired()
    assert len(engine.active_incidents) == 1
    assert len(engine.closed_incidents) == 1


def test_correlation_engine_flush_expired_keeps_recent_incidents():
    """flush_expired keeps incidents within time_window active."""
    import time as time_mod
    engine = CorrelationEngine(time_window_sec=1000)
    alert = {"rule": {"id": "R1"}, "srcip": "10.0.0.1", "timestamp": time_mod.time() - 1}
    engine.ingest(alert)
    engine.flush_expired()
    assert len(engine.active_incidents) == 1
    assert len(engine.closed_incidents) == 0


def test_correlation_engine_find_matching_incident_returns_none():
    """_find_matching_incident returns None when no active incidents exist."""
    engine = CorrelationEngine(time_window_sec=300)
    from engine.correlation_engine import Alert
    alert = Alert(rule_id="R1", description="Test", timestamp=1000.0, source_ip="10.0.0.1")
    assert engine._find_matching_incident(alert) is None
