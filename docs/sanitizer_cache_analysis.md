# P3-4 Sanitizer Cache Staleness Analysis

**Decision Status:** PARTIAL → RESOLVED IN PASS 7  
**Source:** `engine/sanitization_common.py`, caller inventory  
**Related:** DECISION_BRIEF.md Section 1 (P3-4), Track A [A2] QW-7, Track B5

---

## 1. Current Behavior

### Cache Mechanism (`engine/sanitization_common.py:70–90`)

```python
@lru_cache(maxsize=1)
def _compile_cached_patterns(pattern_names_key: str) -> re.Pattern[str]:
    """Compile all SECRET_PATTERNS into a single combined regex (cached).

    The cache key is a comma-separated sorted string of pattern names.
    Call :func:`reload_allowlist` or :func:`add_pattern` to invalidate
    this cache when patterns change at runtime.
    """
    ...
```

- **Cache type**: `functools.lru_cache(maxsize=1)` — single entry
- **Cache key**: Comma-separated sorted pattern names (string)
- **Invalidation**: `_compile_cached_patterns.cache_clear()` called on pattern changes

### `reload_allowlist()` — `engine/sanitization_common.py:97–100`

```python
def reload_allowlist() -> None:
    """Reload and recompile allowlist patterns from SECRET_PATTERNS."""
    _compile_cached_patterns.cache_clear()
```

### `add_pattern()` — `engine/sanitization_common.py:106–116`

```python
def add_pattern(key: str, pattern: str, redaction_type: str = "full") -> None:
    ...
    SECRET_PATTERNS[key] = {"pattern": pattern, "redaction_type": redaction_type}
    REGEX_RULES[key] = pattern
    _compile_cached_patterns.cache_clear()
```

Both methods **already call `cache_clear()`** after modifying `SECRET_PATTERNS`, ensuring the compiled regex cache is invalidated and the next `sanitize_payload()` call recompiles with updated patterns.

---

## 2. Caller Inventory

| Caller | File:Line | Calls `reload_allowlist()` | Calls `add_pattern()` | Clears cache after call? |
|--------|-----------|---------------------------|----------------------|--------------------------|
| `reload_allowlist()` | `engine/sanitization_common.py:97` | N/A (definition) | N/A | Yes — calls `cache_clear()` internally |
| `add_pattern()` | `engine/sanitization_common.py:106` | N/A | N/A (definition) | Yes — calls `cache_clear()` internally |
| `reload_allowlist()` (deprecated wrapper) | `engine/sanitization_pipeline.py:359` | Yes | No | Yes — delegates to `sanitization_common.reload_allowlist()` |
| `add_pattern()` (deprecated wrapper) | `tools/sanitization_redaction_check.py:365` | No | Yes | Yes — delegates to `sanitization_common.add_pattern()` |
| `test_sanitizer_cache_clear_on_reload_allowlist()` | `tests/test_sanitizer_cache_clear.py:26` | Yes | No | Yes |
| `test_sanitizer_cache_clear_on_add_pattern()` | `tests/test_sanitizer_cache_clear.py:40` | No | Yes | Yes |
| `test_sanitizer_cache_clear_pattern_update_and_sanitize()` | `tests/test_sanitizer_cache_clear.py:54` | Yes | Yes | Yes |
| `test_sanitizer_cache_clear_existing_patterns_after_reload()` | `tests/test_sanitizer_cache_clear.py:79` | Yes | No | Yes |

### Deprecated Wrappers

- `engine/sanitization_pipeline.py:359` — `reload_allowlist()` calls `_deprecation_warning("reload_allowlist")` then delegates to `sanitization_common.reload_allowlist()`
- `tools/sanitization_redaction_check.py:365` — `add_pattern()` calls `_deprecation_warning("add_pattern")` then delegates to `_get_default_sanitizer().add_pattern(...)`

Both deprecated wrappers ultimately call the canonical implementations in `sanitization_common.py`, which clear the cache.

---

## 3. Gap Confirmation

**No gap exists.** Both `reload_allowlist()` and `add_pattern()` in `engine/sanitization_common.py` already call `_compile_cached_patterns.cache_clear()` immediately after modifying `SECRET_PATTERNS`. Pattern updates take effect on the next call to `sanitize_payload()` (or any function using `_compile_cached_patterns`).

**Track A [A2] (QW-7)** verified this fix:
- Added `cache_clear()` calls (already present in codebase from prior work)
- Created `tests/test_sanitizer_cache_clear.py` with 4 tests, all passing
- Verification: `pytest -k test_sanitizer_cache_clear` → PASS

---

## 4. Recommended Next Actions for Human Decision

1. **Mark P3-4 as RESOLVED**: Cache invalidation is already implemented and tested.
2. **Monitor for new callers**: If new code modifies `SECRET_PATTERNS` directly (bypassing `reload_allowlist()`/`add_pattern()`), ensure it also calls `cache_clear()`.
3. **Consider cache key improvement**: Current cache key is pattern names string. Could include a hash of pattern values for additional safety (optional, low priority).

---