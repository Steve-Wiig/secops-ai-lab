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


def test_ledger_event_creation_fails_without_human_verified():
    """LedgerEvent creation fails when human_verified is missing from payload.

    The real _p0_human_gate is defined in engine.ledger and enforces
    human_verified=True. Without it, creation raises an exception.
    """
    raised = False
    try:
        LedgerEvent(type=LedgerEventType.OBSERVATION, payload={"test": True})
    except Exception:
        raised = True
    assert raised, "Expected exception when human_verified is missing"


def test_ledger_event_creation_fails_when_human_gate_undefined():
    """LedgerEvent creation must fail closed when _p0_human_gate is missing.

    Removing _p0_human_gate from the module namespace causes NameError
    to propagate from __post_init__, preventing silent bypass of human verification.
    """
    original_gate = ledger_module._p0_human_gate
    del ledger_module._p0_human_gate
    try:
        raised = False
        try:
            LedgerEvent(
                type=LedgerEventType.OBSERVATION,
                payload={"human_verified": True, "test": True},
            )
        except NameError:
            raised = True
        assert raised, "Expected NameError when _p0_human_gate is undefined"
    finally:
        ledger_module._p0_human_gate = original_gate


def test_ledger_event_creation_validates_type():
    """LedgerEvent rejects invalid type values (with human_verified present)."""
    try:
        LedgerEvent(
            type="NOT_A_VALID_TYPE",
            payload={"human_verified": True},
        )
        assert False, "Expected ValueError for invalid type"
    except ValueError:
        pass


def test_ledger_event_creation_validates_schema_version():
    """LedgerEvent rejects unsupported schema versions (with human_verified present)."""
    try:
        LedgerEvent(
            type=LedgerEventType.OBSERVATION,
            schema_version=99,
            payload={"human_verified": True},
        )
        assert False, "Expected ValueError for unsupported schema version"
    except ValueError:
        pass
