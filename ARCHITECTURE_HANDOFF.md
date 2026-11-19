# ARCHITECTURE_HANDOFF.md

Read-only architectural audit of `D:\Secops-ai-lab\secops-ai-lab` post-remediation (passes 17-30).
Produced for a fresh LLM reviewer. Every claim cites `file:line` evidence from source.
No code was modified. `UNVERIFIED` is used where source cannot confirm a claim.

---

## Section 1 — Verification Layer Status

### 1.1 `tools/quality_gate.py` — Detection Mechanisms

| Mechanism | Location | What it detects | Severity |
|-----------|----------|-----------------|----------|
| AST swallow scan (`scan_swallows_ast`) | L20-56 | Pass-only `except` handlers (bare `pass` in except body) | P0 (blocks) |
| P1 blocking-call regex scan (`P1_PATTERNS` + `scan_file`) | L9-13, L86-101 | `requests.get/post`, `urllib.request.urlopen`, `sqlite3.connect`, `time.sleep` in async-capable files | P1 (warns only) |
| pytest invocation | NOT in `quality_gate.py` | N/A — quality gate does **not** invoke pytest | — |

- **Does it check pytest exit code and block on non-zero?** No. `tools/quality_gate.py` does not invoke pytest at all. Its `main()` (L119-137) only runs the AST swallow scan and P1 pattern scan. Pytest is invoked separately in `engine/autonomous_aider_loop.py:verify_fix()` at L62-69, which *does* check `pt.returncode == 0` (L68-69).
- **Allowlist for justified swallow sites:** Yes. `SWALLOW_ALLOWLIST` at L16-18:
  - `tools/llm_analyze.py` → "line ~19 optional-import guard; ImportError is expected when the dependency is absent"
- **Pass/fail contract (exit code):**
  - P0 count > 0 → prints "COMMIT BLOCKED: Fix P0 issues first!", `sys.exit(1)` at L131-132
  - P0 count == 0 (P1 warnings may exist) → prints "P0 CLEAN: P1 warnings noted, proceeding.", `sys.exit(0)` at L133-134
  - No issues at all → prints "CODEBASE CLEAN: No P0/P1 anti-patterns detected.", `sys.exit(0)` at L136-137

### 1.2 `.git/hooks/pre-push` — Hook Behavior

| Question | Answer | Evidence |
|----------|--------|----------|
| Does it invoke the quality gate? | Yes | L7: `python3 tools/quality_gate.py` |
| Does it propagate the gate's exit code? | Yes | L8: `status=$?`; L10-12: `if [ $status -ne 0 ]; then exit $status; fi` |
| What happens if the gate is absent or fails to run? | Script exits non-zero due to `set -e` at L3; if `python3` or `tools/quality_gate.py` is missing, the command fails and `set -e` aborts with the command's exit code | L3 (`set -e`), L7 (gate invocation) |

**Honesty assessment:** The pre-push gate is honest — it invokes the quality gate, captures its exit code, and propagates it. However, the gate itself does not run pytest, so test failures are not caught at push time by this hook.

---

## Section 2 — The Autonomous Agent Loop — Current State

Source: `engine/autonomous_aider_loop.py`

### 2.1 `git commit -n` (no-verify)

**Not present.** No `git commit -n` or `git commit --no-verify` exists in the file. All commits use plain `git commit -m`:
- Snapshot commit: L93-94
- Fix commit: L115-116
- Squash commit: L170-171

### 2.2 Gates That Run Before Commit

| Gate | Location | What it checks | Blocks commit? |
|------|----------|----------------|----------------|
| Snapshot commit quality gate (implicit via pre-commit hook, not explicit in code) | L93-94 | `git commit` returncode; if non-zero, task is skipped | Yes (skip task) |
| `verify_fix()` — quality gate exit code | L62-63 | `qg.returncode != 0` → returns `False, "Quality Gate Failed"` | Yes |
| `verify_fix()` — pytest returncode | L68-69 | `pt.returncode == 0` → passes; non-zero → fails | Yes |
| Fix commit quality gate (implicit via pre-commit hook) | L115-116 | `fix_result.returncode != 0` → rollback | Yes (rollback) |
| Squash quality gate | L161-163 | `squash_gate.returncode != 0` → squash skipped, individual commits preserved | Yes (skip squash) |

### 2.3 What Happens When a Gate Blocks

| Failure path | Location | Action | Skip / Crash / Continue? |
|--------------|----------|--------|--------------------------|
| Snapshot commit fails | L93-99 | Logs error, increments `consecutive_failures`, saves state, `continue` | Skip task, continue loop |
| Fix commit blocked | L115-123 | Logs error, `git reset --hard HEAD`, increments failures, `continue` | Skip task, continue loop |
| Fix failed (aider or tests) | L129-135 | `git reset --hard HEAD~1`, increments failures, `continue` | Skip task, continue loop |
| Squash blocked | L161-166 | Logs error, preserves individual task commits | Skip squash, continue |

### 2.4 Rollback Semantics — `git reset --hard` Invocations

| # | Exact command | Line | Triggers on | Commit state | Classification |
|---|--------------|------|-------------|--------------|----------------|
| 1 | `git reset --hard HEAD` | L111 | Fix commit was BLOCKED (quality gate rejected the fix commit; no new commit created) | Snapshot commit exists at HEAD; working dir has uncommitted fixer changes | **BLOCKED-COMMIT** — HEAD is correct because no fix commit was made; resetting to HEAD discards uncommitted working-dir changes |
| 2 | `git reset --hard HEAD~1` | L125 | Fix FAILED (aider returned non-zero OR `verify_fix()` returned False) | Snapshot commit was made (HEAD points to snapshot); HEAD~1 is pre-snapshot | **POST-COMMIT** — HEAD~1 is correct because a snapshot commit exists and must be undone |
| 3 | `git reset --soft session_start` | L138 | Squash phase: squash gate passed, collapsing multiple task commits into one | Multiple commits exist between `session_start` and HEAD | **POST-COMMIT** — soft reset preserves changes in index for recommit |

### 2.5 Does `verify_fix()` Check Pytest Exit Code?

**Yes — it checks pytest exit code, not just string-matching.** At L68-69:
```python
return pt.returncode == 0, pt.stdout
```
The string-match on `"FAILURES"` occurs only in `get_pytest_context()` at L44-45, which is used to extract traceback context for the aider prompt — not for pass/fail determination.

---

## Section 3 — Authorization and Trust Boundaries

### 3.1 `engine/writeback/authorization.py` — `parse_writeback_authorization()`

Defined at L65-101. Validates:

| Validation | Location | What it checks |
|------------|----------|----------------|
| JSON parsing | L70-73 | If `data` is a string, parses via `json.loads`; raises `RuntimeError("Malformed authorization token: not valid JSON")` on failure |
| Pydantic model validation | L75-77 | `Authorization(**data)` with `model_config = ConfigDict(extra="forbid", strict=True)` (L4-5); rejects unknown fields |
| Target match | L89-92 | If `expected_target` is provided, `auth.target` must equal it; raises `RuntimeError` on mismatch |
| Expiration | L94-95 | `auth.is_expired()` → raises `RuntimeError("Authorization token has expired")` |
| Action whitelist | L97-99 | `valid_actions = {"ENRICH", "ESCALATE", "REVIEW_REQUIRED"}`; raises `RuntimeError` on invalid action |

### 3.2 `engine/writeback/thehive.py` — Authorization and Sanitization Calls

| Call | Location | Notes |
|------|----------|-------|
| `parse_writeback_authorization(args.authorization_token, expected_target="thehive")` | L272 | Called only in `live` mode (L270-271); `draft` mode returns early at L277 without authorization |
| `call_thehive_api` requires authorization | L117-120 | `if authorization is None: raise RuntimeError("Live TheHive writeback requires explicit WritebackAuthorization")` |
| `verify_sanitization(sanitized, "sanitized payload")` | L96 | Called inside `build_payload` after per-field sanitization |
| Per-field string sanitization | L90-95 | Each string value in `data.items()` is sanitized individually via `sanitize_payload(value)` — NOT the whole dict sanitized at once |

**Sanitization approach:** Fields are sanitized individually (L90-95), then the fully sanitized payload is re-verified via `verify_sanitization` (L96). This matches the requirement "string fields sanitized individually, not the whole dict."

### 3.3 Other Writeback Adapters — `engine/writeback/so_cases.py`

| Question | Answer | Evidence |
|----------|--------|----------|
| Uses `parse_writeback_authorization`? | **No** — uses inline validation | `SOCasesWriteback.execute()` at L28-88 performs its own checks (action whitelist L31, target match L33, incident match L35, parameter hash L37, expiration L39) |
| Does it use `Authorization` type? | Yes | Imports `Authorization` from `engine.writeback.authorization` at L8; `execute(self, auth: Authorization, ...)` at L28 |
| Falls back to local mock DB on API failure? | Yes | L72-83: `except Exception` catches API failure, records to `self._mock_db`, returns success message |
| Calls `record_writeback("so_cases", True)` on fallback? | Yes | L81 |

### 3.4 `engine/trust_boundary.py` — Enforcement Status

| Function | Defined at | Called in non-test code? | Callers |
|----------|------------|--------------------------|---------|
| `enforce_trust_boundary()` | L37 | **NO** — UNCALLED | None found (only its own definition at L37) |
| `fence_payload_for_llm()` | L22 | Yes | `engine/slm_triage_worker.py:248` |
| `scan_for_injection()` | L15 | Yes | `engine/slm_triage_worker.py:238` |

**Assessment:** `enforce_trust_boundary()` (the programmatic trust-boundary enforcer that gates on `TrustLabels.untrusted_content`) is defined but never invoked in non-test code. The lower-level functions `fence_payload_for_llm` and `scan_for_injection` are called directly in `engine/slm_triage_worker.py:238,248`, bypassing the centralized `enforce_trust_boundary()` decision logic.

---

## Section 4 — State Stores and Fail-Open Paths

### 4.1 `overnight/redis_state.py`

| Question | Answer | Evidence |
|----------|--------|----------|
| Does `_build_redis_url()` correctly inject password? | Yes, conditionally | L26-40: password injected only if `REDIS_PASSWORD` is truthy AND `:` not already in URL authority |
| Guard condition for password injection | `REDIS_PASSWORD and ":" not in url.split("//", 1)[-1].split("/", 1)[0]` | L29 |
| Warns on insecure Redis? | Yes, but does NOT fail-closed | L37-41: warns when `redis://` (no TLS) to non-localhost without password; continues regardless |
| `SwarmState` falls back to local in-memory when Redis unavailable? | Yes | L43-54: catches exception, sets `self.use_redis = False`, creates `self._local_backlog`, `self._local_seen`, `self._local_lock` |
| Distributed locks fall back to local `threading.RLock()`? | Yes | L89-96: when `use_redis` is False, `acquire_lock` uses `self._local_lock.acquire(...)` where `_local_lock` is `threading.RLock()` |

### 4.2 `engine/writeback/so_cases.py` — SO Cases API Failure Path

| Question | Answer | Evidence |
|----------|--------|----------|
| What happens when SO Cases API is unavailable? | Falls back to local mock DB, returns success | L72-83: `except Exception` logs failure, writes to `self._mock_db`, returns `"ESCALATE: Created case ... (API unavailable, recorded locally)."` |
| Falls back to local mock DB and return success? | Yes | L73-83: records case in `self._mock_db` with local `case_id`, returns success-formatted string |
| Calls `record_writeback("so_cases", True)` on fallback? | Yes | L81: `record_writeback("so_cases", True)` — reports success despite API failure |

**Fail-open assessment:** The SO Cases writeback adapter reports success (`record_writeback("so_cases", True)`) even when the external API is unavailable and the case was only recorded locally. This is authority-bearing state that fails open.

---

## Section 5 — Wiring Audit: Uncalled Security Code

Scope: functions in `engine/` and `orchestrator/` whose names contain `verify`, `check`, `gate`, `enforce`, `validate`, or `authorize`. Table below covers all found definitions and their callers in non-test code.

| Function | Defined at | Called in non-test code? | Notes |
|----------|------------|--------------------------|-------|
| `enforce_trust_boundary` | `engine/trust_boundary.py:37` | **UNCALLED** | Defined but never invoked; `fence_payload_for_llm`/`scan_for_injection` called directly instead in `slm_triage_worker.py` |
| `verify_quorum` | `engine/quorum_verifier.py:24` | **UNCALLED** | Method on `QuorumVerifier`; no callers found outside its own definition |
| `validate_advisory_provenance` | `engine/advisory_provenance.py:51` | **UNCALLED** (imported but not called) | Imported at `overnight/self_improver.py:30` but no call site found in non-test code |
| `check_quorum_with_identity` | `engine/worker_vote.py:119` | **UNCALLED** | Docstring at `worker_vote.py:6-9` explicitly states: "not currently called from any production path" |
| `run_development_cycle` | `engine/development_orchestrator.py:72` | **UNCALLED** (tests only) | Called only in `tests/test_development_orchestrator.py:50,77` |
| `verify_integrity` | `orchestrator/model_registry.py:242` | **CALLED** | Called at `orchestrator/model_registry.py:223` (`self.verify_integrity(result, adapter_path)`) |

**Deprioritized:** Additional `verify`/`check`/`validate`-prefixed functions exist in `engine/` (e.g., in `sanitization_pipeline.py`, `observability.py`) but were not enumerated exhaustively due to length constraints. The six functions above are the highest-value authority/security candidates.

**Pattern confirmed:** Multiple defensive functions are defined with docstrings/tests but are not wired into production call paths — a clear "defined but not wired" gap.

---

## Section 6 — Configuration and Defaults

### 6.1 Security-Relevant Defaults

| Setting | Default value | Source | Insecure? |
|---------|--------------|--------|-----------|
| `REDIS_URL` | `redis://localhost:6379/0` | `.env.example:44` | `redis://` (no TLS); localhost only |
| `REDIS_PASSWORD` | `` (empty string) | `.env.example:18` | Empty password — no Redis auth |
| `POSTGRES_DSN` | `postgresql://postgres:postgres@localhost:5432/soc_autopilot` | `.env.example:14` | Default credentials `postgres:postgres` |
| `SOC_MOCK_LLM_URL` | `http://localhost:11434` (source fallback) | `engine/model_registry.py:298,302` | Insecure HTTP; `.env.example:89` says "required — set explicitly" but source has fallback |
| `THEHIVE_URL` | `http://localhost:9000` | `.env.example:21` | Insecure HTTP |
| `SOC_API_URL` | `http://localhost:8000/api` | `.env.example:10` | Insecure HTTP |
| `SOC_DB_NAME` / `SOC_DB_PASSWORD` | `soc_memory` / `` (empty) | `.env.example:49-50` | Empty password default |

### 6.2 Does Code Warn or Fail-Closed on Insecure Defaults?

| Setting | Warns? | Fail-closes? | Evidence |
|---------|--------|--------------|----------|
| Redis (no TLS, no password, non-localhost) | Yes | **No** | `overnight/redis_state.py:_build_redis_url()` L37-41 logs a warning but returns the URL anyway; `SwarmState.__init__` L43-54 falls back to local memory on connection failure rather than refusing to start |
| `POSTGRES_DSN` with default creds | UNVERIFIED | UNVERIFIED | No warning/fail-closed code found in the files reviewed |
| `SOC_MOCK_LLM_URL` over HTTP | UNVERIFIED | UNVERIFIED | `engine/model_registry.py:298,302` uses `http://localhost:11434` fallback; no TLS enforcement or warning found |

---

## Section 7 — Silent Failures and Swallow Sites

### 7.1 Quality Gate Run Results

Command: `python3 tools/quality_gate.py` (exit code 0 / success)

| Metric | Count | Details |
|--------|-------|---------|
| P0 swallow sites flagged | **0** | No `🚨 P0` findings |
| P0 allowlisted swallow sites | **1** | `tools/llm_analyze.py:19` — "line ~19 optional-import guard; ImportError is expected when the dependency is absent" (`SWALLOW_ALLOWLIST` at `quality_gate.py:16-18`) |
| P1 blocking-call warnings | **10** | 10 files flagged (see below) |

P1 warnings by file:
1. `engine/autonomous_aider_loop.py:54` — blocking call
2. `overnight/code_reviewer.py:445` — blocking call
3. `overnight/demo_dual_model.py:32` — blocking call
4. `overnight/docstring_injector.py:79` — blocking call
5. `overnight/generate_docs.py:151` — blocking call
6. `overnight/llm_client.py:70` — blocking call
7. `overnight/phase6_generate.py:123` — blocking call
8. `overnight/pi_generator.py:137` — blocking call
9. `overnight/pi_idle_reviewer.py:65` — blocking call
10. `overnight/self_improver.py:2065` — blocking call

### 7.2 `overnight/self_improver.py` — Silent Import Fallbacks (Lines 63-76)

| Import | Fallback on `ImportError` | What degrades |
|--------|---------------------------|---------------|
| `from engine.defeat_ledger import is_ast_defeated, check_and_record_defeat` | `is_ast_defeated = lambda x: False; check_and_record_defeat = lambda *a, **k: None` | Defeat ledger — AST defeat detection always returns False; no defeat recording |
| `from engine.multi_file_patcher import parse_multi_file_diff, apply_multi_file_patches` | `parse_multi_file_diff = None; apply_multi_file_patches = None` | Multi-file patcher — set to None; any call will raise `AttributeError`/`TypeError` rather than silently no-op |
| `from engine.reasoning_ledger import record_interaction` | `record_interaction = lambda *a, **k: None` | Reasoning ledger — interactions silently discarded |
| `from engine.cer_critic import generate_strategic_constraint` | `generate_strategic_constraint = lambda *a, **k: "Adopt a different algorithmic strategy."` | CER critic — returns a generic string instead of real strategic analysis |
| `from engine.failure_autopsy import perform_autopsy` | `perform_autopsy = lambda *a, **k: ""` | Failure autopsy — returns empty string; no autopsy performed |

**Pattern:** Silent degradation via `try/except ImportError → lambda no-op` means missing dependencies produce no errors, no logs, and no alerts — bugs are hidden by design.

---

## Section 8 — Test Coverage and Verification

### 8.1 Test File Count

| Scope | Count |
|-------|-------|
| `tests/*.py` (root only) | 101 files |
| `tests/**/*.py` (recursive, incl. subdirs) | 202 files |
| Subdirectories with tests | `tests/pipeline/`, `tests/helpers/`, `tests/engine/`, `tests/contracts/`, `tests/eval_soc/` |

### 8.2 Specific Test Coverage

| Test area | File exists? | Evidence | Notes |
|-----------|-------------|----------|-------|
| Writeback authorization hardening | Yes | `tests/test_thehive_writeback_audit.py` found in glob | Tests TheHive writeback audit |
| Web UI auth | Yes | `tests/test_webui_auth.py` found in glob | Summary note: compiles but cannot run on Windows due to missing FastAPI/httpx |
| Agent loop rollback semantics | Partially | `tests/test_legacy_runner_safety.py:24` checks `"git reset --hard"` as a forbidden token in legacy scripts | Does **not** test autonomous loop rollback semantics (`HEAD`, `HEAD~1`, `--soft session_start`) |
| Quality gate blocks on P0 | **No** | Zero matches for `quality_gate` in `tests/**/*.py` | No test verifies that the quality gate blocks on P0 findings |

---

## TOP REMAINING GAPS

Ranked by risk to system integrity. Each cites `file:line` and includes a one-sentence risk statement.

1. **`enforce_trust_boundary()` defined but never called** — `engine/trust_boundary.py:37` — The centralized trust-boundary enforcer exists but is not wired into any production call path; `fence_payload_for_llm`/`scan_for_injection` are called directly in `slm_triage_worker.py:238,248`, bypassing the `TrustLabels`-based decision logic, so untrusted content may reach the LLM without fencing.

2. **`check_quorum_with_identity()` defined but explicitly not wired** — `engine/worker_vote.py:119` — Docstring at L6-9 states it is "not currently called from any production path," meaning worker vote quorum validation has no enforcement in live vote pipelines.

3. **`verify_quorum()` defined but no non-test callers** — `engine/quorum_verifier.py:24` — Quorum verification logic exists but is not invoked anywhere outside its own definition, so distributed consensus decisions lack quorum checks.

4. **`validate_advisory_provenance()` imported but not called** — `engine/advisory_provenance.py:51` — Imported at `overnight/self_improver.py:30` but no call site exists in non-test code, so advisory provenance (source hash comparison) is not enforced at runtime.

5. **SO Cases API failure fails open and reports success** — `engine/writeback/so_cases.py:72-83` — When the external API is unavailable, the adapter records locally in a mock DB, returns a success-formatted message, and calls `record_writeback("so_cases", True)` at L81, falsely indicating a successful authoritative writeback.

6. **Redis unavailability degrades to local-only state with local locks** — `overnight/redis_state.py:43-54,89-96` — `SwarmState` falls back to in-memory lists/sets and `threading.RLock()` when Redis is down, losing distributed deduplication, circuit breaking, and cross-process lock guarantees without alerting.

7. **Insecure defaults with no fail-closed enforcement** — `.env.example:14,18,44; engine/model_registry.py:298,302` — `REDIS_PASSWORD` is empty, `POSTGRES_DSN` uses default `postgres:postgres` credentials, `SOC_MOCK_LLM_URL` falls back to `http://localhost:11434` (insecure HTTP), and `_build_redis_url()` only warns (does not refuse) on cleartext connections to non-localhost.

8. **Pre-push quality gate does not run pytest** — `.git/hooks/pre-push:7; tools/quality_gate.py:119-137` — The hook invokes only the quality gate (AST swallow + P1 scan), not pytest; test failures are not blocked at push time, though `verify_fix()` in the agent loop does check pytest exit code (`autonomous_aider_loop.py:68-69`).

9. **No tests verify quality gate blocks on P0** — `tests/**/*.py` — Zero matches for `quality_gate` across all 202 test files; there is no test confirming the gate exits non-zero on P0 findings.

10. **Silent import fallbacks hide missing dependencies** — `overnight/self_improver.py:63-76` — Five imports degrade to `lambda` no-ops on `ImportError` (defeat ledger, multi-file patcher, reasoning ledger, CER critic, failure autopsy), silently disabling security and analysis capabilities with no error, log, or alert.

### Recent Fixes (Post-Inventory)

**3. Redis Password Injection (Critical-1 / Inventory #3)** — `overnight/redis_state.py:27`
- **Bug**: Guard `if REDIS_PASSWORD and ":" not in netloc` was always False because `localhost:6379` contains a port colon
- **Impact**: Password never injected, every Redis connection failed auth, swarm fell back to local `threading.RLock()` (fail-open distributed locks)
- **Fix**: Changed guard to test for `"@"` (credential marker) instead of `":"`, URL-encoded password via `urllib.parse.quote(safe='')`
- **Verified**: `use_redis: True`, `PING: True`, Redis lock key `soc_autopilot:swarm:lock:*` appears on `acquire_lock()` call
- **Status**: CLOSED — distributed locks are real Redis locks again

**4. TheHive Sanitization Crash** — `engine/writeback/thehive.py:163`
- **Bug**: `sanitize_payload(data)` called with dict, but shim expects str
- **Fix**: Per-field sanitization walker that preserves dict structure
- **Status**: CLOSED — 9/9 thehive tests pass

**5. Web UI Auth** — `tools/web_ui/server.py`
- **Fix**: Bearer-token auth on all 6 state-mutating routes (Pass 20)
- **Status**: CLOSED — `SOC_WEBUI_TOKEN` injected, dashboard returns 401 (not 503)

## Recent Fixes (Post-Inventory Remediation)

The following issues from ARCHITECTURE_DEEP_INVENTORY.md have been closed:

### 1. Redis Fail-Open Distributed Locks (Inventory #3 — HIGH)
**Status: CLOSED**  
**Fix**: `overnight/redis_state.py:27-36`  
- **Bug**: Guard `if REDIS_PASSWORD and ":" not in netloc` was always False because `localhost:6379` contains a port colon
- **Impact**: Password never injected, every Redis connection failed auth, `SwarmState` silently fell back to local `threading.RLock()` which does not prevent cross-process collisions
- **Fix**: Changed guard to test for `"@"` (credential marker) instead of `":"`, URL-encoded password via `urllib.parse.quote(safe='')`
- **Verified**: `use_redis: True`, `PING: True`, Redis lock key `soc_autopilot:swarm:lock:*` appears in database on `acquire_lock()` call
- **Commit**: `fix(redis): inject REDIS_PASSWORD via @-guard; closes fail-open distributed locks`

### 2. Autonomous Agent Gate Bypass (Inventory #1 — CRITICAL)
**Status: CLOSED**  
**Fix**: `engine/autonomous_aider_loop.py:117,108,136`  
- **Bug**: Three `git commit` invocations used `-n` / `--no-verify`, skipping pre-commit hooks entirely
- **Impact**: Agent bypassed the quality gate; only the pre-push hook stood between bad commits and origin
- **Fix**: Removed `-n` from all three commit paths, added explicit returncode checks, blocked commits now mark task failed and increment `consecutive_failures`
- **Verified**: Pre-commit hook now runs on agent commits, blocked commits trigger rollback
- **Commits**: Pass 28 (`remove agent gate bypass`), Pass 29 (`fix destructive rollback semantics`)

### 3. Pre-Push Hook Pipe Defect (Discovered During Handoff)
**Status: CLOSED**  
**Fix**: `.git/hooks/pre-push` (VM only, not in repo)  
- **Bug**: `python3 -m pytest ... | tail -5` followed by `if [ $? -ne 0 ]` — bash `$?` after pipeline is `tail`'s exit code (always 0), not `pytest`'s
- **Impact**: Pytest failures could not block pushes; the guardian appeared to gate on tests but could not actually stop them
- **Fix**: Captured pytest output to variable, saved `$?` before pipe, added `set -euo pipefail`
- **Verified**: Failing tests now block pushes (tested with intentional failure)

### 4. TheHive Sanitization Crash (Inventory Not Listed — Runtime Discovery)
**Status: CLOSED**  
**Fix**: `engine/writeback/thehive.py:163-175`  
- **Bug**: `sanitize_payload(data)` called with dict (case data), but shim expects str, causing `TypeError: expected string or bytes-like object, got 'dict'`
- **Impact**: All TheHive writeback attempts crashed before any mode logic ran; draft mode never short-circuited
- **Fix**: Per-field sanitization walker that recursively sanitizes every string in the case dict while preserving dict structure (title, description, tags)
- **Verified**: 9/9 `test_thehive_writeback_audit.py` tests pass
- **Commit**: `fix: thehive sanitization crash, webui httpx kwarg, redis password injection, writeback auth parse hardening`

### 5. Web UI Auth (Pass 20 — Pre-Inventory)
**Status: CLOSED**  
**Fix**: `tools/web_ui/server.py` (all state-mutating routes)  
- **Fix**: Added bearer-token auth via `SOC_WEBUI_TOKEN` to POST /api/pause, POST /api/backlog, DELETE /api/backlog, POST /api/chat, POST /api/settings, GET /api/logs/download
- **Verified**: Returns 401 without token, 200 with valid token; `SOC_WEBUI_TOKEN` injected via systemd `set-environment`
- **Commit**: Pass 20

### 6. SO Cases Mock Fallback (Inventory #9 — MEDIUM)
**Status: CLOSED**  
**Fix**: `engine/writeback/so_cases.py:73-83`  
- **Bug**: When SO Cases API unavailable, fell back to `_mock_db` and called `record_writeback("so_cases", True)`, logging SUCCESS to audit ledger even though no external writeback occurred
- **Impact**: Poisoned success metrics, lied to callers about writeback status
- **Fix**: `record_writeback("so_cases", False)` on fallback, error message clearly signals "FAILED - SO Cases API unavailable", `_mock_db` retained for testing but no longer claims external success
- **Verified**: 4/4 `test_so_cases.py` tests pass
- **Commit**: `fix(so_cases): fail-closed on API unavailable; stop poisoning audit ledger`

---

## Remaining Wiring Gaps (From Inventory, Still Open)

The following high-value gaps from ARCHITECTURE_DEEP_INVENTORY.md remain:

1. **`enforce_trust_boundary` defined but never called** (`engine/trust_boundary.py:37`) — HIGH
   - `fence_payload_for_llm` and `scan_for_injection` called directly in `slm_triage_worker.py:176,158`, bypassing the programmatic enforcement wrapper
   - **Status**: Security code exists but not wired to production path

2. **`safety_ok` and `regression_ok` default to True** (`engine/development_orchestrator.py:78-79`) — HIGH
   - Callers can bypass safety/regression gates by omission
   - **Status**: Defaults are permissive, not fail-closed

3. **`run_development_cycle` defined but never called in production** (`engine/development_orchestrator.py:72`) — HIGH
   - The strict cryptographic pipeline (quorum + safety gates + state machine) is not wired to any production entry point
   - Only called from `tests/test_development_orchestrator.py:50,77`
   - **Status**: Entire strict path is decorative on the live system

4. **`scripts/propose_code.py` dispatches Aider worker without quorum enforcement** (`scripts/propose_code.py:118`) — HIGH
   - Calls `dispatch_development_worker` directly but does NOT call `evaluate_strict_proposal` or enforce quorum
   - **Status**: Quorum verification bypassed on the live dispatch path

5. **`verify_quorum` defined but never called** (`engine/quorum_verifier.py:24`) — MEDIUM
6. **`validate_advisory_provenance` defined but never called** (`engine/advisory_provenance.py:51`) — MEDIUM
7. **`check_quorum_with_identity` explicitly not wired** (`engine/worker_vote.py:6`) — MEDIUM
   - Docstring says "not wired", only called from tests

---

## System State Summary (Post-Remediation)

**Git**: `HEAD fe60de97` (or later), 0 divergence from origin/master  
**Systemd**: 7 units, 0 failed, `soc-swarm` and `soc-webui` running  
**Secrets**: `REDIS_PASSWORD` (16 chars), `SOC_WEBUI_TOKEN` (injected), `HMAC_SECRET` (23 chars), `OPENROUTER_API_KEY` (73 chars) — `QUEUE_SERVICE_TOKEN` and `SOC_API_KEY` still empty  
**Redis**: `use_redis: True`, `PING: True`, distributed locks are real Redis locks (not local `RLock`)  
**Tests**: 236 files, 61 security tests passing (thehive, webui, so_cases, quota, security controls, worker vote), 3 placeholders remaining  
**Gate**: AST-based swallow detection + allowlist, 0 P0, 11 P1 warnings (pre-existing blocking calls in overnight scripts)  
**Pre-push hook**: Quality gate + pytest (3 critical test files), exit code captured before pipe, re-locked with `chattr +i`

**Highest-Value Remaining Work**: Wire the strict cryptographic pipeline (`run_development_cycle`, `enforce_trust_boundary`, `verify_quorum`) to production entry points, or delete it and stop claiming it exists. Two half-systems is the worst option.