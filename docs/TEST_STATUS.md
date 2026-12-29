# Test Status — SOC Autopilot Security Lab

**Phase:** 0 → Phase 1 P0 complete. P0-1, P0-2, P0-3 implemented and committed on branch `wip/pre-aider-20261228-175842`. Source modified: `engine/ledger.py`, `engine/multi_file_patcher.py`, `engine/correlation_engine.py`.  
**Python:** 3.14.0 (Windows 11, AMD64)  
**Date:** 2026-12-28

---

## How to Run Tests

```bash
# Install dependencies (already pinned in requirements.txt)
pip install -r requirements.txt

# Run all tests (Linux-only tests are skipped on Windows)
pytest

# Run only non-Linux tests explicitly
pytest -m "not linux_only"

# Collect tests without running
pytest --collect-only -q

# Compile-check all Python files (syntax check only)
python -m compileall -q .
```

---

## Current Test Blockers

| Blocker | Detail | Affected Tests/Modules |
|---------|--------|------------------------|
| AF_UNIX socket tests | Tests using `AF_UNIX` domain sockets are Linux-only (`@pytest.mark.linux_only`). Automatically skipped on Windows. | Tests marked `linux_only` |
| Git worktree tests | Some tests require Git worktree operations. May need Git installed and configured. | Tests using worktree-based fixtures |

---

## Missing Optional Dependencies

| Package | Status | Notes |
|---------|--------|-------|
| `pytest` | Installed (8.0) | Test runner |
| `redis` | Installed | Redis client for queue/state modules |
| `fastapi` | Installed | Web API framework |
| `prometheus-client` | Installed | Metrics exposition |
| `requests` | Installed | HTTP client (used by `llm_client.py`) |
| `psycopg2-binary` | Listed in requirements | PostgreSQL driver; import not tested |
| `numpy` | Listed in requirements | Used by sentence-transformers; import not tested |
| `pyyaml` | Listed in requirements | YAML parsing; import not tested |
| `sentence-transformers` | Listed in requirements | Embeddings; import not tested |
| `tenacity` | Listed in requirements | Retry library; import not tested |
| `jsonschema` | Listed in requirements | Schema validation; import not tested |

---

## Platform-Specific Import Issues

| Module | Issue | Platform | Workaround |
|--------|-------|----------|------------|
| `overnight/budget_manager.py` | Platform guard already in place (lines 34-38): fcntl imported only on non-Windows, None on Windows | Windows | Already resolved |
| `overnight/redis_state.py` | Does not import fcntl directly; no transitive fcntl dependency found | Windows | No import blocker |
| `overnight/llm_client.py` | `sys.path.insert` hack at lines 1-3 | All | Works but fragile; replace with proper import |
| `tests/test_*.py` (AF_UNIX) | `pytest.mark.linux_only` | Windows | Automatically skipped by pytest |

---

## P0 Test Results (Verified)

| Test File | Tests | Result | Notes |
|-----------|-------|--------|-------|
| `tests/test_ledger.py` | 5 | PASSED | P0-1: `_p0_human_gate` fail-closed, human_verified enforcement, type/schema validation |
| `tests/test_multi_file_patcher.py` | 7 | PASSED | P0-2: exact-match success, mismatch fail-closed, no-match fail-closed, path traversal blocked |
| `tests/test_mutation_boundary.py` | 6 passed, 1 deselected | PASSED | P0-2: exact match, ambiguous rejected, normalized match rejected, no match rejected, path traversal; symlink test deselected (Windows `WinError 1314` — admin privileges required for symlink creation, pre-existing) |
| `tests/test_correlation_engine.py` | 6 | PASSED | P0-3: missing attribute/method raises `AttributeError`, existing methods work, ingest groups alerts, get_summary keys |

**Total: 24 passed, 1 deselected (pre-existing Windows symlink privilege issue)**

## Quality Gate Status

`tools/quality_gate.py` can run, but requires `PYTHONIOENCODING=utf-8` on Windows due to emoji characters in print statements (cp1252 codec cannot encode them).

**Command:**
```bash
$env:PYTHONIOENCODING='utf-8'; python tools/quality_gate.py
```

**P1-1 Fix — Before / After (Windows path separator bug in `is_async_context`):**

| Metric | Before (buggy) | After (fixed) |
|--------|----------------|---------------|
| Total issues | 14 | 5 |
| P0 Critical | 2 | 2 |
| P1 Warnings | 11 | 2 |
| Allowlisted (ℹ️) | 1 | 1 |

**P1 False Positives Eliminated:** 9 `overnight/` files were incorrectly flagged as "Blocking call" because `is_async_context()` checked `rel.startswith('overnight/')` but on Windows `os.path.relpath` returns backslash-separated paths (`overnight\...`). The fix normalizes `rel` to forward slashes before prefix comparison (`tools/quality_gate.py:61`).

**Remaining P1 Warnings (legitimate):**
- `engine/autonomous_aider_loop.py:56` — blocking call in async-capable file
- `engine/block_worker.py:117` — blocking call in async-capable file

**Remaining P0 Issues (pre-existing, not in P1 scope):**
- `tests/test_ledger.py:59` — pass-only except handler
- `tests/test_ledger.py:72` — pass-only except handler

**P0 Silent Failure Scan:** The AST-based scan correctly detects `pass`-only except handlers across the codebase.

---

## Test File Inventory

| Directory | Count | Notes |
|-----------|-------|-------|
| `tests/` | ~250+ test files | Includes `test_placeholder.py` files (minimal stubs) |
| `tests/contracts/` | Contract model tests | SLM recommendation, etc. |
| `tests/engine/` | Engine component tests | Inference boundary, etc. |
| `tests/pipeline/` | Pipeline tests | Aider worker, budget broker, consensus gate, etc. |
| `tests/eval_soc/` | SOC evaluation tests | Wazuh ground truth |
| `tests/helpers/` | Test helper utilities | Crypto test helpers |

**Placeholder tests:** Multiple test files contain only `test_placeholder` (e.g., `tests/test_correlation_engine.py`, `tests/test_development_worker_pipeline.py`, `tests/test_intake_api.py` has real tests). These should be replaced with substantive tests, not deleted.

---

## Diagnostic Results (Read-Only)

| Command | Result |
|---------|--------|
| `git status --porcelain` | Clean (no modifications) |
| `python -m pytest --collect-only -q` | 1000+ tests collected, exit 0 |
| `python -m compileall -q .` | Pass, no syntax errors |
| `python tools/quality_gate.py` (with UTF-8) | 0 P0, 12 P1, exit 0 |
| `import redis` | Success |
| `import fastapi` | Success |
| `import prometheus_client` | Success |
| `import fcntl` | ModuleNotFoundError (expected on Windows) |
| `.gitignore` blanket `overnight/` rule | Removed — replaced with comment. Specific artifact rules (`overnight/*.json`, `overnight/*.jsonl`, `__pycache__/`, `*.bak*`, etc.) continue to cover generated artifacts without hiding Python source. `git check-ignore -v` returns nothing for `overnight/budget_manager.py`, `overnight/llm_client.py`, `overnight/redis_state.py`. No untracked artifacts exposed. |
