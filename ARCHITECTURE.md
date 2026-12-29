# SOC Autopilot Architecture — Experimental Research Lab

This document describes the core architectural components of the SOC Autopilot system, focusing on three critical areas: P0 Trust & Safety Invariants, Deterministic Correlation Logic, and Ledger Integration with P1 Advisory Fingerprinting.

## Status

This is an **experimental research lab**, not a production security platform. Components described here are research-grade and may be incomplete, unintegrated, or unverified. Nothing in this architecture should be relied upon for unattended incident response or production security operations.

## P0 Trust & Safety Invariants

The system aims to enforce a set of safety invariants so that AI-generated changes are bounded, authorized, and auditable. These invariants are implemented across multiple modules and form the foundation of the project's security model. They are design goals enforced where implemented; they are not yet comprehensive across all code paths.

### Mutation Boundaries

File-mutation operations (e.g., applying SEARCH/REPLACE patches) are constrained to a well-defined repository root where implemented. The function `_p0_mutation_boundary` (in `engine/multi_file_patcher.py`) rejects any target that is a symlink escaping the repository or attempts path traversal outside the allowed base directory. Mutations are only permitted through the guarded `_p0_safe_open` helper, which ensures that write/append operations never touch protected paths.

**Experimental:** These guards are implemented in `engine/multi_file_patcher.py` but may not cover every file-write path in the codebase.

### Human Gates

Before any state-changing event is recorded in the immutable ledger, a human-verified flag must be set where the ledger gate is applied. The `LedgerEvent` dataclass (in `engine/ledger.py`) enforces this via `_p0_human_gate`, which raises an exception if `human_verified` is `False`. This gate sits below the authorization boundary, meaning even an authorized caller cannot bypass the requirement for explicit human approval.

**Experimental:** The human gate is implemented in `engine/ledger.py` but may not cover every state-changing operation across all subsystems.

### Fail-Closed Design

External dependencies are designed to fail loudly rather than silently degrade where the fail-closed pattern is implemented. In `engine/llm_interpreter.py`, any network error, timeout, or HTTP failure triggers an `InferenceFailed` exception, halting the pipeline. Similarly, `apply_multi_file_patches` raises a `ValueError` if the exact search text is not found, preventing partial or incorrect patches. This ensures that the system never proceeds with unverified data **in the paths where these guards are present**.

Additionally, the `assert_not_protected` function (from `engine/protected_kernel.py`) acts as a final guard: even if a file is explicitly authorized, mutations to safety-critical files are refused.

**Experimental:** Fail-closed behavior is implemented in `engine/llm_interpreter.py`, `engine/multi_file_patcher.py`, and `engine/protected_kernel.py`, but not all code paths in the repository are covered.

## Deterministic Correlation Logic

Alert correlation is performed deterministically, without relying on probabilistic heuristics, **in the correlation engine component**. The `CorrelationEngine` class (in `engine/correlation_engine.py`) groups incoming alerts into incidents based on shared entities and a configurable time window.

### Alert Ingestion

The `ingest` method receives a raw alert dictionary, parses it into an `Alert` object, and immediately attempts to match it against existing active incidents.

### Incident Matching

Matching is done by computing the intersection of entity sets (source IP, destination IP, file hash, username). If any entity overlaps with an active incident, the alert is appended to that incident. Otherwise, a new `Incident` is created with the current timestamp as both `start_time` and `last_update`.

### Time-Window Expiry

Incidents are periodically flushed by `flush_expired`. When the elapsed time since `last_update` exceeds `time_window_sec` (default 300 seconds), the incident is moved to the closed list, recorded in the ledger, and printed for operator visibility. This guarantees that transient noise does not accumulate indefinitely **within the correlation engine**.

The logic is fully deterministic: given the same sequence of alerts and the same time window, the resulting incidents are identical across runs.

## Ledger Integration & P1 Advisory Fingerprinting

Once an incident is closed, it is handed to the `IncidentLedgerBridge` (in `engine/ledger_integration.py`) for persistent recording **where the bridge is invoked**. The bridge implements P1 Advisory Fingerprinting to deduplicate recurring advisories.

### Fingerprint Calculation

For each closed incident, a fingerprint is computed from the sorted list of distinct rule IDs and the sorted set of entities. The fingerprint is a SHA-256 hash truncated to 16 characters, producing a compact, collision-resistant identifier.

### Deduplication

The bridge maintains an in-memory cache (`seen_fingerprints`) of previously recorded fingerprints. When a new incident arrives:
- If the fingerprint matches an existing entry, the `advisory_status` is set to `"RECURRING"` and the occurrence count is incremented.
- Otherwise, the status is set to `"NEW"` and the count starts at 1.

Each recorded event includes the fingerprint, advisory status, occurrence count, and the full list of raw alerts. This allows downstream consumers to detect repeated attacks and prioritize remediation.

The ledger itself (`engine/ledger.py`) provides strict parsing and validation of these events, rejecting malformed or future-incompatible schemas. The `_p0_require_human_verified` function ensures that every mutation to the ledger's state is preceded by human confirmation **where the ledger gate is applied**.

## Component Maturity

| Component | Status | Notes |
|-----------|--------|-------|
| `engine/correlation_engine.py` | Implemented, tested | Deterministic alert grouping; 14 tests passing |
| `engine/multi_file_patcher.py` | Implemented, tested | Exact-match SEARCH/REPLACE; 7 tests passing |
| `engine/ledger.py` | Implemented, tested | Human-verified gate; 5 tests passing |
| `engine/llm_interpreter.py` | Implemented | Fail-closed inference with `InferenceFailed` |
| `engine/protected_kernel.py` | Implemented | Protected path enforcement |
| `engine/ledger_integration.py` | Implemented | Incident-to-ledger bridge |
| `overnight/` | Experimental | Development and improvement workflow code |
| `tools/` | Tooling/Research | Development utilities, not production runtime |

## Summary

These three pillars work together to create a system where:
- AI-generated changes are bounded, authorized, and human-reviewed **where the guards are implemented**.
- Alerts are correlated deterministically into meaningful incidents **within the correlation engine**.
- Recurring threats are identified and tracked through a deduplicated ledger **where the ledger integration is used**.

This is an experimental research architecture. Components are implemented incrementally and may not cover all code paths. Nothing here constitutes a production-ready autonomous SOC pipeline.