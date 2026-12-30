import pytest

import engine.ledger as ledger_module
from engine.ledger import LedgerEvent, LedgerEventType


def test_ledger_event_creation_succeeds_when_human_verified():
    """LedgerEvent creation succeeds when human_verified=True in payload."""
    event = LedgerEvent(
        type=LedgerEventType.OBSERVATION,
        payload={"human_verified": True, "test": True},
    )
    assert event.type == LedgerEventType.OBSERVATION
    assert event.payload == {"human_verified": True, "test": True}


def test_ledger_event_creation_succeeds_without_human_verified():
    """LedgerEvent creation succeeds without human_verified (Model B).

    Creation is ungated under Model B. Events start unverified
    (human_verified=False). The human gate fires at action time via
    _p0_action_gate(), not at creation time.
    """
    event = LedgerEvent(type=LedgerEventType.OBSERVATION, payload={"test": True})
    assert event.type == LedgerEventType.OBSERVATION
    assert event.human_verified is False
    assert event.payload == {"test": True}


def test_ledger_event_creation_works_without_human_gate_call():
    """LedgerEvent creation does not call _p0_human_gate (Model B).

    Under Model B, __post_init__ no longer invokes _p0_human_gate.
    Deleting _p0_human_gate from the module namespace does not prevent
    creation. The gate has moved to action time via _p0_action_gate().
    """
    original_gate = ledger_module._p0_human_gate
    del ledger_module._p0_human_gate
    try:
        event = LedgerEvent(
            type=LedgerEventType.OBSERVATION,
            payload={"human_verified": True, "test": True},
            human_verified=True,
        )
        assert event.type == LedgerEventType.OBSERVATION
        assert event.human_verified is True
    finally:
        ledger_module._p0_human_gate = original_gate


def test_ledger_event_creation_validates_type():
    """LedgerEvent rejects invalid type values (with human_verified present)."""
    with pytest.raises(ValueError, match="type must be a valid LedgerEventType"):
        LedgerEvent(
            type="NOT_A_VALID_TYPE",
            payload={"human_verified": True},
        )


def test_ledger_event_creation_validates_schema_version():
    """LedgerEvent rejects unsupported schema versions (with human_verified present)."""
    with pytest.raises(ValueError):
        LedgerEvent(
            type=LedgerEventType.OBSERVATION,
            schema_version=99,
            payload={"human_verified": True},
        )
