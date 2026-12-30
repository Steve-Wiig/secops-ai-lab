"""Ledger event model and parsing utilities.

This module defines the append-only ledger event schema used to record
the lifecycle of a proposal as it moves through observation, evaluation,
proposal, validation, and promotion stages.

## Human-Verification Model B

Human verification gates ACTIONS, not event creation:

- LedgerEvent CREATION is allowed without human verification. Events
  start with ``human_verified=False`` (pending observation).
- The human gate fires at ACTION time via ``_p0_action_gate()``:
  promotion of a candidate to MERGED, and any writeback/block action.
  An unverified event cannot drive a real-world action.

Rationale: humans remain accountable for ACTIONS, not for the existence
of observations. Blocking creation of unverified events would prevent
the system from recording anything autonomously, which defeats the
autopilot.

Events are serialized as single-line JSON (JSONL) records. Because the
ledger is treated as an evidence trail, parsing is intentionally strict:
malformed, ambiguous, or future-incompatible records are rejected rather
than silently accepted or coerced.
"""

import json
import uuid
from datetime import datetime, timezone
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict

import logging

logger = logging.getLogger(__name__)

#: Current schema version emitted by this codebase. Existing ledger
#: readers must be able to reject versions newer than this value.
SCHEMA_VERSION: int = 2

#: Top-level fields that are part of the fixed ledger event envelope
#: (as opposed to event-specific payload data). Used when separating
#: envelope fields from payload fields during parsing.
_ENVELOPE_FIELD_NAMES = ("id", "type", "timestamp", "schema_version")


class LedgerEventType(Enum):
    """Explicit lifecycle states for the ledger."""

    OBSERVATION = "OBSERVATION"
    EVALUATION = "EVALUATION"
    PROPOSAL = "PROPOSAL"
    VALIDATION = "VALIDATION"
    PROMOTION = "PROMOTION"


@dataclass
class LedgerEvent:
    """A single, immutable record in the append-only ledger.

    Attributes:
        type: The lifecycle stage this event represents.
        schema_version: Schema version this event was created under.
            New events must always be created at ``SCHEMA_VERSION``.
        timestamp: ISO-8601 UTC timestamp of when the event occurred.
        id: Unique identifier for this event.
        payload: Event-specific data that is not part of the fixed
            envelope (type/timestamp/id/schema_version).
    """

    type: LedgerEventType
    schema_version: int = SCHEMA_VERSION
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    payload: Dict[str, Any] = field(default_factory=dict)
    human_verified: bool = False

    def __post_init__(self) -> None:

        # Model B: creation is UNGATED. Events start unverified
        # (human_verified=False). The human gate fires at ACTION time
        # via _p0_action_gate(), not here.
        # _p0_human_gate is intentionally NOT called from __post_init__.

        # Validate invariants that must hold for any newly created event.
        if not isinstance(self.type, LedgerEventType):
            raise ValueError("type must be a valid LedgerEventType")
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"Unsupported schema version for new events: {self.schema_version}")

    def to_dict(self) -> Dict[str, Any]:
        """Return a flat dict representation matching the canonical ledger schema.

        The fixed envelope fields (id, type, timestamp, schema_version) are
        combined with the event's payload fields at the same top level.
        """
        event_dict: Dict[str, Any] = {
            "id": self.id,
            "type": self.type.value,
            "timestamp": self.timestamp,
            "schema_version": self.schema_version,
        }
        # Merge payload into top level to match canonical schema definitions
        event_dict.update(self.payload)
        return event_dict

    def to_json(self) -> str:
        """Serialize this event to a single-line JSON string."""
        return json.dumps(self.to_dict())


def parse_ledger_event(json_str: str) -> LedgerEvent:
    """Safely parse a JSONL line into a LedgerEvent, rejecting corruption.

    Args:
        json_str: A single JSON object as a string, typically one line
            from a ledger JSONL file.

    Returns:
        The parsed LedgerEvent.

    Raises:
        ValueError: If the input is not valid JSON, is not a JSON object,
            is missing required fields, has an unknown event type, has an
            unsupported (future) schema version, or fails lifecycle-specific
            invariants (e.g. a PROMOTION event missing its 'state' field).
    """
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        raise ValueError("Invalid JSON")

    if not isinstance(data, dict):
        raise ValueError("Event must be a JSON object")

    event_type_str = data.get("type")
    if not event_type_str:
        raise ValueError("Missing 'type' field")

    try:
        event_type = LedgerEventType(event_type_str)
    except ValueError:
        raise ValueError(f"Unknown event type: {event_type_str}")

    schema_version = data.get("schema_version", 1)

    # Safely reject future, incompatible schemas
    if schema_version > SCHEMA_VERSION:
        raise ValueError(f"Unsupported future schema version: {schema_version}")

    # Strict validation for specific lifecycle invariants
    if event_type == LedgerEventType.PROMOTION and "state" not in data:
        raise ValueError("Promotion event missing required 'state' field")

    # Ledger entries are evidence records. Missing or blank timestamps
    # must fail closed rather than silently becoming non-auditable data.
    timestamp = data.get("timestamp")
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError("Missing timestamp field")

    payload = {key: value for key, value in data.items() if key not in _ENVELOPE_FIELD_NAMES}

    return LedgerEvent(
        type=event_type,
        id=data.get("id", str(uuid.uuid4())),
        timestamp=timestamp,
        schema_version=schema_version,
        payload=payload,
    )

# P0 Enforcement: human_verified flag required for state mutation (action time)
def _p0_require_human_verified(record):
    if not record.get("human_verified", False):
        raise Exception("P0 BLOCK: human_verified must be True")


def _p0_action_gate(event_or_vars) -> None:
    """P0 Gate: Enforce human verification at action time.

    Checks human_verified on a LedgerEvent instance or dict. Fails closed
    if human verification is not confirmed. This is the action-time
    enforcement for Model B: promotion to MERGED and writeback/block
    actions require human_verified=True.

    Creation-time enforcement has been removed (see __post_init__).
    Events start unverified (human_verified=False); the gate fires when
    an event would drive a real-world action.

    Args:
        event_or_vars: A LedgerEvent instance, dict, or object with a
            ``human_verified`` attribute/key.

    Raises:
        Exception: If human_verified is not True.
    """
    if isinstance(event_or_vars, LedgerEvent):
        human_verified = event_or_vars.human_verified
    elif isinstance(event_or_vars, dict):
        human_verified = event_or_vars.get("human_verified", False)
    else:
        human_verified = getattr(event_or_vars, "human_verified", False)
    if not human_verified:
        raise Exception("P0 BLOCK: human_verified must be True for action")


def _p0_human_gate(event_vars: dict) -> None:
    """P0 Gate: Enforce human verification on LedgerEvent creation.

    DEPRECATED under Model B: this function is no longer called from
    __post_init__. Creation is ungated. The function is retained for
    backward compatibility and direct use by callers who want to verify
    creation-time human_verified status explicitly.

    Checks for human_verified flag at the top level of event vars or
    inside the payload. Fails closed if human verification is not confirmed.

    Args:
        event_vars: The event's __dict__ from vars(self).

    Raises:
        Exception: If human_verified is not True.
    """
    human_verified = event_vars.get("human_verified", False)
    if not human_verified:
        payload = event_vars.get("payload", {})
        if isinstance(payload, dict):
            human_verified = payload.get("human_verified", False)
    if not human_verified:
        raise Exception("P0 BLOCK: human_verified must be True for LedgerEvent creation")
