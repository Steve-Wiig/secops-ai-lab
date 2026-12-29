# Security Model — SOC Autopilot Experimental Research Lab

**Status:** Experimental research lab. This document describes the security model as implemented and as planned. Controls marked "planned" or "not yet enforced" are aspirational and should not be relied upon for security.

---

## Core Principle

**A model can suggest. Code and policy validate. Actions stay bounded. Evidence is recorded. People remain accountable.**

LLM output is treated as untrusted input, not authorization to act. Every consequential action must pass through deterministic code validation before execution.

---

## Implemented Controls (Enforced in Code)

### 1. Filesystem Containment

**Component:** `engine/multi_file_patcher.py`  
**Status:** ✅ Implemented and tested

File-mutation operations are constrained to a well-defined repository root. The `_p0_mutation_boundary` function rejects symlink escapes and path traversal. `validate_mutation_target` ensures resolved paths stay within the repository root. Mutations go through `_p0_safe_open`, which guards write/append operations.

**Tests:** `tests/test_multi_file_patcher.py` (7 tests, all passing)

**Limitation:** Guards cover `engine/multi_file_patcher.py` paths but may not cover every file-write path in the codebase.

### 2. Protected Kernel Enforcement

**Component:** `engine/protected_kernel.py`  
**Status:** ✅ Implemented

The `assert_not_protected` function acts as a final guard: even if a file is explicitly authorized, mutations to safety-critical paths are refused.

**Limitation:** No dedicated test coverage found for this function.

### 3. Human-Verified Gate on Ledger Mutations

**Component:** `engine/ledger.py`  
**Status:** ✅ Implemented and tested

The `LedgerEvent` dataclass enforces human verification via `_p0_human_gate`, which raises an exception if `human_verified` is `False`. The gate sits below the authorization boundary.

**Tests:** `tests/test_ledger.py` (5 tests, all passing)

**Limitation:** Covers ledger mutations where the gate is applied; may not cover every state-changing operation across all subsystems.

### 4. Fail-Closed LLM Inference

**Component:** `engine/llm_interpreter.py`  
**Status:** ✅ Implemented

Network errors, timeouts, and HTTP failures trigger `InferenceFailed`, halting the pipeline rather than silently degrading.

**Limitation:** No dedicated test coverage found.

### 5. Exact-Match Patch Enforcement

**Component:** `engine/multi_file_patcher.py`  
**Status:** ✅ Implemented and tested

`apply_multi_file_patches` raises `ValueError` if the exact search text is not found, preventing partial or incorrect patches. Ambiguous matches (multiple exact matches) are also rejected.

**Tests:** `tests/test_multi_file_patcher.py` (7 tests, all passing)

### 6. Production Fail-Closed Routing

**Component:** `engine/model_registry.py`  
**Status:** ⚠️ Partially implemented

`LocalInferenceUnavailableError` is raised when `SOC_ROUTING_MODE=production` and no local provider exists for the requested role. Cloud/development inference requires `SOC_ROUTING_MODE=development`.

**Limitation:** Enforcement scope not fully tested across all model routing paths.

---

## Planned / Not Yet Enforced Controls

The following controls are design goals described in documentation but are **not yet enforced** across the codebase:

| Control | Planned Location | Status | Notes |
|---------|-----------------|--------|-------|
| Redis password authentication on all connections | Not implemented | ❌ Not yet enforced | Referenced in design; no implementation found |
| SHA-256 hash verification of patch payloads | Not implemented | ❌ Not yet enforced | Referenced in design; no implementation found |
| HMAC payload signing for job origin | `edge/pi_consumer.py` exists | ⚠️ Partial | File exists; enforcement scope not verified |
| Strict `ALLOWED_TRANSITIONS` lifecycle state machine | Not implemented | ❌ Not yet enforced | Referenced in design; no implementation found |
| Single source of truth (`ledger_event_id`) across downstream systems | Not implemented | ❌ Not yet enforced | Referenced in design; no implementation found |
| Pi critic output limited to `PI_APPROVED`/`PI_REJECTED` | `edge/pi_consumer.py` exists | ⚠️ Partial | File exists; enforcement scope not verified |
| Zero bare `except:` blocks | Repository-wide | ❌ Not enforced | 4 bare `except:` blocks remain in `tools/web_ui/server.py` |
| Dependency pinning to exact versions | `requirements.txt` exists | ⚠️ Partial | File exists; pinning status not verified |

---

## Test Coverage Summary

| Module | Tests | Passing |
|--------|-------|---------|
| `engine/correlation_engine.py` | 14 | ✅ Yes |
| `engine/multi_file_patcher.py` | 7 | ✅ Yes |
| `engine/ledger.py` | 5 | ✅ Yes |
| `engine/protected_kernel.py` | 0 | N/A |
| `engine/llm_interpreter.py` | 0 | N/A |
| `engine/model_registry.py` | 0 | N/A |
| `tools/web_ui/server.py` | N/A | Contains 4 bare `except:` blocks |

---

## What This Is Not

- **Not a production SOC platform.** Components are research-grade and may be incomplete or unintegrated.
- **Not suitable for unattended incident response.** Human review is required where gates are implemented, but not all code paths are gated.
- **Not a comprehensive security boundary.** Several planned controls are not yet enforced.

---

## Changes to This Model

This security model describes the current state of the codebase. As new controls are implemented and tested, this document should be updated to reflect reality, not aspiration.