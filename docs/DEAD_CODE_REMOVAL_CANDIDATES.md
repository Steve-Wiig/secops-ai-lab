# Dead Code Removal Candidates — Census Results

**Generated:** 2026-12-28 (Phase 3 override-aware re-verification)  
**Source inventory:** docs/dead_code_inventory.md (generated 2026-11-15, STALE)  
**Scope:** Category 1 — 66 functions flagged as "zero callers anywhere"  
**Method:** Searched all Python source files (engine/, overnight/, tools/, orchestrator/, contracts/, tests/, scripts/, tools/web_ui/, tools/migrations/, tools/diagnostics/) AND all non-Python tracked files (HTML, JS, MD, shell, JSON, YAML, TOML) for caller/string references to each function name.

---

## ⚠️ Phase 3 Correction: String References Found in Non-Python Files

During Phase 3 override-aware re-verification, **5 additional candidates** were found to have string references in non-Python tracked files (`docs/generated/RUNTIME_TRACE.txt`, `overnight/reviews/MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md`). These were previously classified as SAFE_TO_DELETE but are reclassified to **NEEDS_REVIEW**:

| Function | File:Line | String Reference Found | Reason |
|----------|-----------|----------------------|--------|
| `quick_generate` | `overnight/llm_client.py:1092` | `docs/generated/RUNTIME_TRACE.txt:544`, `overnight/reviews/MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:1210` | Module mentioned in trace docs |
| `quick_critique_loop` | `overnight/llm_client.py:1097` | `overnight/reviews/MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:1215` | Module mentioned in trace docs |
| `get_fallback_status` | `overnight/llm_client.py:1103` | `docs/generated/RUNTIME_TRACE.txt:2513`, `overnight/reviews/MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:1221` | Module mentioned in trace docs |
| `wait_if_needed_model_aware` | `overnight/budget_manager.py:280` | `docs/generated/RUNTIME_TRACE.txt:2550` | Module mentioned in trace docs |
| `set_default_pool_factory` | `orchestrator/context_stitcher.py:267` | `docs/generated/RUNTIME_TRACE.txt:3047` | Module mentioned in trace docs |

Per census rules: **any string reference in non-Python files → NEEDS_REVIEW.**

---

## Key Finding: Inventory is Stale

Of the 66 Category 1 candidates listed in the inventory, **29 (44%) actually have callers** — primarily in test files, CLI scripts, runtime modules, or internal module usage. The inventory over-flagged dead code.

After Phase 3 override-aware re-verification, additional reclassifications were made:
- **1 candidate** is a `logging.Formatter.formatTime` override (KEEP_FRAMEWORK_OVERRIDE) — deleting it silently reverts logging to local time.
- **8 candidates** have string references in generated/runtime docs (RUNTIME_TRACE.txt, MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md, REMEDIATION_LOG.txt) → NEEDS_REVIEW.
- **1 candidate** (`to_json`) is a thin `json.dumps(to_dict())` wrapper with no caller → DUPLICATE (replaceable, not a genuine gap).

---

## Classification Summary

| Classification | Count | Action |
|---------------|-------|--------|
| SAFE_TO_DELETE | 5 | No callers anywhere; benign internal helpers; no security/verification/traceability role; no framework override; no string references |
| INTEGRATION_GAP | 10 | Control/gate/validator/serializer/cleanup helper written but never wired; keep code, document gap |
| DUPLICATE | 1 | Thin wrapper with equivalent inline pattern that IS called elsewhere; replaceable dead code |
| NEEDS_REVIEW | 40 | Has callers (29 from inventory) + 3 dynamic-dispatch ambiguity + 8 string-ref ambiguity; requires human review |
| KEEP_FRAMEWORK_OVERRIDE | 1 | Overrides stdlib/framework base method; called by framework, not repo code |
| KEEP_ENTRYPOINT | 8 | Web route handlers or CLI entrypoint; do not delete |
| STALE_INVENTORY | 1 | Function does not exist in codebase |

Total: 5 + 10 + 1 + 40 + 1 + 8 + 1 = 66 ✓

---

## engine/ — Zero-Caller Candidates

### SAFE_TO_DELETE

| Function | File:Line | Evidence | Proposed Action |
|----------|-----------|----------|-----------------|
| `enrich_alert` | `engine/alert_enrichment.py:87` | Method on `AlertEnrichmentService` (no base class). Only definition found. Zero callers in any .py file. No test references. No dynamic-dispatch usage. Not a security/verification/traceability control. Not a framework override. No string references in non-Python files. | Delete |

### INTEGRATION_GAP — Keep Code, Document Unwired Control

| Function | File:Line | Control Type | Evidence | Gap | Proposed Action |
|----------|-----------|--------------|----------|-----|-----------------|
| `sanitize_input` | `engine/writeback/so_cases.py:126` | Sanitizer / validator | SHA-256 hashing sanitizer; zero callers; no doc claims enforcement | Should be wired into SO Cases intake path before data is written to ledger | Keep — add backlog entry to wire into intake |
| `transition_state` | `engine/reasoning_ledger.py:138` | State-machine validator | Enforces `ALLOWED_TRANSITIONS` (PROPOSED→VALIDATING→SHADOW_RUNNING→TESTING→AWAITING_APPROVAL→MERGED/REJECTED→APPLIED→ARCHIVED); zero callers; VALIDATION_REPORT.md lists strict state machine as "not yet enforced" | Should be used by queue transition logic instead of direct status mutation | Keep — add backlog entry to wire into queue state transitions |
| `set_correlation_id` | `engine/observability.py:44` | Traceability control | Sets correlation ID for current thread; zero callers; `correlation_context` and `correlate` decorator exist but don't call this directly | Should be called by ingress handlers to set correlation IDs at request entry | Keep — add backlog entry to wire at API ingress |
| `measure_latency` | `engine/observability.py:315` | Telemetry control | Context manager to observe elapsed time on histogram; zero callers | Should be used around LLM calls, patch operations, and queue processing for latency SLIs | Keep — add backlog entry to wire at critical paths |
| `get_pending_events` | `engine/intake_eve.py:393` | Queue retrieval control | Retrieves pending events from triage_queue; zero callers; note at line 413 says `lease_event` and `complete_event` were removed | Should be used by the queue consumer loop to fetch pending events | Keep — add backlog entry to wire into queue consumer |
| `_close_cursor_safely` | `engine/hash_chain_sealer.py:243` | Resource-cleanup control | Closes DB cursor with fail-closed error handling; zero callers | Should be used in `finally` blocks wherever cursors are opened | Keep — add backlog entry to wire into cursor usage |

### DUPLICATE — Replaceable Dead Code

| Function | File:Line | Reasoning | Proposed Action |
|----------|-----------|-----------|-----------------|
| `to_json` | `engine/ledger.py:93` | Calls `json.dumps(self.to_dict())`. No caller anywhere. Equivalent inline `json.dumps(...)` IS used in `tools\pi_redis_ingestor.py:69` for JSONL writes. Thin wrapper, trivially replaceable. | Delete (safe, no security role) |

### NEEDS_REVIEW (Dynamic-Dispatch Ambiguity)

| Function | File:Line | Ambiguity Found | Proposed Action |
|----------|-----------|-----------------|-----------------|
| `with_db` | `engine/intake_eve.py:94` | Referenced in `overnight/fix_backlog.json:744-745` as a decorator with overlapping functionality needing consolidation | Keep — consolidate with `execute_with_connection` per backlog suggestion |
| `execute_with_connection` | `engine/intake_eve.py:139` | Referenced in `overnight/fix_backlog.json:744-745` as a decorator with overlapping functionality needing consolidation | Keep — consolidate with `with_db` per backlog suggestion |
| `parse_changelog_hashes` | `tools/changelog_completeness_check.py:157` | Referenced in `overnight/fix_backlog.json:4359` as a function kept for "backward compatibility with tests" | Keep — backward compatibility with test suite |

### NEEDS_REVIEW (Has Callers — Inventory Incorrect)

| Function | File:Line | Callers Found | Proposed Action |
|----------|-----------|---------------|-----------------|
| `health_gemini` | `engine/consensus_gate.py:157` | Called from `engine/observability.py:540-541` | Keep — has caller |
| `run_development_cycle` | `engine/development_orchestrator.py:73` | Called from `engine/pfsense_block_proposal.py`, `scripts/propose_code.py`, `tests/test_development_orchestrator.py`, `tests/test_pfsense_block_proposal.py`, `tests/test_soc_pipeline_integration.py` | Keep — has callers |
| `evaluate_worker_proposal` | `engine/development_worker_pipeline.py:95` | Called from `tests/pipeline/test_development_worker_pipeline.py`, `tests/pipeline/test_development_worker_lifecycle.py` | Keep — test callers |
| `clear_cache` | `engine/enrichment_scheduler.py:413` | Called from `tests/test_enrichment_batch_quota.py` | Keep — test caller |
| `update_quota` | `engine/enrichment_scheduler.py:471` | Called from `tests/test_enrichment_scheduler.py` | Keep — test caller |
| `_check_batch_quota` | `engine/enrichment_scheduler.py:527` | Called from `tests/test_enrichment_batch_quota.py` | Keep — test caller |
| `execute_worker_in_isolation` | `engine/isolated_worker_runner.py:16` | Called from `tests/test_isolated_worker_runner.py`, `tests/test_phase4_boundaries.py` | Keep — test callers |
| `parse_ledger_event` | `engine/ledger.py:98` | Called from `tests/test_ledger.py`, `tests/test_ledger_timestamp_integrity.py`, `tests/test_ledger_normalization.py`, `tests/test_adversarial.py` | Keep — test callers |
| `fingerprint_failure` | `engine/memory_store.py:261` | Called from `tests/test_memory_store.py` | Keep — test caller |
| `append_failure` | `engine/memory_store.py:286` | Called from `tests/test_memory_store.py` | Keep — test caller |
| `load_failures` | `engine/memory_store.py:306` | Called from `tests/test_memory_store.py` | Keep — test caller |
| `find_matching_failures` | `engine/memory_store.py:319` | Called from `tests/test_memory_store.py` | Keep — test caller |
| `_find_patch_location_strict` | `engine/multi_file_patcher.py:200` | Called from `tests/test_mutation_boundary.py`, `tests/test_multi_file_patcher.py` | Keep — test callers |
| `process_llm_patch` | `engine/patch_parser.py:301` | Called from `tests/test_patch_parser.py` | Keep — test caller |
| `approve_job` | `engine/queue_manager.py:244` | Called from `tests/test_p0_queue_approval.py` | Keep — test caller |
| `_enforce_approval` | `engine/queue_manager.py:518` | Called from `tests/test_p0_queue_approval.py` | Keep — test caller |
| `complete_job` | `engine/queue_manager.py:537` | Called from `tests/test_integration_sanitization_to_queue.py` | Keep — test caller |
| `verify_quorum` | `engine/quorum_verifier.py:24` | Called from `scripts/propose_code.py:242` | Keep — CLI caller |
| `parse_sigma_rule` | `engine/sigma_parser.py:15` | Called from `tests/test_sigma_parser.py` | Keep — test caller |
| `export_to_splunk` | `engine/sigma_parser.py:62` | Called from `tests/test_splunk_export.py` | Keep — test caller |
| `export_to_elastic` | `engine/sigma_parser.py:90` | Called from `tests/test_elastic_export.py` | Keep — test caller |
| `validate_sigma_syntax` | `engine/sigma_parser.py:119` | Called from `tests/test_sigma_validation.py` | Keep — test caller |
| `process_alerts` | `engine/soc_pipeline.py:25` | Called from `tests/test_writeback_authorization.py`, `tests/test_e2e_comprehensive.py` | Keep — test callers |
| `enforce_trust_boundary` | `engine/trust_boundary.py:37` | Called from `engine/triage_worker.py:658`, `engine/slm_triage_worker.py:279`, `tests/test_triage_worker.py` | Keep — runtime callers |
| `is_valid_for_candidate` | `engine/worker_vote_contract.py:24` | Called from `tests/test_worker_vote_contract.py` | Keep — test caller |
| `create_adapter` | `engine/writeback/thehive.py:480` | Called from `engine/soc_triage_pipeline.py:190`, `tests/test_soc_triage_pipeline.py`, `tests/test_soc_pipeline_integration.py` | Keep — runtime caller |

### engine/ — Stale Inventory

| Function | File:Line | Issue |
|----------|-----------|-------|
| `issue_writeback_authorization` | `engine/writeback/authorization.py:69` | Function does not exist at this location. File contains `create_authorization` (line 47) and `parse_writeback_authorization` (line 73) but no `issue_writeback_authorization`. `docs/unwired_controls_verdict.md` incorrectly claims it is a duplicate alias of `create_authorization`; the actual alias in code is `WritebackAuthorization = Authorization` (line 114). Inventory entry is stale and the referencing verdict doc is incorrect. |

---

## overnight/ — Zero-Caller Candidates

### SAFE_TO_DELETE

| Function | File:Line | Evidence | Proposed Action |
|----------|-----------|----------|-----------------|
| `get_last_auto_fix_outcome` | `overnight/self_improver.py:1222` | Module-level function. Only definition found. Zero callers in any .py file. No string references. Returns `_AUTO_FIX_LAST_OUTCOME`. | Delete |

### INTEGRATION_GAP — Keep Code, Document Unwired Control

| Function | File:Line | Control Type | Evidence | Gap | Proposed Action |
|----------|-----------|--------------|----------|-----|-----------------|
| `verify_task` | `overnight/verifier.py:55` | Verification gate | Multi-check verifier (syntax, imports, exit codes, secrets, min length); zero callers | Should be called by the autonomous development loop before promoting fixes | Keep — add backlog entry to wire into promotion pipeline |
| `_legacy_store_proven_fix_disabled` | `overnight/self_improver.py:784` | Security guardrail | Explicitly disabled legacy path; raises RuntimeError if called directly; documents the intended `write_proven_fix()` + MERGED path | Should be referenced by the promotion state machine as the blocked path | Keep — add backlog entry to reference in promotion state machine |
| `_call_local_slm_fallback` | `overnight/self_improver.py:2234` | Fallback LLM control | Calls sandboxed 1.5B model on port 11435 with 15s timeout; zero callers | Should be wired as fallback when primary LLM is unavailable | Keep — add backlog entry to wire into LLM client fallback path |
| `_classify_and_route_local` | `overnight/self_improver.py:2219` | Routing/classification control | Deterministic keyword classifier for local SLM routing; zero callers | Should be used by the advisory router to route simple tasks to local model | Keep — add backlog entry to wire into advisory router |

### NEEDS_REVIEW (String Reference in Non-Python Files)

| Function | File:Line | String Reference | Proposed Action |
|----------|-----------|-----------------|-----------------|
| `_oldest_in_window` | `overnight/budget_manager.py:353` | Referenced in `docs\generated\RUNTIME_TRACE.txt:2571` | Keep — string reference found; participates in sliding-window rate-limit accounting |
| `_groq_suggested_wait` | `overnight/llm_client.py:584` | Referenced in `docs\generated\RUNTIME_TRACE.txt:456` and `overnight\reviews\MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:887` | Keep — string references found |
| `get_backlog_size` | `overnight/redis_state.py:97` | Referenced in `REMEDIATION_LOG.txt:139` ("Backlog operations (add_to_backlog, pop_from_backlog, get_backlog_size) also protected by _local_lock") | Keep — string reference found |
| `wait_if_needed_model_aware` | `overnight/budget_manager.py:280` | Referenced in `docs\generated\RUNTIME_TRACE.txt:2550` | Keep — string reference found; model-aware wait for Groq rate limiting |
| `quick_generate` | `overnight/llm_client.py:1092` | Referenced in `docs\generated\RUNTIME_TRACE.txt:544` and `overnight\reviews\MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:1210` | Keep — string references found |
| `quick_critique_loop` | `overnight/llm_client.py:1097` | Referenced in `overnight\reviews\MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:1215` | Keep — string reference found |
| `get_fallback_status` | `overnight/llm_client.py:1103` | Referenced in `docs\generated\RUNTIME_TRACE.txt:2513` and `overnight\reviews\MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:1221` | Keep — string references found |

### NEEDS_REVIEW (Has Callers — Inventory Incorrect)

None additional beyond those listed above.

---

## tools/ — Zero-Caller Candidates

### SAFE_TO_DELETE

| Function | File:Line | Evidence | Proposed Action |
|----------|-----------|----------|-----------------|
| `scan_for_iocs` | `tools/ioc_scanner.py:3` | Module-level function. Only definition found. Zero callers in any .py file or non-Python file. No `__main__` block, no argparse, no console-script registration. Is the only function in the module. Toy IOC scanner (digit+dot pattern match). **Note:** Removing security tooling from a security research lab requires explicit human justification. | Delete |

### KEEP_FRAMEWORK_OVERRIDE — Do Not Delete

| Function | File:Line | Enclosing Class | Bases | Framework Method Overridden | Reason |
|----------|-----------|-----------------|-------|---------------------------|--------|
| `formatTime` | `tools/queue_backpressure_check.py:29` | `UTCFormatter` | `logging.Formatter` | `logging.Formatter.formatTime(record, datefmt)` | Called by stdlib `logging.Formatter.format()` via `self.formatTime`. Zero in-repo callers is expected. Deleting silently reverts logging to local time — evidence-integrity regression. |

### NEEDS_REVIEW (Dynamic-Dispatch Ambiguity)

| Function | File:Line | Ambiguity Found | Proposed Action |
|----------|-----------|-----------------|-----------------|
| `parse_changelog_hashes` | `tools/changelog_completeness_check.py:157` | Referenced in `overnight/fix_backlog.json:4359` as a function kept for "backward compatibility with tests" | Keep — backward compatibility with test suite |

### KEEP_ENTRYPOINT

| Function | File:Line | Entry Point Type | Proposed Action |
|----------|-----------|------------------|-----------------|
| `get_home` | `tools/web_ui/server.py:66` | FastAPI `@app.get("/")` route handler | Keep — web entrypoint |
| `toggle_pause` | `tools/web_ui/server.py:90` | FastAPI `@app.post("/api/pause")` route handler | Keep — web entrypoint |
| `add_backlog` | `tools/web_ui/server.py:113` | FastAPI `@app.post("/api/backlog")` route handler | Keep — web entrypoint |
| `remove_backlog` | `tools/web_ui/server.py:130` | FastAPI `@app.delete("/api/backlog")` route handler | Keep — web entrypoint |
| `get_logs` | `tools/web_ui/server.py:147` | FastAPI `@app.get("/api/logs")` route handler | Keep — web entrypoint |
| `download_logs` | `tools/web_ui/server.py:164` | FastAPI route handler | Keep — web entrypoint |
| `stream_logs` | `tools/web_ui/server.py:280` | FastAPI route handler | Keep — web entrypoint |

---

## orchestrator/ — Zero-Caller Candidates

### SAFE_TO_DELETE

| Function | File:Line | Evidence | Proposed Action |
|----------|-----------|----------|-----------------|
| `reset_default_pool` | `orchestrator/context_stitcher.py:273` | Module-level function. Only definition found. Zero callers in any .py file. No string references. Not a framework override. | Delete |
| `initialize_schema` | `orchestrator/model_registry.py:113` | Method on `ModelRegistryClient` (no base class). Only definition found. Zero callers in any .py file. No string references. | Delete |

### NEEDS_REVIEW (String Reference in Non-Python Files)

| Function | File:Line | String Reference | Proposed Action |
|----------|-----------|-----------------|-----------------|
| `set_default_pool_factory` | `orchestrator/context_stitcher.py:267` | Referenced in `docs\generated\RUNTIME_TRACE.txt:3047` | Keep — string reference found |

### NEEDS_REVIEW (Has Callers — Inventory Incorrect)

| Function | File:Line | Callers Found | Proposed Action |
|----------|-----------|---------------|-----------------|
| `verify_integrity` | `orchestrator/model_registry.py:242` | Called internally from `orchestrator/model_registry.py:223` (`self.verify_integrity(...)`) | Keep — internal caller |

### KEEP_ENTRYPOINT

| Function | File:Line | Entry Point Type | Proposed Action |
|----------|-----------|------------------|-----------------|
| `run_all_health_checks` | `engine/observability.py:512` | Called from `tools/healthcheck.py:93` (CLI entrypoint) | Keep — CLI entrypoint |

---

## contracts/ — Zero-Caller Candidates

None. No Category 1 candidates in `contracts/`.

---

## Task A — Override/Callback Sweep (All Phase-2 SAFE_TO_DELETE Candidates, Re-verified)

Each candidate was checked for framework/base-class method overrides:

| Candidate | File:Line | Enclosing Class | Class Bases | Is Framework Override? | String Ref? | Final Disposition |
|-----------|-----------|-----------------|-------------|------------------------|-------------|-------------------|
| `enrich_alert` | `engine/alert_enrichment.py:87` | `AlertEnrichmentService` | (none) | No | No | SAFE_TO_DELETE |
| `wait_if_needed_model_aware` | `overnight/budget_manager.py:280` | `APIBudgetManager` | (none) | No | **YES** (`RUNTIME_TRACE.txt:2550`) | → NEEDS_REVIEW |
| `_oldest_in_window` | `overnight/budget_manager.py:353` | `APIBudgetManager` | (none) | No | **YES** (`RUNTIME_TRACE.txt:2571`) | → NEEDS_REVIEW |
| `_groq_suggested_wait` | `overnight/llm_client.py:584` | module-level | N/A | No | **YES** (`RUNTIME_TRACE.txt:456`, `MASTER_DOC:887`) | → NEEDS_REVIEW |
| `quick_generate` | `overnight/llm_client.py:1092` | module-level | N/A | No | **YES** (`RUNTIME_TRACE.txt:544`, `MASTER_DOC:1210`) | → NEEDS_REVIEW |
| `quick_critique_loop` | `overnight/llm_client.py:1097` | module-level | N/A | No | **YES** (`MASTER_DOC:1215`) | → NEEDS_REVIEW |
| `get_fallback_status` | `overnight/llm_client.py:1103` | module-level | N/A | No | **YES** (`RUNTIME_TRACE.txt:2513`, `MASTER_DOC:1221`) | → NEEDS_REVIEW |
| `get_backlog_size` | `overnight/redis_state.py:97` | `SwarmState` | (none) | No | **YES** (`REMEDIATION_LOG.txt:139`) | → NEEDS_REVIEW |
| `get_last_auto_fix_outcome` | `overnight/self_improver.py:1222` | module-level | N/A | No | No | SAFE_TO_DELETE |
| `scan_for_iocs` | `tools/ioc_scanner.py:3` | module-level | N/A | No | No | SAFE_TO_DELETE |
| `formatTime` | `tools/queue_backpressure_check.py:29` | `UTCFormatter` | `logging.Formatter` | **YES** — `logging.Formatter.formatTime` | No | KEEP_FRAMEWORK_OVERRIDE |
| `set_default_pool_factory` | `orchestrator/context_stitcher.py:267` | module-level | N/A | No | **YES** (`RUNTIME_TRACE.txt:3047`) | → NEEDS_REVIEW |
| `reset_default_pool` | `orchestrator/context_stitcher.py:273` | module-level | N/A | No | No | SAFE_TO_DELETE |
| `initialize_schema` | `orchestrator/model_registry.py:113` | `ModelRegistryClient` | (none) | No | No | SAFE_TO_DELETE |

No candidate matched `__enter__`/`__exit__`, `__post_init__`, `setUp`/`tearDown`, `pytest_*`, `do_GET`/`do_POST`, or any FastAPI/Pydantic base-class method.

---

## Task B — Pilot Candidate Re-examination

### `scan_for_iocs` (tools/ioc_scanner.py:3)
- Module-level function; the **only function in the module**.
- No `__main__` block, no `argparse`, no `console_scripts`/`entry_points` registration (no setup.py/pyproject.toml/setup.cfg exist in repo).
- Not an entrypoint. Deleting it would leave `tools/ioc_scanner.py` containing only `from typing import List`.
- **Caveat:** It is security tooling (IOC scanner). Removing it from a security research lab requires explicit human justification.

### `_oldest_in_window` (overnight/budget_manager.py:353)
- Method on `APIBudgetManager`. Reads `self._usage.get(provider, deque())` and iterates timestamps with a sliding-window cutoff. **Participates in sliding-window API budget/rate-limit accounting.**
- String reference found in `docs\generated\RUNTIME_TRACE.txt:2571`.
- Reclassified: **NEEDS_REVIEW** (string reference + rate-limit accounting role).

### `get_backlog_size` (overnight/redis_state.py:97)
- Method on `SwarmState`. Returns backlog length from Redis or local list.
- String reference found in `REMEDIATION_LOG.txt:139`.
- Searched all non-Python tracked file types (HTML, JS, MD, shell, JSON, YAML, TOML, CFG, INI, TXT): only the REMEDIATION_LOG.txt hit.
- Reclassified: **NEEDS_REVIEW** (string reference).

### `_groq_suggested_wait` (overnight/llm_client.py:584)
- Module-level function. No class, no base-class override.
- String references found in `docs\generated\RUNTIME_TRACE.txt:456` and `overnight\reviews\MASTER_DOCUMENTATION_BUNDLE_TEST_v3.md:887`.
- Reclassified: **NEEDS_REVIEW** (string references).

---

## Task C — INTEGRATION_GAP Validation (DUPLICATE vs GAP)

| Function | File:Line | Verdict | Reasoning |
|----------|-----------|---------|-----------|
| `sanitize_input` | `engine/writeback/so_cases.py:126` | **GAP** | No equivalent sanitizer wired into SO Cases intake. `write_to_ledger()` writes raw data without sanitization. |
| `transition_state` | `engine/reasoning_ledger.py:138` | **GAP** | VALIDATION_REPORT.md lists strict state machine as "not yet enforced." No queue transition logic calls it. |
| `set_correlation_id` | `engine/observability.py:44` | **GAP** | `correlation_context`/`correlate` exist but don't call it. No ingress handler calls it. |
| `measure_latency` | `engine/observability.py:315` | **GAP** | No equivalent latency observer wired into LLM/patch/queue paths. |
| `get_pending_events` | `engine/intake_eve.py:393` | **GAP** | Queue consumer doesn't use it. `lease_event`/`complete_event` removed with no replacement. |
| `to_json` | `engine/ledger.py:93` | **DUPLICATE** | Calls `json.dumps(self.to_dict())`. No caller. Equivalent inline `json.dumps(...)` IS used in `tools\pi_redis_ingestor.py:69`. Thin wrapper, replaceable. |
| `_close_cursor_safely` | `engine/hash_chain_sealer.py:243` | **GAP** | No equivalent fail-closed cursor closer wired into `finally` blocks. |
| `verify_task` | `overnight/verifier.py:55` | **GAP** | No promotion loop calls it. VALIDATION_REPORT.md does not claim it is enforced. |
| `_legacy_store_proven_fix_disabled` | `overnight/self_improver.py:784` | **GAP** | Disabled legacy path; documents intended path but nothing references it. |
| `_call_local_slm_fallback` | `overnight/self_improver.py:2234` | **GAP** | Not wired as LLM fallback. |
| `_classify_and_route_local` | `overnight/self_improver.py:2219` | **GAP** | Not wired into advisory router. |

**Confirmed INTEGRATION_GAP count: 10** (to_json reclassified as DUPLICATE).

---

## Task D — Docs Alignment (Backlog Entries)

### Backlog entries for confirmed INTEGRATION_GAPs

| Control | Missing Call Site | Invariant at Risk | Priority |
|---------|------------------|-------------------|----------|
| `sanitize_input` | SO Cases intake path before `write_to_ledger()` | Input sanitization not enforced on case data | High |
| `transition_state` | Queue state transition logic | Strict `ALLOWED_TRANSITIONS` state machine not enforced (VALIDATION_REPORT.md Tier 2 design goal) | High |
| `set_correlation_id` | API/WebSocket ingress handlers | Correlation IDs not set at request entry; traceability broken | Medium |
| `measure_latency` | LLM call, patch operation, and queue processing paths | No latency SLIs observable; no telemetry on critical paths | Medium |
| `get_pending_events` | Queue consumer loop | Pending events not retrieved through canonical path | High |
| `_close_cursor_safely` | `finally` blocks wherever DB cursors are opened | Cursor leaks; silent close failures | Medium |
| `verify_task` | Autonomous development/promotion loop | Unverified fixes promoted; no syntax/import/secret/secrets gate | High |
| `_legacy_store_proven_fix_disabled` | Promotion state machine | Disabled path not referenced; bypass risk unclear | Medium |
| `_call_local_slm_fallback` | LLM client fallback path | No local model fallback when primary unavailable | Medium |
| `_classify_and_route_local` | Advisory router | Simple tasks not routed to local SLM; unnecessary cloud usage | Low |

### VALIDATION_REPORT.md alignment

VALIDATION_REPORT.md (root level) already correctly marks these as design goals, not enforced:
- Tier 2, "Strict `ALLOWED_TRANSITIONS` state machine prevents skipping lifecycle states" → **❌ Not yet enforced** (line 53)
- No claim that `verify_task`, `sanitize_input`, `set_correlation_id`, `measure_latency`, `get_pending_events`, or `_close_cursor_safely` are enforced.

**Doc fix needed:** VALIDATION_REPORT.md line 84 claims `SECURITY_MODEL.md` "Does not exist" but `docs/SECURITY_MODEL.md` is present. Fix: mark as "✅ Exists at docs/SECURITY_MODEL.md".

### SECURITY_MODEL.md alignment

SECURITY_MODEL.md (docs/) describes trust lifecycle principles and non-negotiable rules. It does **not** claim enforcement of any of the 10 INTEGRATION_GAP functions. No changes needed.

---

## Task E — Revised Pilot Batch Proposal (MAX 3, docs only, NO deletion)

After Tasks A-C, the SAFE_TO_DELETE list has been reduced from 10 to 5 functions. The following 3 candidates have **no framework override, no entrypoint, no control role, no control-adjacent role, and no string references**:

| # | Function | File:Line | Enclosing Class | Class Bases | Evidence No Framework/String Caller |
|---|----------|-----------|-----------------|-------------|--------------------------------------|
| 1 | `get_last_auto_fix_outcome` | `overnight/self_improver.py:1222` | module-level | N/A | Module-level function; no class; no base-class override; zero .py callers; zero non-Python string references. Returns `_AUTO_FIX_LAST_OUTCOME` module state. |
| 2 | `reset_default_pool` | `orchestrator/context_stitcher.py:273` | module-level | N/A | Module-level function; no class; no base-class override; zero .py callers; zero non-Python string references. Resets `_DEFAULT_POOL` global. |
| 3 | `initialize_schema` | `orchestrator/model_registry.py:113` | `ModelRegistryClient` | (none) | Method on `ModelRegistryClient` with no base classes; not a framework override; zero .py callers; zero non-Python string references. Creates DB index on `adapter_id`. |

**Excluded from pilot batch:**
- `formatTime` — KEEP_FRAMEWORK_OVERRIDE (`logging.Formatter.formatTime`)
- `scan_for_iocs` — security tooling; requires explicit human justification
- `enrich_alert` — security-adjacent alert enrichment; excluded per "control-adjacent" rule
- `_oldest_in_window`, `_groq_suggested_wait`, `get_backlog_size`, `wait_if_needed_model_aware`, `quick_generate`, `quick_critique_loop`, `get_fallback_status`, `set_default_pool_factory` — NEEDS_REVIEW (string references)

**No Python source files were modified. No code was deleted.** Awaiting explicit approval before any deletion.

---

## Revised Counts Summary

| Classification | Count | Change from Phase 2 |
|---------------|-------|---------------------|
| SAFE_TO_DELETE | 5 | -5 (5 moved to NEEDS_REVIEW due to string refs) |
| INTEGRATION_GAP | 10 | 0 |
| DUPLICATE | 1 | 0 |
| NEEDS_REVIEW | 40 | +5 |
| KEEP_FRAMEWORK_OVERRIDE | 1 | 0 |
| KEEP_ENTRYPOINT | 8 | 0 |
| STALE_INVENTORY | 1 | 0 |
| **Total** | **66** | **0** |

**Override finding:** `formatTime` in `tools/queue_backpressure_check.py:29` overrides `logging.Formatter.formatTime` via `UTCFormatter(logging.Formatter)`. Called by stdlib, not repo code. KEEP_FRAMEWORK_OVERRIDE — do not delete.

**DUPLICATE vs GAP:** `to_json` is DUPLICATE (thin `json.dumps(self.to_dict())` wrapper, inline `json.dumps()` used elsewhere). All other 10 INTEGRATION_GAPs confirmed as genuine gaps with no equivalent wired path.

**No Python source files were modified. No code was deleted.**