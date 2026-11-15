# AD-07 Broker Rate Limiting Threshold Analysis

**Decision Status:** PARTIAL → Decision-ready artifact produced  
**Source:** `engine/development_budget_broker.py`, `tests/pipeline/test_development_budget_broker.py`  
**Related:** DECISION_BRIEF.md Section 1 (AD-07), Section 2 (QW-3), Track B1

---

## 1. Current Implementation

| Parameter | Value | File:Line |
|-----------|-------|-----------|
| `_RATE_LIMIT_MAX_CONNECTIONS` | 100 connections | `engine/development_budget_broker.py:67` |
| `_RATE_LIMIT_WINDOW_SECONDS` | 60 seconds | `engine/development_budget_broker.py:68` |
| Rate limit algorithm | Sliding window using `collections.deque` of timestamps | `engine/development_budget_broker.py:204-216` |
| Error returned when exceeded | `{"ok": false, "error": "RATE_LIMITED"}` | `engine/development_budget_broker.py:210-215` |
| Listen backlog | 8 pending connections | `engine/development_budget_broker.py:64` |
| Accept poll interval | 0.25s | `engine/development_budget_broker.py:65` |

### Rate Limiting Logic (`engine/development_budget_broker.py:204-216`)

```python
now = time.monotonic()
window_start = now - _RATE_LIMIT_WINDOW_SECONDS
while self._connection_times and self._connection_times[0] < window_start:
    self._connection_times.popleft()
if len(self._connection_times) >= _RATE_LIMIT_MAX_CONNECTIONS:
    self._send(conn, {"ok": False, "error": "RATE_LIMITED"})
    return
self._connection_times.append(now)
```

The sliding window purges timestamps older than 60 seconds, then rejects new connections if the deque already contains 100 entries within the window. Each accepted connection appends its timestamp.

### Budget Limits (Per Provider, Per Minute/Hour/Day)

Default test budget (`tests/pipeline/test_development_budget_broker.py:10-22`):
- `openrouter`: 3/min, 3/hr, 3/day
- `gemini`: 3/min, 3/hr, 3/day

These are **much more restrictive** than the connection rate limit (100/60s), meaning budget exhaustion typically triggers before rate limiting.

---

## 2. Baseline Metrics (Static Analysis)

The test suite `tests/pipeline/test_development_budget_broker.py` contains 6 test functions:

| Test | Purpose | Status on Windows |
|------|---------|-------------------|
| `test_broker_reserves_shared_budget` | 3 sequential reservations, 3rd returns BUDGET_EXHAUSTED | Cannot run (imports `fcntl`) |
| `test_broker_supports_gemini_in_same_authority` | Gemini budget tracked separately | Cannot run |
| `test_broker_rate_limits_concurrent_connections` | 101+ connections → RATE_LIMITED | Cannot run |
| `test_broker_rejects_invalid_requests` | Malformed JSON, missing fields | Cannot run |
| `test_broker_allows_allowed_providers` | Allowlist enforcement | Cannot run |
| `test_broker_context_manager` | Context manager lifecycle | Cannot run |

**Command to reproduce on Linux:**
```bash
pytest tests/pipeline/test_development_budget_broker.py -v -m linux_only
```

**Note:** The test module is marked `pytest.mark.linux_only` at line 7 because `engine/development_budget_broker.py` imports `fcntl` (Unix-only) via `overnight/budget_manager.py:31`. On Windows, collection fails with `ModuleNotFoundError: No module named 'fcntl'`. Rate limiting behavior must be verified on a Linux runner.

---

## 3. Recommended Threshold Range

| Threshold | Connections/60s | Use Case | Risk |
|-----------|----------------|----------|------|
| Conservative | 25–50 | Small dev team (2–5 workers) | Low false rejection, minimal DoS protection |
| **Default (current)** | **100** | Typical deployment | Balanced; budget exhaustion hits first |
| Aggressive | 200–500 | High-concurrency CI/CD | Higher DoS surface, but still below socket limits |

### Rationale

- **Current default (100/60s)** is appropriate because:
  1. Budget limits (3–10 per minute per provider) exhaust long before 100 connections
  2. Unix socket backlog of 8 means OS-level queuing is already limited
  3. Each connection is short-lived (single request/response)
  4. Sliding window automatically recovers after 60 seconds

### Trade-offs

| Setting Too Low (< 50/60s) | Setting Too High (> 200/60s) |
|----------------------------|------------------------------|
| False rejections during burst CI/CD | DoS via rapid socket connections |
| Legitimate workers blocked mid-batch | Connection exhaustion under attack |
| Increased retry storms from workers | File descriptor pressure on broker |

---

## 4. Recommended Next Actions for Human Decision

1. **Confirm threshold**: Is 100 connections/60s acceptable for production? Consider production worker count × peak concurrent reserve calls.
2. **Add per-client rate limiting**: Currently rate-limited globally per broker instance. Consider tracking per-socket-client or per-provider.
3. **Add metrics**: Emit `broker_connections_total` and `broker_rate_limited_total` counters for observability.
4. **Run on Linux**: Execute `pytest tests/pipeline/test_development_budget_broker.py -v -m linux_only` on a Linux CI runner to validate rate limiting under concurrent load.

---

## 5. Reproduction Command

```bash
# On Linux CI runner:
pytest tests/pipeline/test_development_budget_broker.py -v -m linux_only --tb=long
```

Or to run only rate-limit-specific tests:
```bash
pytest tests/pipeline/test_development_budget_broker.py -v -k rate_limit -m linux_only
```

---