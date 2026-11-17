# P3-1 Swarm Fork-Safety Audit

**Decision Status:** PARTIAL → Decision-ready artifact produced  
**Source:** Codebase-wide grep, systemd unit file check  
**Related:** DECISION_BRIEF.md Section 1 (P3-1), Track B3

---

## 1. Audit Methodology

Searched the entire Python codebase and project directory for forking patterns:

| Search Pattern | Files Searched | Matches |
|----------------|----------------|---------|
| `multiprocessing` | `**/*.py` | 0 |
| `gunicorn` | `**/*.py` | 0 |
| `ProcessPoolExecutor` | `**/*.py` | 0 |
| `os.fork` | `**/*.py` | 0 |
| `Type=forking` | `**/*.service` | 0 (no systemd unit files exist) |

Systemd unit files: None found in repository (`**/*.service` returned empty, `**/systemd/**` returned empty).

---

## 2. Process Model Summary

| Aspect | Finding | Evidence |
|--------|---------|----------|
| Primary runtime | Single-process Python application | All entry points are standard Python scripts/modules |
| Concurrency model | Threading (`threading.Thread`, `threading.Lock`, `threading.RLock`, `threading.Event`) | `engine/development_budget_broker.py`, `engine/consensus_gate.py`, `overnight/redis_state.py` |
| Async model | None (no `asyncio` found in process-spawning contexts) | N/A |
| Multi-process spawning | None | No `multiprocessing`, `subprocess.Popen` for workers, `os.fork`, or `ProcessPoolExecutor` |
| WSGI/Application server | None (no gunicorn, uWSGI, etc.) | No gunicorn config or references |
| Service management | `systemd --user` on Control VM (per ARCHITECTURE.md) | Documented architecture; no unit files in repo |
| Forking sandbox | bubblewrap (bwrap) with `--unshare-cgroup` | `engine/aider_sandbox.py` — bwrap uses clone namespaces, not fork() in the Python process |

**bwrap note:** bubblewrap internally uses `clone()`/`unshare()` for namespace isolation, but this occurs in the bwrap binary, not in the Python process. The Python `subprocess` call to bwrap does not involve `os.fork()` in the calling process.

---

## 3. Fork Risk Assessment

| Risk Factor | Assessment | Rationale |
|-------------|------------|-----------|
| Global singleton + fork corruption | **NOT APPLICABLE** | No forking occurs in the Python codebase |
| Database connection inheritance across fork | **NOT APPLICABLE** | No fork() calls; all DB access is single-process or threaded |
| Redis state corruption across fork | **NOT APPLICABLE** | No fork() calls; Redis access is single-process or threaded with locks |
| Signal handler state after fork | **NOT APPLICABLE** | No fork() calls |

**Risk Level:** NONE — No forking patterns exist in the codebase.

---

## 4. Remediation Needed

**NO ACTION NEEDED.**

The codebase uses a threading-based concurrency model, not multiprocessing. There are no `os.fork()`, `multiprocessing`, `ProcessPoolExecutor`, or `gunicorn` references. No systemd unit files with `Type=forking` exist in the repository.

**Evidence:**
- Zero matches for `multiprocessing|gunicorn|ProcessPoolExecutor|os\.fork|Type=forking` across `**/*.py` and `**/*.service`
- Concurrency is achieved via `threading.Thread` (broker serve thread, worker threads)
- Locks (`threading.Lock`, `threading.RLock`) protect shared state
- `threading.Event` used for stop signaling (`_stop_event` in broker)

---

## 5. Recommended Next Actions for Human Decision

1. **Document as resolved**: No forking → no fork-safety remediation required.
2. **Monitor for future changes**: If `multiprocessing` or `gunicorn` is introduced, revisit this audit and add reconnect logic for DB/Redis connections post-fork.
3. **bwrap namespace isolation confirmed safe**: bwrap uses `clone()` internally, not `os.fork()` in the Python process. No action needed.

---