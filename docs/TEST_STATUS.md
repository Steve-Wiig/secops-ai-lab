# Test Status — SOC Autopilot Security Lab

**Phase:** 0 — Read-only diagnostic. No source modified.  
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
| `fcntl` not available on Windows | `overnight/budget_manager.py:31` imports `fcntl` (Unix-only). Blocks import of `overnight.budget_manager` and dependent modules on Windows. | Any test importing `overnight.budget_manager`, `overnight.redis_state`, `overnight.llm_client`, or transitively `engine.aider_development_worker`, `engine.consensus_gate`, etc. |
| Missing optional dependencies | `redis` package is installed (verified), but some `overnight/` modules may still fail import due to `fcntl` dependency chain. | `overnight.redis_state`, `overnight.budget_manager`, `overnight.llm_client` |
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
| `fcntl` | **NOT available** | Unix-only module; cannot be installed on Windows |

---

## Platform-Specific Import Issues

| Module | Issue | Platform | Workaround |
|--------|-------|----------|------------|
| `overnight/budget_manager.py` | `import fcntl` at line 31 | Windows | Wrap in `try/except ImportError`; degrade gracefully (no file locking) |
| `overnight/redis_state.py` | Imports `redis` (installed) but may depend on `fcntl` transitively | Windows | Same as above |
| `overnight/llm_client.py` | `sys.path.insert` hack at lines 1-3 | All | Works but fragile; replace with proper import |
| `tests/test_*.py` (AF_UNIX) | `pytest.mark.linux_only` | Windows | Automatically skipped by pytest |

---

## Quality Gate Status

`tools/quality_gate.py` can run, but requires `PYTHONIOENCODING=utf-8` on Windows due to emoji characters in print statements (cp1252 codec cannot encode them).

**Command:**
```bash
$env:PYTHONIOENCODING='utf-8'; python tools/quality_gate.py
```

**Last run result:**
- P0 Critical: 0
- P1 Warnings: 12 (all "Blocking call" pattern matches)
- Exit code: 0 (P0 clean)

**P1 False Positives on Windows:** All 12 P1 warnings are for blocking calls (`sqlite3.connect`, `time.sleep`) in files under `overnight/` and `engine/`. The quality gate's `is_async_context()` function checks `rel.startswith('overnight/')` but on Windows paths use backslashes (`overnight\`), so these files are incorrectly classified as async-capable. This is a known bug (see REMEDIATION_PLAN finding G4).

**P0 Silent Failure Scan:** The AST-based scan correctly detected no `pass`-only except handlers across the codebase.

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
