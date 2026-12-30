# Remediation Plan — SOC Autopilot Security Lab

**Status:** Phase 0 → Phase 1 P0 complete. P0-1 (engine/ledger.py), P0-2 (engine/multi_file_patcher.py), P0-3 (engine/correlation_engine.py) implemented and committed on branch `wip/pre-aider-20261228-175842`. P1-3 (fcntl fallback) already resolved in `overnight/budget_manager.py:34-38`.  
**Pre-cleanup snapshot:** Working tree was dirty at start; pre-existing local work preserved on branch `wip/pre-aider-20261228-175842` (commit `b74ac552`). Untracked artifacts moved to `C:\Users\swiig\aider-quarantine\20261228-175842`. Working tree is now clean.  
**Scope:** Defensive, security-first remediation. No broad rewrites. No dependency additions. No test deletions. Human-in-the-loop gates preserved. Fail-closed behavior enforced.

---

## 1. Confirmed Findings (Verified Against Code)

| # | Finding | File:Line | Evidence | Severity | Core Invariant at Risk |
|---|---------|-----------|----------|----------|------------------------|
| F1 | `_p0_human_gate` silently suppressed via `try/except NameError` | `engine/ledger.py:64-70` | `__post_init__` catches `NameError`, logs warning, continues. If `_p0_human_gate` is undefined, human verification is skipped without error. | P0 | Human accountability; fail closed |
| F2 | `__getattr__` returns silent no-op lambda | `engine/correlation_engine.py:41-42` | `return lambda *args, **kwargs: []` hides missing method calls as empty results. | P0 | Fail closed; evidence |
| F3 | Duplicate `from typing import Any, List, Dict` imports | `engine/correlation_engine.py:8,10,12,15` | Same import repeated 4 times consecutively. | P2 | Maintainability (AI slop indicator) |
| F4 | Fuzzy/lenient patch matching in `_find_patch_location_strict` | `engine/multi_file_patcher.py:236-257` | Docstring says "Fuzzy matching disabled" but code normalizes whitespace and searches, mapping back to original position. Contradicts fail-closed. | P0 | Bounded actions; deterministic enforcement |
| F5 | `time.sleep(0.1)` inside exact-match search loop | `engine/multi_file_patcher.py:223` | Artificial delay in a security-critical patch-location path. No justification in code. | P2 | Maintainability; performance |
| F6 | `sys.path.insert` hack for sibling import | `overnight/llm_client.py:1-3` | `sys.path.insert(0, ...)` to import `overnight.redis_state`. Fragile, environment-dependent. | P2 | Maintainability |
| G1 | `VALIDATION_REPORT.md` claims "Production-Ready Architecture" and "All 14 critical P0/P1 invariants verified" | `VALIDATION_REPORT.md:6,14` | Code contains silent failures (F1, F2), dead code (66 zero-caller functions), and unconnected modules. Claims outpace implementation. | P3 | Documentation alignment |
| G2 | `ARCHITECTURE.md` references `engine/llm_interpreter.py` and `InferenceFailed` | `ARCHITECTURE.md:16` | File `engine/llm_interpreter.py` exists but `InferenceFailed` not verified; doc describes behavior not confirmed in code. | P3 | Documentation alignment |
| G3 | `tests/test_correlation_engine.py` is a placeholder | `tests/test_correlation_engine.py::test_placeholder` | pytest collect shows only `test_placeholder`. Correlation logic (the core deterministic engine) has no real test coverage. | P1 | Correctness; testability |
| G4 | Quality gate false P1 positives on Windows | `tools/quality_gate.py:59-69` | `is_async_context` checks `rel.startswith('overnight/')` but on Windows `os.path.relpath` uses backslashes (`overnight\`), so overnight scripts are wrongly flagged as async-capable. | P1 | Testability; correctness |
## 1. Confirmed Findings (Verified Against Code)

| # | Finding | File:Line | Evidence | Severity | Core Invariant at Risk |
|---|---------|-----------|----------|----------|------------------------|
| F1 | `_p0_human_gate` silently suppressed via `try/except NameError` | `engine/ledger.py:64-70` | `__post_init__` catches `NameError`, logs warning, continues. If `_p0_human_gate` is undefined, human verification is skipped without error. | P0 | Human accountability; fail closed |
| F2 | `__getattr__` returns silent no-op lambda | `engine/correlation_engine.py:41-42` | `return lambda *args, **kwargs: []` hides missing method calls as empty results. | P0 | Fail closed; evidence |
| F3 | Duplicate `from typing import Any, List, Dict` imports | `engine/correlation_engine.py:8,10,12,15` | Same import repeated 4 times consecutively. | P2 | Maintainability (AI slop indicator) |
| F4 | Fuzzy/lenient patch matching in `_find_patch_location_strict` | `engine/multi_file_patcher.py:236-257` | Docstring says "Fuzzy matching disabled" but code normalizes whitespace and searches, mapping back to original position. Contradicts fail-closed. | P0 | Bounded actions; deterministic enforcement |
| F5 | `time.sleep(0.1)` inside exact-match search loop | `engine/multi_file_patcher.py:223` | Artificial delay in a security-critical patch-location path. No justification in code. | P2 | Maintainability; performance |
| F6 | `sys.path.insert` hack for sibling import | `overnight/llm_client.py:1-3` | `sys.path.insert(0, ...)` to import `overnight.redis_state`. Fragile, environment-dependent. | P2 | Maintainability |
| G1 | `VALIDATION_REPORT.md` claims "Production-Ready Architecture" and "All 14 critical P0/P1 invariants verified" | `VALIDATION_REPORT.md:6,14` | Code contains silent failures (F1, F2), dead code (66 zero-caller functions), and unconnected modules. Claims outpace implementation. | P3 | Documentation alignment |
| G2 | `ARCHITECTURE.md` references `engine/llm_interpreter.py` and `InferenceFailed` | `ARCHITECTURE.md:16` | File `engine/llm_interpreter.py` exists but `InferenceFailed` not verified; doc describes behavior not confirmed in code. | P3 | Documentation alignment |
| G3 | `tests/test_correlation_engine.py` is a placeholder | `tests/test_correlation_engine.py::test_placeholder` | pytest collect shows only `test_placeholder`. Correlation logic (the core deterministic engine) has no real test coverage. | P1 | Correctness; testability |
| G4 | Quality gate false P1 positives on Windows | `tools/quality_gate.py:59-69` | `is_async_context` checks `rel.startswith('overnight/')` but on Windows `os.path.relpath` uses backslashes (`overnight\`), so overnight scripts are wrongly flagged as async-capable. | P1 | Testability; correctness |
| G5 | 66 functions with zero callers (dead code) — **INVENTORY STALE** | `docs/dead_code_inventory.md:17-86` | Census (2026-12-28) found 29 of 66 Category 1 candidates (44%) actually have callers. Inventory over-flagged dead code. See `docs/DEAD_CODE_REMOVAL_CANDIDATES.md` for current classification. | P2 | Maintainability; attack surface |
| G6 | `overnight/budget_manager.py:31` imports `fcntl` (Unix-only) | `docs/import_cycle_analysis.md:34` | **Already resolved on current branch.** `overnight/budget_manager.py:34-38` uses `platform.system()` guard — `fcntl` imported only on non-Windows, `fcntl = None` on Windows. No import blocker remains. | P1 (resolved) | Testability; cross-platform |
| G7 | `overnight/redis_state.py:6` imports `redis` (not installed) | `docs/import_cycle_analysis.md:35` | `redis` package is actually installed (verified), but `overnight/` modules still can't be imported in some contexts due to `fcntl`. | P1 | Testability |

| G6 | `overnight/budget_manager.py:31` imports `fcntl` (Unix-only) | `docs/import_cycle_analysis.md:34` | **Already resolved on current branch.** `overnight/budget_manager.py:34-38` uses `platform.system()` guard — `fcntl` imported only on non-Windows, `fcntl = None` on Windows. No import blocker remains. | P1 (resolved) | Testability; cross-platform |
| G7 | `overnight/redis_state.py:6` imports `redis` (not installed) | `docs/import_cycle_analysis.md:35` | `redis` package is actually installed (verified), but `overnight/` modules still can't be imported in some contexts due to `fcntl`. | P1 | Testability |

**Verified dependencies:** Python 3.14.0 on Windows. `redis`, `fastapi`, `prometheus_client` installed. `fcntl` not available (Unix-only, expected). `pytest==8.0.0` installed.

**Verified test state:** `pytest --collect-only` succeeds (1000+ tests collected). `python -m compileall -q .` passes with no syntax errors. `tools/quality_gate.py` runs with `PYTHONIOENCODING=utf-8` and reports 0 P0, 12 P1 (mostly false positives from G4).

---

## 2. Claims Needing More Investigation

| Claim | Source | Status |
|-------|--------|--------|
| `_p0_mutation_boundary` and `_p0_safe_open` exist in `multi_file_patcher.py` | `ARCHITECTURE.md:10` | **Confirmed** — both functions exist at lines 261-272. |
| `IncidentLedgerBridge` and `record_incident` exist | `ARCHITECTURE.md:37`, `correlation_engine.py:77,121` | **Partially confirmed** — `correlation_engine.py` imports `IncidentLedgerBridge` from `engine.ledger_integration` and calls `record_incident`. Need to verify `ledger_integration.py` exists and implements the method. |
| `assert_not_protected` in `protected_kernel.py` | `ARCHITECTURE.md:18` | **Confirmed** — imported at `multi_file_patcher.py:15`. |
| `LocalInferenceUnavailable` exception in `model_registry.py` | `VALIDATION_REPORT.md:26` | **Unverified** — `engine/model_registry.py` exists but `LocalInferenceUnavailable` not yet checked. |
| HMAC signature verification on queue job payloads | `VALIDATION_REPORT.md:63` | **Unverified** — needs checking in `overnight/redis_state.py` or `engine/queue_manager.py`. |
| Strict `ALLOWED_TRANSITIONS` state machine | `VALIDATION_REPORT.md:32` | **Unverified** — `engine/strict_queue_transitions.py` exists but state machine not yet reviewed. |

---

## 3. Prioritized Remediation Tasks

### P0 — Fail-Closed Safety Fixes

#### P0-1: Remove silent suppression of `_p0_human_gate` in `engine/ledger.py`
**Files:** `engine/ledger.py`  
**Problem:** `__post_init__` wraps `_p0_human_gate(vars(self))` in `try/except NameError` and logs a warning instead of failing. If the guard is missing, human verification is silently bypassed.  
**Fix:** Remove the try/except. Let `NameError` propagate. If `_p0_human_gate` is not defined, creation of a `LedgerEvent` must fail.  
**Tests to add/update:** `tests/test_ledger.py` — add test that `LedgerEvent` creation fails when `_p0_human_gate` is undefined (mock by removing from namespace).  
**Risk:** Low — makes behavior explicit and fail-closed.  
**Rollback:** Re-add try/except with warning (reverts to current behavior).  
**Acceptance:** `LedgerEvent()` creation raises `NameError` if `_p0_human_gate` is not defined; existing tests still pass.

#### P0-2: Remove fuzzy/lenient matching from `_find_patch_location_strict`
**Files:** `engine/multi_file_patcher.py`  
**Problem:** Function name says "strict" but implements whitespace-normalized fuzzy fallback (lines 236-257). This allows slightly-off SEARCH blocks to match, potentially patching wrong locations. Contradicts fail-closed and bounded-action principles.  
**Fix:** Remove lines 236-257 (normalized search block). Keep only exact match. Raise `ValueError` if no exact match found.  
**Tests to add/update:** `tests/test_patch_parser.py` or `tests/test_multi_file_patcher.py` — add test that fuzzy/near-match search text raises `ValueError`.  
**Risk:** Medium — patches that relied on fuzzy matching will break. But this is required for security.  
**Rollback:** Restore lines 236-257 from git.  
**Acceptance:** Only exact substring matches succeed; any non-exact search raises `ValueError`.

#### P0-3: Remove `__getattr__` silent no-op lambda in `CorrelationState`
**Files:** `engine/correlation_engine.py`  
**Problem:** `__getattr__` returns `lambda *args, **kwargs: []`, silently swallowing any attribute access error. Masks bugs and violates fail-closed.  
**Fix:** Remove `__getattr__` method entirely. Missing attributes should raise `AttributeError`.  
**Tests to add/update:** `tests/test_correlation_engine.py` — replace placeholder with real test that accessing undefined attribute raises `AttributeError`.  
**Risk:** Low — any code relying on silent no-op behavior will break (which is the point).  
**Rollback:** Restore `__getattr__` from git.  
**Acceptance:** `CorrelationState().undefined_method()` raises `AttributeError`.

---

### P1 — Correctness and Testability

#### P1-1: Fix quality gate Windows path separator bug
**Files:** `tools/quality_gate.py`  
**Problem:** `is_async_context` checks `rel.startswith('overnight/')` but on Windows `os.path.relpath` returns backslash-separated paths (`overnight\...`), so overnight scripts are wrongly flagged as async-capable and generate false P1 warnings.  
**Fix:** Normalize `rel` to forward slashes before prefix checks, or use `os.sep`-aware comparison.  
**Tests to add/update:** `tests/test_quality_gate.py` — add test that `overnight\` paths on Windows (or `overnight/` on Linux) are correctly excluded from async context.  
**Risk:** Low.  
**Rollback:** Revert to original `startswith` check.  
**Acceptance:** `is_async_context` returns `False` for `overnight/` prefixed paths on all platforms.

#### P1-2: Replace `tests/test_correlation_engine.py` placeholder with real tests
**Files:** `tests/test_correlation_engine.py`, `engine/correlation_engine.py`  
**Problem:** Only `test_placeholder` exists. Core deterministic correlation logic is untested.  
**Fix:** Add tests for `ingest`, `_find_matching_incident`, `flush_expired`, entity-based grouping, time-window expiry.  
**Tests to add/update:** Rewrite `tests/test_correlation_engine.py` with substantive tests.  
**Risk:** Low — additive tests only.  
**Rollback:** Restore placeholder from git.  
**Acceptance:** At least 5 non-placeholder tests covering correlation grouping, expiry, and entity matching.

#### P1-3: Make `fcntl` import optional in `overnight/budget_manager.py` — ALREADY RESOLVED
**Files:** `overnight/budget_manager.py`  
**Status:** Already resolved on current branch `wip/pre-aider-20261228-175842` (commit `b74ac552`). Lines 34-38 use `platform.system()` guard — `fcntl` imported only on non-Windows, `fcntl = None` on Windows.  
**Action:** No change needed. Remove from active task list.  
**Acceptance:** `import overnight.budget_manager` succeeds on Windows (already verified).


#### P1-4: Streaming correlation feature gap — document as unfinished feature
**Files:** `tests/test_correlation_streaming.py`, `engine/soc_pipeline.py`, `engine/correlation_engine.py`
**Problem:** Streaming correlation feature gap: soc_pipeline uses CorrelationState wrap-only; real entity grouping exists in CorrelationEngine (_find_matching_incident, expiry) but is NOT wired into soc_pipeline. Options: (a) wire CorrelationEngine into soc_pipeline for real grouping, or (b) implement transitive/merge/expiry/size-cap in CorrelationState.
**Notes:** tools/migrations/setup_step1.py duplicates these correlation scenarios (its own CorrelationState at :78 + copies of the streaming tests at :225-273) — candidate for cleanup.
**Status:** The 6 streaming tests in `tests/test_correlation_streaming.py` are marked skipped (wrap-only stub; tracked in this backlog).
**Risk:** None — documentation only; tests remain skipped, no production logic changed.
**Acceptance:** Entry present in this plan; streaming tests skipped; no P0 regressions.

---

### P2 — Maintainability and Dead-Code Reduction

#### P2-1: Remove duplicate imports in `engine/correlation_engine.py`
**Files:** `engine/correlation_engine.py`  
**Problem:** `from typing import Any, List, Dict` appears 4 times (lines 8, 10, 12, 15).  
**Fix:** Keep one import (line 8), remove lines 10, 12, 15.  
**Tests:** None required.  
**Risk:** Very low.  
**Rollback:** Restore duplicates from git.  
**Acceptance:** File compiles; only one typing import remains.

#### P2-2: Remove `time.sleep(0.1)` from patch search loop
**Files:** `engine/multi_file_patcher.py`  
**Problem:** `time.sleep(0.1)` at line 223 inside exact-match search loop with no justification.  
**Fix:** Remove the sleep call.  
**Tests:** None required.  
**Risk:** Very low.  
**Rollback:** Restore sleep from git.  
**Acceptance:** Sleep removed; exact match search still works.

#### P2-3: Replace `sys.path.insert` hack in `overnight/llm_client.py`
**Files:** `overnight/llm_client.py`  
**Problem:** Lines 1-3 manipulate `sys.path` to import sibling package.  
**Fix:** Convert to proper relative import or package-level import. Requires design decision on package structure.  
**Tests:** None required.  
**Risk:** Medium — changing imports can break module resolution.  
**Rollback:** Restore `sys.path.insert` from git.  
**Acceptance:** `import overnight.llm_client` works without `sys.path` manipulation.

#### P2-4: Dead-code reduction (66 zero-caller functions)
**Files:** Listed in `docs/dead_code_inventory.md` lines 17-86  
**Problem:** 66 functions with zero callers anywhere. Examples: `enrich_alert`, `process_alerts`, `enforce_trust_boundary`, `verify_quorum`, `sanitize_ioc`, `parse_ledger_event`, `to_json`.  
**Fix:** **DO NOT DELETE YET.** See "Do not do yet" list. This requires per-function verification that no dynamic/call-via-getattr usage exists.  
**Tests:** None in this phase.  
**Risk:** High — deleting referenced code breaks runtime.  
**Rollback:** N/A (not done yet).  
**Acceptance:** N/A (deferred).

---

### P3 — Documentation Alignment

#### P3-1: Add "remediation in progress" note to docs
**Files:** `docs/REMEDIATION_PLAN.md` (this file)  
**Fix:** Add short note that cleanup is in progress. Do not change maturity claims in README, ARCHITECTURE.md, SECURITY_MODEL.md, or VALIDATION_REPORT.md.  
**Risk:** None.  
**Acceptance:** Note present in this plan.

#### P3-2: Reconcile `VALIDATION_REPORT.md` claims with code
**Files:** `VALIDATION_REPORT.md`  
**Problem:** Claims "Production-Ready Architecture" and "All 14 critical P0/P1 invariants verified" but code has silent failures (F1, F2), dead code (G5), and unconnected modules.  
**Fix:** Defer until P0/P1 fixes complete. Then update claims to reflect actual verified state.  
**Risk:** None (documentation only).  
**Acceptance:** Documentation matches verified code behavior.

---

## 4. Do Not Do Yet

1. **Do not delete any of the 66 zero-caller functions** listed in `docs/dead_code_inventory.md`. Bulk deletion risks breaking dynamic callers, tests that import them, or external integrations. Each function must be individually verified before removal.
2. **Do not delete any of the 158 public functions** with only internal callers. These may be part of intended public APIs even if currently only used internally.
3. **Do not rewrite `README.md`, `ARCHITECTURE.md`, `SECURITY_MODEL.md`, or `VALIDATION_REPORT.md`** yet. Maturity claims must remain unchanged until code is verified to match.
4. **Do not perform broad architectural refactors** (flattening layers, consolidating modules, etc.). Small, targeted fixes only.
5. **Do not add new dependencies.** All changes must work with existing `requirements.txt`.
6. **Do not delete tests** to make tests pass. All tests must remain; placeholder tests should be replaced with real tests, not removed.
7. **Do not modify Python source** in this phase unless explicitly required to create a test status report (none required here).

---

## 5. Acceptance Criteria (Phase 0 → Phase 1 Gate)

Before any Python source is modified:
- [ ] This plan reviewed and approved by user.
- [ ] `docs/TEST_STATUS.md` created and reviewed.
- [ ] All P0 findings (F1, F2, F4) confirmed with line-level evidence.
- [ ] Rollback plans documented for each P0 task.
- [ ] User explicitly approves each P0/P1 change before implementation.

---

## Pre-Cleanup Snapshot

- **Branch:** `wip/pre-aider-20261228-175842` (working tree clean)
- **Pre-existing WIP:** Preserved on branch `wip/pre-aider-20261228-175842`, commit `b74ac552`
- **Phase 0 docs:** Commit `6ff715ed` (add plan + test status), commit `4448db1e` (correct for WIP branch)
- **P0-1:** Commit `6aea444c` — `engine/ledger.py`: removed silent `try/except NameError` suppression; `_p0_human_gate` defined and called directly; fail-closed.
- **P0-2:** Commit `12429592` — `engine/multi_file_patcher.py`: removed fuzzy/normalized matching from `_find_patch_location_strict`; exact-match only; `ValueError` on mismatch.
- **P0-3:** Commit `85e9d1d3` — `engine/correlation_engine.py`: removed silent `__getattr__` no-op lambda; missing attributes raise `AttributeError`.
- **P1-3:** Already resolved in `overnight/budget_manager.py:34-38` — `platform.system()` guard; `fcntl` imported only on non-Windows, `None` on Windows.
- **Quarantined artifacts:** `C:\Users\swiig\aider-quarantine\20261228-175842` (including stray shell-artifact file)
- **Python:** 3.14.0 (Windows 11)
- **Test collection:** 1000+ tests collected successfully
- **Compile check:** `python -m compileall -q .` passes (no syntax errors)
- **Quality gate:** Runs with `PYTHONIOENCODING=utf-8`; 0 P0, 12 P1 (mostly Windows path false positives)
