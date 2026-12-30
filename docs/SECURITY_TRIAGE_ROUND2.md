# SECURITY TRIAGE ROUND 2 — Verdicts

Evidence-only investigation. No code changes made. Only file created: this document.

## Verdict Summary Table

| # | Test | Verdict | Primary Evidence |
|---|------|---------|------------------|
| 1 | `tests/pipeline/test_aider_budget_shim.py::test_metadata_network_gate_blocks_requests` | **TEST BUG** | Test imports `engine.aider_budget_shim` directly without mocking `litellm` (fails at `engine/aider_budget_shim.py:18` `import litellm`). Other tests in same file use `_load_shim()` which injects a mock `litellm` into `sys.modules` first. Additionally, `tests/conftest.py` autouse fixture `neutralize_network` patches `requests.get` to return a `MagicMock`, which would bypass the gate entirely even if import succeeded. |
| 2 | `tests/test_git_isolation_validate_branch_name.py::test_absolute_path` | **PRODUCT BUG** | `engine/git_isolation.py:36` uses `os.path.isabs(branch_name)` which returns `False` for `/etc/passwd` on Windows (forward-slash paths are not absolute on Windows). Segment check at line 40-41 splits by `/` producing `["", "etc", "passwd"]` — none match `_BRANCH_NAME_FORBIDDEN` (`{"..", "/", "\\", "\x00"}`). |
| 2 | `tests/test_git_isolation_validate_branch_name.py::test_null_byte` | **PRODUCT BUG** | `engine/git_isolation.py:40-41` checks `segment in _BRANCH_NAME_FORBIDDEN` (exact match `"\x00"`) or `".." in segment`. `"feature\x00"` is not equal to `"\x00"` and does not contain `".."`. Null byte is contained within a segment but not detected. |
| 3 | `tests/test_hash_chain_crash_simulation.py` (all 4 tests) | **TEST BUG** | `psycopg2` is installed in this environment, so real `psycopg2.extras.execute_values` is imported by `engine/hash_chain_sealer.py:240` (`from psycopg2.extras import execute_values`). The real `execute_values` accesses `cur.connection.encoding` at `psycopg2/extras.py:1287`. `SQLiteCursor` (defined in test file) has no `.connection` attribute. Production code does not directly access `.connection` — the test's wrapper is incomplete. |
| 4 | `tests/test_writeback_authorization.py::test_successful_bounded_writeback` | **PRODUCT BUG** | `KeyError: 'event_id'` at `engine/soc_pipeline.py:196` in `_build_strict_prompt`. Timeline entries created by `CorrelationState.add_events` at `engine/correlation_engine.py:44` are `{"timestamp": event.received_at.isoformat()}` — they contain only `timestamp`, not `event_id`. `_build_strict_prompt` expects both keys. |

## Known Issue (Vacuous Pass)

| Test | Issue | Evidence |
|------|-------|----------|
| `tests/test_correlation_streaming.py::test_expired_incidents` | Passes VACUOUSLY — `CorrelationState.add_events([])` returns `[]` because there are no events to process, not because of any expiry logic. `CorrelationState` has no expiry mechanism at all. | `engine/correlation_engine.py:27-38` — `add_events` only appends new incidents; no filtering by age/timestamp. The 3-hour-old event is simply never matched because `add_events([])` processes zero events. |

## Detailed Findings

### 1. Metadata Network Gate — TEST BUG

**Test file**: `tests/pipeline/test_aider_budget_shim.py:211`  
**Product file**: `engine/aider_budget_shim.py`

The test `test_metadata_network_gate_blocks_requests` expects `requests.get("https://raw.githubusercontent.com/...")` to raise `RuntimeError` with match "metadata network request blocked".

**Why it fails**:

1. **Import failure**: The test does `import engine.aider_budget_shim as module` directly at line 212. The module has a top-level `import litellm` at line 18. `litellm` is not installed in this environment → `ModuleNotFoundError`. All other tests in this file use `_load_shim()` (line 12-32) which injects a mock `litellm` into `sys.modules` before importing the module. This test does not.

2. **Conftest interference**: Even if import succeeded, `tests/conftest.py:28-35` has an autouse fixture `neutralize_network` that patches `requests.get` to return a `MagicMock(status_code=200, ...)`. This means `requests.get()` would return a mock response instead of raising `RuntimeError`, bypassing the gate entirely.

**Product code assessment**: The gate implementation in `engine/aider_budget_shim.py` is correct:
- `_METADATA_BLOCKED_HOSTS = frozenset({"raw.githubusercontent.com"})` (line 34)
- `_is_blocked_metadata_url()` returns `True` for blocked hosts and for `openrouter.ai` non-API paths (lines 47-57)
- `_install_metadata_network_gate()` patches `requests.sessions.Session.request` to check and block (lines 62-88)

**Verdict**: TEST BUG — test infrastructure doesn't set up required mocks, and conftest neutralizes the HTTP layer the gate is meant to protect.

---

### 2. Branch Name Validation — PRODUCT BUG

**Test file**: `tests/test_git_isolation_validate_branch_name.py`  
**Product file**: `engine/git_isolation.py:27-41`

**Existing rejection rules** (`engine/git_isolation.py:27-41`):
1. Empty branch name (line 34: `if not branch_name`)
2. Absolute paths via `os.path.isabs()` (line 36)
3. Path traversal segments `".."` within a segment (line 41: `".." in segment`)
4. Exact forbidden segments: `".."`, `"/"`, `"\\"`, `"\x00"` (line 40: `segment in _BRANCH_NAME_FORBIDDEN`)

**Missing rules**:
- **Absolute path on Windows**: `os.path.isabs("/etc/passwd")` returns `False` on Windows because Windows considers absolute paths to start with a drive letter (e.g., `C:\`) or UNC share (`\\server\share`). A forward-slash path like `/etc/passwd` is relative on Windows.
- **Null byte within segment**: The check `segment in _BRANCH_NAME_FORBIDDEN` only matches if the entire segment equals `"\x00"`. `"feature\x00"` contains a null byte but is not equal to `"\x00"`. Should check `"\x00" in segment`.
- **Leading slash**: Splitting `"/etc/passwd"` by `/` produces `["", "etc", "passwd"]`. The empty string `""` is not in `_BRANCH_NAME_FORBIDDEN`. A leading `/` should be rejected.

**Verdict**: PRODUCT BUG — `_validate_branch_name` is missing validation rules for absolute paths (platform-independent), null bytes contained within segments, and leading slashes.

---

### 3. Hash Chain Crash Simulation — TEST BUG

**Test file**: `tests/test_hash_chain_crash_simulation.py`  
**Product file**: `engine/hash_chain_sealer.py:240`

All 4 tests fail with `AttributeError: 'SQLiteCursor' object has no attribute 'connection'`.

**Root cause**: `psycopg2` IS installed in this environment. The test file's mock-psycopg2 block (lines 60-73) is skipped because `import psycopg2` succeeds. Therefore `engine/hash_chain_sealer.py` imports the real `psycopg2.extras.execute_values` (line 23: `from psycopg2.extras import execute_values`).

When `insert_chain_links` calls `execute_values(cursor, insert_query, rows_to_insert)` at line 240, the real `execute_values` accesses `cur.connection.encoding` at `psycopg2/extras.py:1287`. `SQLiteCursor` (defined in the test file at lines ~80-115) has no `.connection` attribute.

**Product code assessment**: `engine/hash_chain_sealer.py` does not directly access `.connection` on any cursor. It uses `execute_values` from psycopg2, which expects a real psycopg2 cursor. This is correct for production use with PostgreSQL.

**Verdict**: TEST BUG — `SQLiteCursor` wrapper in the test file does not implement the full psycopg2 cursor interface (missing `.connection` attribute). The test should either add `.connection` to `SQLiteCursor` or mock psycopg2 properly.

---

### 4. Writeback Authorization — PRODUCT BUG

**Test file**: `tests/test_writeback_authorization.py:41-45`  
**Product file**: `engine/soc_pipeline.py:49-50, 196`

The test `test_successful_bounded_writeback` expects `decision.authorized_action == "REVIEW_REQUIRED"` and `"REVIEW_REQUIRED" in writeback_result`. It gets `PIPELINE_FAIL_CLOSED`.

**Root cause**: `KeyError: 'event_id'` at `engine/soc_pipeline.py:196` in `_build_strict_prompt`:

```python
for entry in timeline:
    sections.append(f"- {entry['timestamp']}: {entry['event_id']}")
```

Timeline entries are created by `CorrelationState.add_events` at `engine/correlation_engine.py:44`:
```python
timeline=[{"timestamp": event.received_at.isoformat()}]
```

Entries only have `timestamp`, not `event_id`. The `KeyError` propagates up through `process_alerts` and is caught by `except Exception` at `soc_pipeline.py:140`, which returns `PIPELINE_FAIL_CLOSED`.

**Policy evaluation is correct**: `evaluate_deterministic_policy` with `action="ESCALATE"`, `severity="LOW"`, `authoritative_trusted_source=True` correctly returns `REVIEW_REQUIRED` (`engine/deterministic_policy.py:50`). The failure occurs before the writeback stage, during prompt building.

**Verdict**: PRODUCT BUG — `_build_strict_prompt` at `soc_pipeline.py:196` accesses `entry['event_id']` but timeline entries only contain `timestamp` (set at `correlation_engine.py:44`). The timeline entry format is inconsistent between producer and consumer.

---

## Recommendations (No Fixes Applied)

1. **Test 1**: Fix test to use `_load_shim()` or inject `litellm` mock before import; address `conftest.py` `neutralize_network` interference with `requests.get`.
2. **Test 2**: Add platform-independent absolute path detection (check for leading `/` or drive letter patterns); add `"\x00" in segment` check for null bytes.
3. **Test 3**: Add `.connection` property to `SQLiteCursor` or ensure psycopg2 is mocked when using SQLite stand-in.
4. **Test 4**: Make timeline entries consistent — either add `event_id` to entries in `CorrelationState.add_events`, or make `_build_strict_prompt` handle missing `event_id`.
5. **Known issue**: Implement expiry logic in `CorrelationState` so `test_expired_incidents` tests actual behavior rather than passing vacuously.
