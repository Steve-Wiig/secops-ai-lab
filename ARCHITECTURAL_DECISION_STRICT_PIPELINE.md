# Architectural Decision Document: Strict Cryptographic Pipeline

**Project:** soc-autopilot (secops-ai-lab)
**Author:** Enterprise AI Security Architect
**Status:** Draft — for human decision
**Date:** Thu Nov 19 2026

---

## 1. What the Strict Pipeline Does

### 1.1 Execution Flow (`engine/development_orchestrator.py:73`)

`run_development_cycle()` is a ~125-line function that executes a single bounded development cycle end-to-end:

| Step | Location | Action | Security property |
|------|----------|--------|-------------------|
| 1. Dispatch | L107-122 | Calls `dispatch_development_worker(request)` with backend="aider" | Worker is implementation-only; `accepted_for_review` ≠ approval |
| 2. Candidate creation | L124-138 | Builds `DevelopmentCandidate` from worker diff; `diff_sha256` is immutable content identity; `generator_worker_id` bound to backend+model | Diff tampering after review invalidates all approvals (`verify_diff_integrity`) |
| 3. Strict evaluation | L141-151 | Calls `evaluate_strict_proposal()` → `evaluate_strict_quorum()` → `enforce_quorum()` | Ed25519-verified 2-of-3 quorum, hard vetoes, no self-voting |
| 4. State transition | L154-196 | `GENERATED → TESTED → CANARY_PASSED → PENDING_HUMAN_MERGE` via `validate_transition()` | Never auto-merges; stops at human-review boundary |

**Entry point signature** (`development_orchestrator.py:73-83`):
```python
def run_development_cycle(
    prompt: str,
    allowed_files: Sequence[str | Path],
    key_registry: WorkerKeyRegistry,
    judge_votes: List[WorkerVote],
    *,
    safety_ok: bool = False,      # Fail-closed
    regression_ok: bool = False,  # Fail-closed
    safety_reason: str = "",
    regression_reason: str = "",
) -> OrchestrationResult:
```

### 1.2 Dependency Chain

```
run_development_cycle()  [engine/development_orchestrator.py:73]
  ├─ dispatch_development_worker()  [engine/development_worker_dispatch.py:93]
  │     └─ run_aider_worker()  [engine/aider_development_worker.py]
  ├─ DevelopmentCandidate.from_diff()  [engine/development_candidate.py:44]
  ├─ evaluate_strict_proposal()  [engine/development_worker_pipeline.py:136]
  │     ├─ _collect_hard_veto_reasons()  [development_worker_pipeline.py:53]
  │     │     ├─ worker.success, changed vs allowed_files
  │     │     ├─ safety_ok / regression_ok (fail-closed)
  │     │     └─ unauthorized path detection
  │     └─ evaluate_strict_quorum()  [engine/development_worker_gate.py:138]
  │           └─ enforce_quorum()  [engine/strict_quorum.py:16]
  │                 ├─ exactly 3 votes
  │                 ├─ distinct worker IDs (independence)
  │                 ├─ generator not in voter set (no self-vote)
  │                 ├─ VoteValidator (Ed25519 signature + candidate hash + replay + freshness)
  │                 └─ 2-of-3 approval threshold
  └─ validate_transition() x3  [contracts/promotion_state.py:48]
        GENERATED→TESTED→CANARY_PASSED→PENDING_HUMAN_MERGE
```

### 1.3 State Machine (`contracts/promotion_state.py:17-45`)

| State | Allowed transitions |
|-------|--------------------|
| GENERATED | TESTED, REJECTED |
| TESTED | CANARY_PASSED, REJECTED |
| CANARY_PASSED | PENDING_HUMAN_MERGE, REJECTED |
| PENDING_HUMAN_MERGE | MERGED, REJECTED |
| MERGED | REVERTED |
| REJECTED | (none) |
| REVERTED | (none) |

The orchestrator stops at `PENDING_HUMAN_MERGE` — it never transitions to `MERGED`.

### 1.4 Security Guarantees: Strict vs. Permissive

| Guarantee | Strict pipeline (`run_development_cycle`) | Permissive path (`scripts/propose_code.py`) |
|-----------|-------------------------------------------|---------------------------------------------|
| Ed25519 signature verification | Yes — `VoteValidator` with `WorkerKeyRegistry` | No — `QuorumVerifier` does NOT verify signatures |
| Vote identity binding to candidate hash | Yes — enforced in `enforce_quorum` + `VoteValidator` | Yes — `QuorumVerifier._all_votes_for_same_candidate` |
| Worker independence (distinct IDs) | Yes — enforced | Yes — enforced |
| No self-voting (generator excluded) | Yes — `enforce_quorum` L34-39 | No |
| Exactly 3 votes required | Yes | Configurable (`--min-votes`, default 3) |
| 2-of-3 approval threshold | Yes | Implicit (quorum count only, no approval tally) |
| Fail-closed safety gate | Yes — `safety_ok=False` default | No equivalent |
| Fail-closed regression gate | Yes — `regression_ok=False` default | No equivalent |
| Hard veto on unauthorized paths | Yes — `_collect_hard_veto_reasons` | Yes — manual check in `main()` |
| State machine enforcement | Yes — `PromotionState` transitions | No — writes `PENDING_HUMAN_MERGE` to report only |
| Stops before MERGE (human gate) | Yes — never transitions to MERGED | Yes — explicitly no Git/commit |
| Replay protection (signature cache) | Yes — `VoteValidator.seen_signatures` | No |
| Timestamp freshness | Yes — `max_clock_skew_seconds=300` | Yes — `max_age_seconds=300` in `QuorumVerifier` |
| Caller must supply pre-computed votes | Yes — 3 signed `WorkerVote` objects | Yes — `--vote` CLI args (JSON) |

---

## 2. Wiring Cost Analysis

### 2.1 Callers That Need to Change

`run_development_cycle()` is **not called anywhere in production code**. Grep across `*.py` confirms it appears only in:
- `engine/development_orchestrator.py` (definition, L73)
- `tests/test_development_orchestrator.py` (L6, L50, L77 — 2 tests)
- `tests/test_bug_hunt_fixes.py` (L365 — determinism test, doesn't actually call it successfully)

Production entry point is `scripts/propose_code.py:113` (`main()`), which:
1. Dispatches the worker directly
2. Collects `--vote` JSON from CLI
3. Runs `QuorumVerifier.verify_quorum()`
4. Writes patch + report files

To wire the strict pipeline, `scripts/propose_code.py` (or a new production caller) would need to:
- Instantiate a `WorkerKeyRegistry` and load/register judge public keys
- Generate/collect 3 Ed25519-signed `WorkerVote` objects (currently votes are CLI-supplied JSON; signing keys must exist somewhere)
- Run safety and regression gates **before** calling `run_development_cycle`, then pass `safety_ok=True, regression_ok=True`
- Call `run_development_cycle(prompt, allowed_files, key_registry, judge_votes, safety_ok=True, regression_ok=True)`
- Handle the `OrchestrationResult` (success → candidate at `PENDING_HUMAN_MERGE`; failure → `REJECTED`)

### 2.2 Test Coverage: Exists vs. Missing

**Existing tests for strict pipeline:**

| Test file | Tests | Status | Notes |
|-----------|-------|--------|-------|
| `tests/test_development_orchestrator.py` | 2 | 1 FAILS | `test_orchestrator_promotes_to_pending_human_merge` FAILS because `safety_ok`/`regression_ok` default to `False` (fail-closed) and the test doesn't pass them. `test_orchestrator_rejects_on_failed_quorum` passes. |
| `tests/test_strict_quorum.py` | 6 | All pass | Unit tests for `enforce_quorum` (count, independence, self-vote, hash, approvals) |
| `tests/test_development_worker_pipeline.py` | (in tests/) | — | Covers `evaluate_strict_proposal` / `evaluate_worker_proposal` |
| `tests/test_worker_vote*.py` | 3 files | — | `WorkerVote` contract/adapter tests |
| `tests/test_worker_key_registry.py` | 1 | Passes | Placeholder: `def test_placeholder(): assert True` — **no real coverage** |
| `tests/test_quorum_verifier.py` | — | — | Permissive-path quorum tests |
| `tests/test_bug_hunt_fixes.py` | 2 relevant | Pass | Deterministic candidate_id; `--min-votes` default = 3 |

**Missing test coverage:**
- End-to-end test of `run_development_cycle` with `safety_ok=True, regression_ok=True` (the failing test proves this gap)
- Integration test wiring `propose_code.py` → `run_development_cycle`
- Key registry lifecycle test (load from disk, rotate keys, revoke workers)
- Safety/regression gate caller test (who sets `safety_ok=True` and how?)
- Failure-mode tests: key registry missing a worker, expired votes, replayed signatures

### 2.3 Estimated Effort to Wire Safely

| Item | Estimate | Details |
|------|----------|---------|
| Modify `scripts/propose_code.py` | 1-2 days | Add key registry, vote signing, safety/regression gate calls, invoke `run_development_cycle` |
| Fix failing orchestrator test | 0.5 day | Pass `safety_ok=True, regression_ok=True` or restructure test |
| Add key registry provisioning | 1-2 days | Where do judge keys live? Disk? HSM? Environment? |
| Add safety/regression gate integration | 1-3 days | Determine what produces `safety_ok`/`regression_ok` — deterministic gates already exist but are not wired to produce these booleans |
| Integration tests (3-5 new) | 1-2 days | E2E through `run_development_cycle` with real signatures |
| Documentation / runbook | 0.5-1 day | Key rotation, vote collection, fail-closed behavior |
| **Total** | **4-11 days** | Depends on key management infrastructure choice |

### 2.4 Risk Assessment: What Could Break During Wiring

1. **Fail-closed default blocks everything.** Callers that forget `safety_ok=True, regression_ok=True` get hard vetoes (demonstrated by the currently failing test). This is secure-by-default but operationally fragile if gate producers aren't identified.

2. **Key management is undefined.** There is no existing mechanism for provisioning, storing, or rotating judge Ed25519 keys. `WorkerKeyRegistry` supports disk persistence (`store_path`) but nothing calls it with a path in production.

3. **Vote generation is external.** The orchestrator requires callers to supply 3 pre-signed `WorkerVote` objects. Nothing in the codebase generates these votes autonomously — they must come from an external judge process that doesn't exist yet.

4. **State machine stops at PENDING_HUMAN_MERGE.** Wiring this pipeline still requires a separate human/Git process to move `PENDING_HUMAN_MERGE → MERGED`. The orchestrator does not close the loop.

5. **The failing test signals incomplete integration.** `test_orchestrator_promotes_to_pending_human_merge` fails because the test doesn't supply `safety_ok`/`regression_ok`. Wiring must address this or the test suite stays red.

---

## 3. Deletion Cost Analysis

### 3.1 Files/Functions to Remove

| File | Lines | Action |
|------|-------|--------|
| `engine/development_orchestrator.py` | ~196 | Delete entire file (or keep as deprecated reference) |
| `engine/development_worker_pipeline.py` | ~187 | Delete `evaluate_strict_proposal` + `WorkerApprovalResult`; keep `evaluate_worker_proposal` (legacy path) if used elsewhere |
| `engine/strict_quorum.py` | ~68 | Delete `enforce_quorum` + `QuorumViolation` |
| `contracts/worker_key_registry.py` | ~136 | Delete `WorkerKeyRegistry` + `sign_vote` (unless reused) |
| `contracts/worker_identity.py` | ~211 | Keep `WorkerVote`/`VoteValidator` if used by permissive path; `QuorumVerifier` does not use them, so potentially delete |
| `tests/test_development_orchestrator.py` | ~85 | Delete |
| `tests/test_strict_quorum.py` | ~39 | Delete |
| `tests/helpers/crypto_test_helpers.py` | ~39 | Delete (only used by strict-path tests) |
| `tests/test_worker_key_registry.py` | ~2 | Delete (placeholder only) |

### 3.2 Tests to Update or Delete

- **Delete:** `test_development_orchestrator.py` (2 tests), `test_strict_quorum.py` (6 tests), `test_worker_key_registry.py` (1 placeholder)
- **Review:** `test_development_worker_pipeline.py` — check if it imports strict-path functions
- **Review:** `test_bug_hunt_fixes.py` — the determinism test for orchestrator candidate_id (L364) would need removal or refactoring
- **Keep:** `test_propose_code_safety.py` (3 tests) — these test the permissive path and should remain
- **Keep:** `test_quorum_verifier.py` — tests the permissive-path quorum

### 3.3 Documentation/Handoff Updates

- Remove architecture diagrams/runbooks describing the strict pipeline
- Update any ADR (Architectural Decision Record) that references `run_development_cycle`
- Document `scripts/propose_code.py` as the canonical development-proposal path
- Note in SECURITY.md or equivalent that Ed25519-signed quorum is no longer enforced
- Handoff to SOC team: permissive path relies on CLI-supplied votes + `QuorumVerifier` (no signature verification, no fail-closed safety/regression gates)

### 3.4 Risk Assessment: What Security Guarantees Are Permanently Lost

| Lost guarantee | Impact |
|----------------|--------|
| Ed25519 cryptographic signature verification on votes | Votes cannot be cryptographically attributed to known workers; impersonation possible if judge identity is compromised |
| Generator self-vote prevention | A worker could theoretically vote on its own candidate (if vote generation is automated) |
| Fail-closed safety/regression gates | No enforced gate that safety and regression checks passed before proposal; relies on caller discipline |
| Vote replay protection | No `seen_signatures` cache; duplicate/replayed votes possible |
| State machine enforcement | No programmatic guarantee that candidates progress through GENERATED→TESTED→CANARY_PASSED→PENDING_HUMAN_MERGE in order |
| Key registry-based worker identity | No mapping of worker_id → public key; identity is string-based only |

---

## 4. Trade-off Matrix

| Dimension | Wire It | Delete It |
|-----------|---------|-----------|
| **Security depth** | High — Ed25519 signatures, fail-closed gates, state machine, no self-voting, replay protection | Moderate — `QuorumVerifier` checks (unique workers, same candidate, recency) but no signatures, no fail-closed gates |
| **Operational complexity** | High — requires key management, vote generation from 3 independent judges, safety/regression gate producers, caller must pass `safety_ok`/`regression_ok=True` | Low — existing CLI works today; votes supplied as JSON args; no key infrastructure |
| **Maintenance burden** | High — key rotation, vote lifecycle, test suite for strict path, fail-closed default can block legitimate changes | Low — permissive path is already production; 1131+ tests passing |
| **Resume/interview value** | High — demonstrates designing and operating a strict cryptographic pipeline, fail-closed defaults, Ed25519 quorum, state machines | Moderate — demonstrates recognizing when not to over-engineer; adopting a simpler, auditable path |
| **Time to production-ready** | 4-11 days (est.) + key infrastructure | 0 days — already in production |
| **Alignment with Centene/enterprise roles** | Strong — healthcare/financial enterprises expect cryptographic attribution, fail-closed controls, audit trails, separation of duties | Weaker — permissive path may not satisfy strict compliance requirements for AI-generated code changes |

---

## 5. Recommendation Framework

### 5.1 Conditions for Wiring It

Wire `run_development_cycle()` into production if **any** of the following are true:

- **Compliance requirement:** The enterprise (e.g., Centene/healthcare) mandates cryptographic attestation of AI-generated code changes, separation of generator vs. approver, and fail-closed safety gates.
- **High-assurance mode needed:** There is a Tier-1 / high-risk code path where proposals must carry Ed25519-signed judge votes before human review.
- **Judge process exists:** Three independent judges (human or automated) are available to sign votes, and a key registry can be provisioned.
- **Safety/regression gates are owned:** A team owns producing `safety_ok`/`regression_ok` booleans deterministically before the orchestrator is called.
- **Test debt is acceptable:** The failing orchestrator test and missing key-registry tests must be fixed as part of wiring.

### 5.2 Conditions for Deleting It

Delete the strict pipeline if **all** of the following are true:

- **Permissive path is sufficient:** `scripts/propose_code.py` + `QuorumVerifier` meets the organization's risk tolerance for development proposals.
- **No compliance driver for Ed25519:** No auditor, regulator, or stakeholder requires cryptographic vote verification.
- **Operational simplicity wins:** The team prefers a single, maintained code path over maintaining two parallel pipelines (one dead).
- **No judge infrastructure:** There is no plan to provision key registries or collect 3 independent signed votes.
- **Fail-closed risk is unacceptable:** The risk of `safety_ok=False` defaulting blocking legitimate changes outweighs the security benefit.

### 5.3 Hybrid Approach: Optional High-Assurance Mode

A middle path is to **keep the strict pipeline defined but not wired by default**, exposed as an opt-in high-assurance mode:

- Keep `engine/development_orchestrator.py` and dependencies in the codebase (versioned, tested).
- `scripts/propose_code.py` gains a `--strict` flag that, when set, requires `--key-registry`, 3 signed `--vote` args, and `safety_ok`/`regression_ok` confirmation, then calls `run_development_cycle()`.
- Default behavior remains the permissive path.
- Strict-path tests are kept in a `tests/high_assurance/` directory and run in a separate CI job (allowed to be red until key infrastructure is provisioned).

This preserves the security design for future adoption without blocking the current permissive production path.

### 5.4 Additional Information Needed for the Final Call

Before deciding, the human decision-maker should answer:

1. **Who are the 3 judges?** Human SOC analysts? Automated agents? Where do their Ed25519 keys live?
2. **Who produces `safety_ok`/`regression_ok`?** Which deterministic gates run before `run_development_cycle`, and who owns them?
3. **Is there a compliance mandate?** Does Centene (or the target enterprise) require cryptographic attestation for AI-generated code changes?
4. **What is the merge path?** `run_development_cycle` stops at `PENDING_HUMAN_MERGE`. Who/what transitions to `MERGED`?
5. **Test suite policy:** Is a red test (`test_orchestrator_promotes_to_pending_human_merge`) acceptable in the interim, or must the suite be green before any change?

---

## 6. Resume Translation

### 6.1 Articulating Either Decision in Enterprise AI Security Interview Terms

**If you frame it as "We evaluated wiring vs. deletion and chose X":**

> "In soc-autopilot, I architected and evaluated a strict cryptographic development pipeline — Ed25519-signed 2-of-3 judge quorum, fail-closed safety/regression gates, and a state machine (GENERATED → PENDING_HUMAN_MERGE) that never auto-merges. The pipeline was defined but not wired to production. I led a trade-off analysis comparing wiring it in (higher assurance, key management overhead, fail-closed operational risk) versus adopting the existing permissive path as canonical. This is directly applicable to Senior Agentic AI / DevSecOps roles where you must balance cryptographic attestation against operational velocity."

**If you choose to wire it:**

> "I wired the strict cryptographic pipeline into the production proposal path, introducing Ed25519 key registry integration, fail-closed safety/regression gates, and a promotion state machine. I resolved the fail-closed default blocking issue by wiring gate producers to emit explicit `safety_ok`/`regression_ok` signals, and brought the test suite from red to green."

**If you choose to delete it:**

> "I conducted an architectural review of a strict cryptographic pipeline and recommended deleting it in favor of the existing permissive proposal path, because the operational overhead of key management and independent judge voting exceeded the marginal security benefit for our risk profile. This demonstrates judgment about when not to implement security controls — a key Senior DevSecOps competency."

### 6.2 Key Talking Points for Senior Agentic AI / DevSecOps Roles

| Talking point | Evidence from this analysis |
|---------------|------------------------------|
| **Fail-closed defaults** | `safety_ok=False`, `regression_ok=False` by default; hard veto blocks approval regardless of votes |
| **Cryptographic attribution** | Ed25519 signatures via `WorkerKeyRegistry` + `VoteValidator`; generator self-vote prevention |
| **State machine design** | `PromotionState` enum with explicit `TRANSITIONS` map; no skipped or backward transitions |
| **Human-in-the-loop boundary** | Pipeline stops at `PENDING_HUMAN_MERGE`; no auto-merge; human review remains authoritative |
| **Trade-off analysis** | Compared wiring vs. deletion across security depth, operational complexity, maintenance burden, compliance alignment |
| **Secure-by-default vs. operability** | Fail-closed design caused a test failure because callers didn't pass `safety_ok`/`regression_ok` — illustrates the operational cost of secure defaults |

### 6.3 How to Frame the Trade-Off as Demonstrating Architectural Judgment

The value is not in which option you pick, but in **how you analyze it**:

- You identified that a ~400-line strict pipeline existed but was never called — dead code that still needs maintenance.
- You quantified both paths: wiring cost (4-11 days, key infrastructure, test debt) vs. deletion cost (lost Ed25519 attribution, fail-closed gates, state machine).
- You proposed a hybrid (opt-in strict mode) as a risk-mitigating middle path.
- You listed the information needed to decide (judge identity, gate ownership, compliance mandate, merge path).
- You connected the technical decision to enterprise concerns: Centene-level compliance, SOC audit trails, separation of generator vs. approver.

This is exactly the kind of analysis a Senior Agentic AI Security Architect or DevSecOps lead is expected to produce: security-aware, operationally grounded, and decision-oriented.
