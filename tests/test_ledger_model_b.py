"""Model B human-verification gate tests.

Model B semantics:
- LedgerEvent CREATION is allowed without human verification.
  Events start with human_verified=False (pending).
- The human gate fires at ACTION time: promotion to MERGED and
  writeback/block actions. An unverified event cannot drive a real-world action.

Tests in this file must pass AFTER the Model B fix is applied.
"""

import pytest

from engine.ledger import (
    LedgerEvent,
    LedgerEventType,
    _p0_action_gate,
)


def test_creation_allowed_without_human_verification():
    """LedgerEvent creation succeeds without human_verified (Model B).

    Creation is ungated. Events start unverified (pending).
    This test is RED before the fix: __post_init__ previously called
    _p0_human_gate which blocked creation without human_verified=True.
    """
    event = LedgerEvent(type=LedgerEventType.OBSERVATION, payload={"advisory_id": "123"})
    assert event.type == LedgerEventType.OBSERVATION
    assert event.payload == {"advisory_id": "123"}


def test_creation_defaults_to_unverified():
    """Created event has human_verified == False unless explicitly set."""
    event = LedgerEvent(type=LedgerEventType.OBSERVATION, payload={"advisory_id": "123"})
    assert event.human_verified is False


def test_creation_with_explicit_verified_true():
    """LedgerEvent(..., human_verified=True) still works and sets the flag."""
    event = LedgerEvent(
        type=LedgerEventType.OBSERVATION,
        payload={"advisory_id": "123"},
        human_verified=True,
    )
    assert event.human_verified is True


def test_action_gate_blocks_unverified_promotion():
    """_p0_action_gate raises on unverified event at action time.

    This proves the gate moved from creation time to action time
    rather than vanishing. An unverified event cannot drive a
    real-world action (promotion to MERGED).
    """
    unverified_event = LedgerEvent(
        type=LedgerEventType.PROMOTION,
        payload={"candidate_hash": "abc", "state": "MERGED"},
        human_verified=False,
    )
    with pytest.raises(Exception, match="P0 BLOCK: human_verified must be True"):
        _p0_action_gate(unverified_event)


def test_action_gate_allows_verified_promotion():
    """_p0_action_gate passes for verified event at action time."""
    verified_event = LedgerEvent(
        type=LedgerEventType.PROMOTION,
        payload={"candidate_hash": "abc", "state": "MERGED"},
        human_verified=True,
    )
    # Should not raise
    _p0_action_gate(verified_event)


def test_action_gate_blocks_unverified_dict():
    """_p0_action_gate raises on unverified dict at action time."""
    unverified_dict = {"human_verified": False, "candidate_hash": "abc"}
    with pytest.raises(Exception, match="P0 BLOCK: human_verified must be True"):
        _p0_action_gate(unverified_dict)


def test_action_gate_allows_verified_dict():
    """_p0_action_gate passes for verified dict at action time."""
    verified_dict = {"human_verified": True, "candidate_hash": "abc"}
    # Should not raise
    _p0_action_gate(verified_dict)
