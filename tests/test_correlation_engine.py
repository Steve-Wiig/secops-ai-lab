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
