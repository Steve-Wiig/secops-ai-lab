# ARCHITECTURE_DEEP_INVENTORY.md

Ground-truth map of how the SOC Autopilot system actually works at runtime.
Every claim cites `file:line` evidence from source code. Nothing is guessed.

**Read-only inventory. No files were modified except this document.**

---

## Section 1 — Runtime Entry Points

### 1.1 Systemd Units

No `deploy/systemd/` directory exists. Glob `deploy/**/*` returned `[]`. No `.service` or `.timer` files were found anywhere in the repository.

**Finding: No systemd units are defined in this repo.** All process supervision is via shell scripts.

### 1.2 Shell Scripts (Supervisors and Entry Points)

| Script | Purpose | Traced Python Entry Point | Active Status |
|---|---|---|---|
| `overnight/continuous_supervisor.sh:1` | Sources `.env`, runs `overnight/self_improver.py --fixes-per-pass 10` in an infinite `while true` loop with 30s restart backoff | `overnight/self_improver.py:2507` (`if __name__ == "__main__": main()`) | ACTIVE — this is the REAL top-level supervisor of the autonomous loop |
| `overnight/run_overnight.sh:1` | Runs `overnight/loop.py` then `overnight/report.py` | `overnight/loop.py` — **NOT FOUND** in repo (glob `**/loop.py` returned no match) | UNVERIFIED — target `loop.py` missing from repository |
| `overnight/run_improver.sh:1` | Ensures single instance, starts `overnight/self_improver.py --loop --max-iterations 20` via nohup | `overnight/self_improver.py:2507` (`main()`) | ACTIVE |
| `overnight/hard_items_overnight.sh:1` | Moves deferred fixes to backlog, calls `drain_backlog_loop()` | `overnight/self_improver.py:1938` (`drain_backlog_loop()`) | ACTIVE (on-demand) |
| `overnight/dashboard.sh:1` | Reads backlog size, git log, drain process status | No Python entry point (shell-only) | ACTIVE (on-demand) |
| `tools/auto_fix_loop.sh:1` | Autonomous fix loop: backlog scanner, context loader, aider, quality gate, pytest, commit | `tools/backlog_scanner.py`, `tools/context_loader.py`, `aider` CLI, `tools/quality_gate.py` | ACTIVE |
| `tools/log_rotator.sh:1` | Rotates JSONL ledger files >50MB | No Python entry point | ACTIVE (on-demand) |
| `scripts/gated_harden_overnight_runner.sh:1` | **DISABLED** — prints message and `exit 2` | None | INACTIVE (legacy) |
| `scripts/gated_fix_worker_vote_tests.sh:1` | Test-only WorkerVote `task_id` migration (no production changes) | Modifies test files only | ACTIVE (test-only) |
| `verify_p0.sh:1` | P0/P1 invariant behavioral verification (9 checks) | Inline `python3 -c` checks against `engine/` modules | ACTIVE (verification) |
| `verify_p0_readonly.sh:1` | P0 read-only verification (cloud URLs, patch boundaries, git merge/push) | Greps source for patterns | ACTIVE (verification) |

### 1.3 Python `__main__` Entry Points

| File | `__main__` Guard | Function Invoked |
|---|---|---|
| `engine/autonomous_aider_loop.py:188` | `if __name__ == "__main__": main()` | `main()` at line 122 |
| `overnight/self_improver.py:2507` | `if __name__ == "__main__":` | `main()` at line 2507 |
| `scripts/propose_code.py:221` | (no `__main__` guard; script executed directly) | `main()` flow starting at line ~100 |

### 1.4 Real Top-Level Supervisor

**`overnight/continuous_supervisor.sh`** is the real top-level supervisor of the autonomous loop. It sources `.env` (`continuous_supervisor.sh:7-8`) and runs `overnight/self_improver.py` in an infinite loop with a 30-second crash backoff (`continuous_supervisor.sh:41-42`). If the child process crashes, it waits 30s and restarts (`continuous_supervisor.sh:42`).

### 1.5 Supervisors Outside the Repo

No `~/never_stop_commander.sh` or any external supervisor was found. Grep for `never_stop_commander` across `**/*.sh` returned no matches.

**Finding: No UNVERSIONED external supervisors detected.** All supervisors live inside the repo.

---

## Section 2 — The Autonomous Agent Loop (End to End)

Two autonomous agent loops exist in this codebase.

### Loop A: `engine/autonomous_aider_loop.py` (Aider-based — commits directly)

| Stage | Code Location | Behavior |
|---|---|---|
| Trigger | `engine/autonomous_aider_loop.py:38-49` (`get_next_task`) | Scans `AUTO_BACKLOG.md` for tasks matching `- [ ] **title**\n  - Message: \`error\`` pattern; filters out `tests/` and `venv` files |
| Model invocation | `engine/autonomous_aider_loop.py:78-85` (`run_aider`) | Calls `aider --yes --message <prompt>` subprocess; model is whatever aider is configured with (UNVERIFIED — aider config not in repo) |
| Pre-edit gate | **ABSENT** — no gate exists BEFORE aider edits code | `verify_fix()` at line 56 runs AFTER aider, not before |
| Allowed to modify | `engine/autonomous_aider_loop.py:39-40` | Any `.py` file not in `tests/` or `venv` |
| Post-edit verification | `engine/autonomous_aider_loop.py:56-81` (`verify_fix`) | 1) `compile()` syntax check, 2) `tools/quality_gate.py`, 3) `pytest` on changed files |
| Commit | `engine/autonomous_aider_loop.py:117` | `git commit -n -m "fix(autonomous): {task['title']}"` — uses `-n` (no-verify), **skipping pre-commit hooks** |
| Rollback on failure | `engine/autonomous_aider_loop.py:125` | `git reset --hard HEAD~1` |

**Is there a gate that BLOCKS the agent from committing bad code?**

**NO.** The gates in `verify_fix()` only prevent reaching the commit line if they fail. But:
- The `-n` flag on `git commit` skips pre-commit hooks (`engine/autonomous_aider_loop.py:117`)
- There is no human approval step before commit
- There is no canary/staging deployment before commit
- The quality gate (`tools/quality_gate.py`) checks for anti-patterns but does not enforce security policy
- If `verify_fix()` returns `True`, code is committed immediately with no further review

**Enforcement call site: ABSENT.** No blocking enforcement exists before `git commit -n`.

### Loop B: `overnight/self_improver.py` (TDD-based — patches in memory, external commit)

| Stage | Code Location | Behavior |
|---|---|---|
| Trigger | `overnight/self_improver.py:1938` (`drain_backlog_loop`) | Items from Redis (`drain_fix_backlog` at line 1913) or local JSON backlog (`fix_backlog.json`) |
| Model invocation | `overnight/self_improver.py:1279` (`apply_auto_fix`) → `_generate_tdd_test()` at line ~1333 → `generate()` at `overnight/llm_client.py` | Calls LLM via `overnight/llm_client.py:generate()` |
| Pre-edit gates | `overnight/self_improver.py:1279-1316` (`apply_auto_fix`) | 1) Git branch check, 2) Protected kernel check (`_handle_protected_kernel`), 3) AST defeat check (`_handle_ast_defeat`), 4) TDD red phase (test must fail first) |
| Allowed to modify | `overnight/self_improver.py:1279` + `engine/multi_file_patcher.py:147` (`validate_mutation_target`) | Files inside repo root, not in protected kernel, present in `authorized_files` set |
| Post-edit verification | `overnight/self_improver.py:1370-1400` | TDD green phase (test must pass after fix) |
| Commit | Not in this loop — patches applied in-memory via `multi_file_patcher.py`, no direct git commit in `apply_auto_fix` | Commits handled externally by `continuous_supervisor.sh` or manual git |

**Key finding:** Loop B does NOT commit directly. It generates patches but the commit path is external. Loop A IS the loop that commits directly with no human gate.

---

## Section 3 — Alert Pipeline (Intake to Writeback)

### Pipeline Stages

| Stage | File:Line | Function | Dependency Unavailable Behavior |
|---|---|---|---|
| **1. Alert Intake** | `engine/intake_wazuh.py:1` | `enqueue_alert()` (Wazuh) / `engine/intake_eve.py:1` (Suricata EVE) | SQLite DB down: `get_db()` raises `RuntimeError` at `slm_triage_worker.py:33-36` — **FAIL CLOSED** |
| **2. Normalization** | `engine/slm_triage_worker.py:130` | `EventEnvelope(**raw_dict)` validation | Invalid envelope: `transition_queue_state(conn, job_id, "failed", "INVALID_ENVELOPE")` at `slm_triage_worker.py:145` — **FAIL CLOSED** (job marked failed) |
| **3. Sanitization** | `engine/trust_boundary.py:37` | `fence_payload_for_llm()` / `scan_for_injection()` | Prompt injection detected: forces `REVIEW` verdict at `slm_triage_worker.py:161-170` — **FAIL CLOSED** (forced to REVIEW) |
| **4. SLM Triage** | `engine/slm_triage_worker.py:233` | `run_worker()` → `inference_service.generate()` | Model unreachable: caught at `slm_triage_worker.py:342-349`, transitions to `"failed", "LOCAL_MODEL_UNAVAILABLE"` — **FAIL CLOSED** |
| **5. Consensus** | `engine/consensus_gate.py:1` | `extract_json()` + voting logic | Model returns invalid JSON: returns `{"approve": False, "reason": ...}` at `consensus_gate.py:73-82` — **FAIL CLOSED** (defaults to non-approval) |
| **6. Authorization** | `engine/deterministic_policy.py:45` | `evaluate_deterministic_policy()` | Untrusted source: returns `REVIEW_REQUIRED` at line 75-76 — **FAIL CLOSED** |
| **7. Writeback** | `engine/writeback/so_cases.py:45` | `SOCasesWriteback.execute()` | Auth fails: raises `WritebackAuthorizationError` — **FAIL CLOSED**. API down: falls back to local mock DB at `so_cases.py:73-83` — **FAIL OPEN** (records locally, returns success to caller) |

### Critical Fail-Open Paths

1. **Redis down** — `overnight/redis_state.py:33-40` (`SwarmState.__init__`): Catches exception, falls back to local in-memory lists (`_local_backlog`, `_local_seen`). **Silent degradation — FAIL OPEN.** Distributed locks become local threading locks (`overnight/redis_state.py:103`), which do NOT prevent cross-process collisions.

2. **SO Cases API unavailable** — `engine/writeback/so_cases.py:73-83`: When API call fails, writes to local `_mock_db` dict and returns success message ("API unavailable, recorded locally"). **FAIL OPEN** — no external writeback occurred but caller is told success.

3. **PostgreSQL audit chain** — `engine/hash_chain_sealer.py:77` (`_release_lock`): Logs error and re-raises — **FAIL CLOSED** for lock release failures.

---

## Section 4 — Wiring Audit (Defined vs Called)

Functions whose names contain `verify`, `check`, `gate`, `enforce`, `validate`, or `authorize` in `engine/` and `orchestrator/`.

| Function | Defined At (file:line) | Called At (file:line) | Status |
|---|---|---|---|
| `validate_advisory_provenance` | `engine/advisory_provenance.py:51` | Not found in non-test code | **UNCALLED** |
| `verify_fix` | `engine/autonomous_aider_loop.py:56` | `engine/autonomous_aider_loop.py:95` | CALLED (same module only) |
| `validate_types` | UNVERIFIED (class method referenced) | Not found | UNVERIFIED |
| `check_and_record_defeat` | `engine/defeat_ledger.py:60` | Stubbed in `overnight/self_improver.py:64` as `lambda *a, **k: None` | **UNCALLED** (stubbed no-op) |
| `verify_diff_integrity` | UNVERIFIED (referenced in `engine/multi_file_patcher.py:22` docstring only) | Not found | UNVERIFIED |
| `validate_payload` | `engine/sanitization_common.py:220` | `engine/multi_file_patcher.py:208` | CALLED |
| `validate_mutation_target` | `engine/multi_file_patcher.py:147` | `engine/multi_file_patcher.py:126` | CALLED |
| `validate_openrouter_model_allowed` | `engine/openrouter_catalog.py:332` | `engine/openrouter_catalog.py:510` | CALLED |
| `verify_quorum` | `engine/quorum_verifier.py:24` | Not found in non-test code | **UNCALLED** |
| `check_quota` | `engine/quota_ledger.py:295` | `engine/quota_ledger.py:448` | CALLED |
| `validate_sigma_syntax` | `engine/sigma_parser.py:119` | Not found in non-test code | **UNCALLED** |
| `authorize_transition` | `engine/strict_queue_transitions.py:22` | `engine/strict_queue_transitions.py:57`, `:85` | CALLED |
| `enforce_quorum` | `engine/strict_quorum.py:16` | `engine/development_worker_gate.py:171` | CALLED |
| `enforce_trust_boundary` | `engine/trust_boundary.py:37` | Not found in non-test code | **UNCALLED** |
| `validate_worker_vote` | `engine/worker_vote.py:73` | `engine/strict_quorum.py:50` | CALLED |
| `check_quorum_with_identity` | `engine/worker_vote.py:119` | Not found in non-test code; docstring at `engine/worker_vote.py:6` says "not wired" | **UNCALLED** |
| `verify_integrity` | `orchestrator/model_registry.py:242` | Not found in non-test code | **UNCALLED** |

### Highest-Value Wiring Gaps

1. **`enforce_trust_boundary`** (`engine/trust_boundary.py:37`) — DEFINED but **UNCALLED**. The trust boundary enforcement function exists but is never invoked in production code. `fence_payload_for_llm` and `scan_for_injection` are called directly instead (at `slm_triage_worker.py:176` and `:158`), bypassing the programmatic enforcement wrapper.

2. **`verify_quorum`** (`engine/quorum_verifier.py:24`) — DEFINED but **UNCALLED**. The `QuorumVerifier` class exists but `enforce_quorum` in `strict_quorum.py` is the implementation actually used.

3. **`validate_advisory_provenance`** (`engine/advisory_provenance.py:51`) — DEFINED but **UNCALLED** in non-test code.

4. **`validate_sigma_syntax`** (`engine/sigma_parser.py:119`) — DEFINED but **UNCALLED**.

5. **`check_quorum_with_identity`** (`engine/worker_vote.py:119`) — DEFINED but explicitly noted as "not wired" at `engine/worker_vote.py:6` docstring.

6. **`verify_integrity`** (`orchestrator/model_registry.py:242`) — DEFINED but **UNCALLED**.

7. **`run_development_cycle`** (`engine/development_orchestrator.py:72`) — DEFINED but **UNCALLED** in non-test code (only called from `tests/test_development_orchestrator.py:50,77`). The entire strict cryptographic pipeline (quorum + safety gates + state machine) is not wired to any production entry point.

---

## Section 5 — State Stores and Fallback Behavior

| Store | Writes | Reads | Unavailable Behavior | Fail-Open? |
|---|---|---|---|---|
| **SQLite** (`triage_queue.db`) | `engine/intake_wazuh.py`, `engine/intake_eve.py` | `engine/slm_triage_worker.py`, `engine/queue_manager.py` | `get_db()` raises `RuntimeError` at `slm_triage_worker.py:33-36` | **NO** (FAIL CLOSED) |
| **PostgreSQL** (`audit_chain`) | `engine/hash_chain_sealer.py` | `engine/hash_chain_sealer.py` | `psycopg2` errors propagate; `_release_lock` re-raises at `hash_chain_sealer.py:77` | **NO** (FAIL CLOSED) |
| **Redis** (`swarm_state`) | `overnight/redis_state.py` (`SwarmState`) | `overnight/redis_state.py`, `overnight/self_improver.py:2` | Falls back to local in-memory lists at `redis_state.py:38-40` | **YES** — silent degradation |
| **JSONL** (`improvement_ledger.jsonl`) | `overnight/self_improver.py:_record_ledger` | `engine/memory_store.py:load_records` | Missing file returns empty generator at `memory_store.py:60-61` | **YES** — silent no-op |
| **JSON** (`fix_backlog.json`) | `overnight/self_improver.py:_save_json` | `overnight/self_improver.py:_load_json` | `_load_json` returns `[]` on exception at `self_improver.py:122` | **YES** — silent no-op |
| **JSON** (`openrouter_quota.json`) | `overnight/openrouter_quota.py:_save` | `overnight/openrouter_quota.py:_load` | `_load` raises on corrupt JSON at `openrouter_quota.py:24-27` | **NO** (FAIL CLOSED) |
| **JSON** (`agent_state.json`) | `engine/autonomous_aider_loop.py:save_state` | `engine/autonomous_aider_loop.py:load_state` | Missing file returns default state at `autonomous_aider_loop.py:11-12` | **YES** — silent no-op |

### Authority-Bearing State with Fail-Open Fallback

**Redis distributed locks** (`overnight/redis_state.py:99-106`): When Redis is unavailable, `acquire_lock()` falls back to a local `threading.RLock()` (`redis_state.py:103`). This only protects within a single process — multiple processes (e.g., multiple `continuous_supervisor.sh` instances) can simultaneously acquire the same logical lock. **This is a fail-open authority bypass.**

---

## Section 6 — Trust and Verification Boundaries

| Trust Decision | Computed At (file:line) | Enforced At (file:line) | Status |
|---|---|---|---|
| Worker identity (Ed25519 signature) | `contracts/worker_identity.py` `VoteValidator.validate()` | `engine/strict_quorum.py:34-41` (`enforce_quorum`) → called at `engine/development_worker_gate.py:171` | **Enforced** (but only via `enforce_quorum` path) |
| Worker identity (legacy unsigned) | `engine/development_worker_gate.py:24` (`evaluate_worker_quorum`) | `engine/development_worker_pipeline.py:95` (`evaluate_worker_proposal`) | **Enforced** (legacy path) |
| Model attestation | `engine/model_registry.py:139` (`ModelRouter.route_with_provider`) | `engine/model_registry.py:157-167` (fail_closed for production roles) | **Enforced** (fail_closed) |
| Prompt injection | `engine/trust_boundary.py:14` (`scan_for_injection`) | `engine/slm_triage_worker.py:158` | **Enforced** (forces REVIEW) |
| Trust boundary fencing | `engine/trust_boundary.py:25` (`fence_payload_for_llm`) | `engine/slm_triage_worker.py:176` | **Enforced** |
| Trust boundary enforcement (programmatic) | `engine/trust_boundary.py:37` (`enforce_trust_boundary`) | **NOT CALLED anywhere** | **COMPUTED BUT NEVER ENFORCED** |
| Hash chain integrity | `engine/hash_chain_sealer.py` (PostgreSQL + advisory locks) | `engine/hash_chain_sealer.py:77` (`_release_lock` re-raises) | **Enforced** (FAIL CLOSED) |
| Writeback authorization | `engine/writeback/authorization.py:51` (`create_authorization`) | `engine/writeback/so_cases.py:55-62` (`execute()`) | **Enforced** |
| Queue state transition approval | `engine/strict_queue_transitions.py:22` (`authorize_transition`) | `engine/strict_queue_transitions.py:57-85` (`transition_queue_state`) | **Enforced** |

### Cryptographic Fallback/Default Keys

**`engine/model_registry.py:279,298`**: `SOC_MOCK_LLM_URL` defaults to `http://localhost:11434` (insecure HTTP, no TLS). Also referenced at line 302 with `http://192.168.1.19:12434` — **conflicting defaults**, neither uses HTTPS.

**`overnight/redis_state.py:21-22`**: `REDIS_URL` defaults to `redis://localhost:6379/0` with no password and no TLS (`rediss://`). Warning logged at line 36-39 but connection still proceeds — **insecure default.**

**`scripts/propose_code.py:149-157`**: Computes `diff_sha256` for candidate identification but does NOT verify any cryptographic signature on the diff itself — the hash is used for identification only, not integrity verification.

---

## Section 7 — Configuration Surface

| Env Var | Read At (file:line) | Default | Security-Relevant? |
|---|---|---|---|
| `SOC_MOCK_LLM_URL` | `engine/model_registry.py:279`, `:298`, `:302` | `http://localhost:11434` / `http://192.168.1.19:12434` (conflicting) | **YES** — HTTP, no TLS, points to private IP |
| `SOC_ROUTING_MODE` | `engine/model_registry.py:78-84` | `"production"` | **YES** — controls fail_closed vs cloud fallback |
| `REDIS_URL` | `overnight/redis_state.py:21` | `redis://localhost:6379/0` | **YES** — no TLS, no password by default |
| `REDIS_PASSWORD` | `overnight/redis_state.py:22` | `""` (empty) | **YES** — empty password allowed |
| `OPENROUTER_API_KEY` | `.env.example:5` | `""` (empty) | **YES** — missing key means no cloud LLM |
| `GEMINI_API_KEY` | `.env.example:6` | `""` (empty) | — |
| `SOC_AUTOPILOT_DEVELOPMENT_FREE_ONLY` | `.env.example:28` | `"1"` | Restrictive (free-only mode ON) |
| `ALLOW_PAID_CALLS` | `overnight/llm_client.py:24-29` | Not set (falsy) | Restrictive (blocks paid models unless `true`) |
| `CLOUD_ENABLE_ENV` (`SOC_AUTOPILOT_DEVELOPMENT_CLOUD`) | `engine/aider_provider.py:41` | Not set | **YES** — gates cloud Aider development |
| `SOC_AUTOPILOT_DEVELOPMENT_WORKER` | `engine/development_worker_dispatch.py:58-61` | `"legacy"` | — |
| `GEMINI_CIRCUIT_BREAKER_THRESHOLD` | `engine/consensus_gate.py:19` | `"3"` | — |
| `GEMINI_COOLDOWN_SEC` | `engine/consensus_gate.py:20` | `"300"` | — |
| `SOC_API_URL` | `engine/writeback/so_cases.py:53` | `""` (empty) | **YES** — empty means no external escalation API |
| `SOC_API_KEY` | `engine/writeback/so_cases.py:54` | `""` (empty) | **YES** — empty means no API auth |
| `TRIAGE_DB_PATH` | `engine/intake_wazuh.py:32` | `./data/triage_queue.db` | — |
| `SOC_DB_PATH` | `engine/intake_eve.py:22` | `/var/lib/soc/triage_queue.db` | — |
| `POSTGRES_DSN` | `.env.example:14` | `postgresql://postgres:postgres@localhost:5432/soc_autopilot` | **YES** — default credentials (postgres/postgres) |
| `QUEUE_SERVICE_TOKEN` | `.env.example:88` | `""` (required, no default) | **YES** — required but no default |
| `HMAC_SECRET` | `.env.example:90` | `""` (required, no default) | **YES** — required but no default |

### Permissive Security Defaults

1. **`SOC_MOCK_LLM_URL`** defaults to `http://` (not `https://`) — **insecure default, ON unless explicitly changed.** (`engine/model_registry.py:298`)
2. **`REDIS_URL`** defaults to `redis://` with no password — **insecure default.** (`overnight/redis_state.py:21`)
3. **`POSTGRES_DSN`** defaults to `postgres:postgres` credentials — **insecure default.** (`.env.example:14`)
4. **`SOC_ROUTING_MODE`** defaults to `production` — this is actually restrictive (fail_closed), not permissive.

---

## Section 8 — Dependency and Import Risks

### Circular-Import Workarounds

| File:Line | Workaround Type | Details |
|---|---|---|
| `overnight/self_improver.py:1-2` | `sys.path.insert(0, ...)` at module import | Inserts repo root into `sys.path` before importing `overnight.redis_state` |
| `overnight/self_improver.py:6-13` | Multiple `sys.path.insert(0, ...)` calls | Three separate path insertions for the same repo root |
| `overnight/self_improver.py:29` | Third `sys.path.insert(0, ...)` call | Redundant path manipulation |

### `sys.modules` Stubbing

No module was found that stubs `sys.modules` at import time.

### Silent Import Fallbacks (try/except ImportError → no-op)

| File:Line | Import | Fallback Behavior |
|---|---|---|
| `overnight/self_improver.py:63-64` | `from engine.defeat_ledger import is_ast_defeated, check_and_record_defeat` | `is_ast_defeated = lambda x: False; check_and_record_defeat = lambda *a, **k: None` |
| `overnight/self_improver.py:66-67` | `from engine.multi_file_patcher import parse_multi_file_diff, apply_multi_file_patches` | `parse_multi_file_diff = None; apply_multi_file_patches = None` |
| `overnight/self_improver.py:69-70` | `from engine.reasoning_ledger import record_interaction` | `record_interaction = lambda *a, **k: None` |
| `overnight/self_improver.py:72-73` | `from engine.cer_critic import generate_strategic_constraint` | `generate_strategic_constraint = lambda *a, **k: "Adopt a different algorithmic strategy."` |
| `overnight/self_improver.py:75-76` | `from engine.failure_autopsy import perform_autopsy` | `perform_autopsy = lambda *a, **k: ""` |

These five imports silently degrade to no-op stubs when the corresponding engine module is unavailable. **The defeat ledger, multi-file patcher, reasoning ledger, CER critic, and failure autopsy are all optional dependencies that silently no-op.**

### Additional Silent Fallbacks

| File:Line | Construct | Behavior |
|---|---|---|
| `engine/slm_triage_worker.py:131-147` | `EventEnvelope` validation in try/except | On failure, transitions job to `"failed", "INVALID_ENVELOPE"` — FAIL CLOSED (not silent) |
| `overnight/openrouter_quota.py:24-27` | `_load()` JSON parse | On corrupt JSON, logs error and **raises** — FAIL CLOSED |
| `engine/autonomous_aider_loop.py:11` | `load_state()` | Missing file returns default state — silent no-op |

---

## TOP UNWIRED / FAIL-OPEN PATHS

Ranked by concern level:

| # | Gap | Evidence | Risk |
|---|-----|----------|------|
| 1 | **No gate blocks autonomous commit of bad code** | `engine/autonomous_aider_loop.py:117` — `git commit -n` with no human approval; `verify_fix()` at line 56 only checks syntax/quality/pytest, no security policy | CRITICAL |
| 2 | **`enforce_trust_boundary` defined but never called** | `engine/trust_boundary.py:37` — DEFINED; no callers found in non-test code (grep confirms only its own definition) | HIGH |
| 3 | **Redis fail-open: distributed locks degrade to local thread lock** | `overnight/redis_state.py:38-40, 103` — local `RLock()` doesn't prevent cross-process collisions | HIGH |
| 4 | **`safety_ok` and `regression_ok` default to `True` in `run_development_cycle`** | `engine/development_orchestrator.py:78-79` — callers can bypass safety/regression gates by omission | HIGH |
| 5 | **`run_development_cycle` defined but never called in production** | `engine/development_orchestrator.py:72` — only called from tests; the strict cryptographic pipeline is not wired to any production entry point | HIGH |
| 6 | **`scripts/propose_code.py` dispatches Aider worker without quorum enforcement** | `scripts/propose_code.py:118` — calls `dispatch_development_worker` directly but does NOT call `evaluate_strict_proposal` or enforce quorum | HIGH |
| 7 | **`verify_quorum` defined but never called** | `engine/quorum_verifier.py:24` — UNCALLED in non-test code | MEDIUM |
| 8 | **`validate_advisory_provenance` defined but never called** | `engine/advisory_provenance.py:51` — UNCALLED in non-test code | MEDIUM |
| 9 | **SO Cases API failure falls back to local mock DB (returns success)** | `engine/writeback/so_cases.py:73-83` — FAIL OPEN, caller believes writeback succeeded | MEDIUM |
| 10 | **`check_quorum_with_identity` explicitly not wired** | `engine/worker_vote.py:6` — docstring says "not wired"; only called from tests | MEDIUM |

---

**End of Inventory.** All claims are backed by `file:line` citations from source code. No speculation was used; `UNVERIFIED` markers indicate items that could not be confirmed from available source.