# P3-2 OpenRouter Catalog Cache Integrity Threat Model

**Decision Status:** PARTIAL → Decision-ready artifact produced  
**Source:** `engine/openrouter_catalog.py`  
**Related:** DECISION_BRIEF.md Section 1 (P3-2), Track B4

---

## 1. Cache Implementation

### `write_cache()` — `engine/openrouter_catalog.py:145–156`

```python
def write_cache(models: list[JsonDict], *, path: Path = CACHE_PATH) -> None:
    """Persist the catalog to disk, atomically, with a fetch timestamp."""
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "fetched_at": int(time.time()),
        "models": models,
    }

    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n"
    )
    temporary.replace(path)
```

- **Atomic write**: Writes to `.tmp` file then `replace()` (atomic on same filesystem)
- **No HMAC/signature**: No integrity verification data written
- **No encryption**: Plaintext JSON
- **Cache path**: `runtime/openrouter_model_catalog.json` (`CACHE_PATH` constant, line 58)
- **Payload fields**: `fetched_at` (unix timestamp), `models` (raw catalog list)

### `read_cache()` — `engine/openrouter_catalog.py:158–180`

```python
def read_cache(
    *,
    path: Path = CACHE_PATH,
    max_age_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
) -> list[JsonDict] | None:
    """Read the cached catalog if present and not older than allowed."""
    try:
        payload = json.loads(path.read_text())
        fetched_at = int(payload["fetched_at"])
        models = payload["models"]

        if time.time() - fetched_at > max_age_seconds:
            return None

        if not isinstance(models, list):
            return None

        return models
    except (OSError, ValueError, KeyError, TypeError):
        return None
```

- **TTL validation**: Rejects if older than `DEFAULT_CACHE_TTL_SECONDS` (900s = 15 min, line 59)
- **Structure validation**: Checks `models` is a list
- **No integrity check**: No HMAC, signature, or hash verification
- **Fail-open on corruption**: Returns `None` on any parse error → caller falls back to live fetch

### `get_catalog()` — `engine/openrouter_catalog.py:182–200`

Returns cached catalog if fresh; otherwise fetches live and writes cache. Live fetch requires valid API key (`fetch_catalog()`, line 100–126).

---

## 2. Threat Model

### Attack Surface

| Attack Vector | Who Can Exploit | Impact | Likelihood |
|---------------|-----------------|--------|------------|
| Cache file tampering | Any user/process with write access to `runtime/` directory | Poisoned catalog → wrong model allowlist decisions | Medium (local filesystem access required) |
| Cache replay (stale data) | Attacker who can modify file timestamps | Returns outdated model list; may include recently-removed models or exclude new ones | Low (TTL limits staleness to 15 min) |
| Cache injection via write path | Compromised process that calls `write_cache()` | Full control over cached model data | Low (only legitimate callers write cache) |

### Impact of Poisoned Catalog

A poisoned catalog could:

1. **Remove legitimate models**: Attacker removes approved models from `data` list → `is_model_allowed()` returns False → legitimate LLM calls blocked (availability impact)
2. **Add unauthorized models**: Attacker adds models not in allowlist → if filtering logic trusts cache blindly, unauthorized models could be used (confidentiality/integrity impact)
3. **Alter pricing data**: `is_free_model()` checks `pricing` dimensions → poisoned pricing could mark paid models as free or vice versa (policy bypass)

**Mitigating factor:** `validate_openrouter_model_allowed()` (fail-closed) is called on catalog entries. If the catalog is poisoned but the validation function still checks against known-good patterns, some attacks are mitigated. However, if the catalog itself is the source of truth for allowed models, poisoning is effective.

---

## 3. HMAC Overhead Estimate

| Operation | Estimated Latency | Notes |
|-----------|-------------------|-------|
| HMAC-SHA256 computation (1KB payload) | < 0.1 ms | Python `hmac` module, C-backed OpenSSL |
| HMAC-SHA256 computation (100KB catalog) | < 1 ms | Still well under threshold |
| HMAC verification on read | < 1 ms | Same computation, compared with `hmac.compare_digest()` |
| Total added latency per cache read | **< 1 ms** | Negligible vs 15-minute TTL and 15-second live fetch timeout |

**Verdict:** HMAC overhead is well under 1 ms. Negligible performance impact.

---

## 4. Implementation Sketch

### Write cache with HMAC (`engine/openrouter_catalog.py:write_cache`)

```python
import hmac
import hashlib

CACHE_HMAC_KEY_ENV = "SOC_OPENROUTER_CACHE_HMAC_KEY"  # 32-byte base64-encoded key

def _compute_hmac(payload_bytes: bytes, key: bytes) -> str:
    return hmac.new(key, payload_bytes, hashlib.sha256).hexdigest()

def write_cache(models: list[JsonDict], *, path: Path = CACHE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"fetched_at": int(time.time()), "models": models}
    payload_bytes = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()
    
    key_b64 = os.environ.get(CACHE_HMAC_KEY_ENV)
    if key_b64:
        import base64
        key = base64.b64decode(key_b64)
        signature = _compute_hmac(payload_bytes, key)
    else:
        signature = None
    
    temporary = path.with_suffix(path.suffix + ".tmp")
    # Write payload + signature sidecar
    temporary.write_text(payload_bytes.decode() + "\n")
    if signature:
        sig_path = path.with_suffix(path.suffix + ".sig")
        sig_path.write_text(signature + "\n")
    temporary.replace(path)
    if signature:
        sig_path.replace(path.with_suffix(path.suffix + ".sig"))
```

### Read cache with HMAC verification (`engine/openrouter_catalog.py:read_cache`)

```python
def read_cache(
    *,
    path: Path = CACHE_PATH,
    max_age_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
) -> list[JsonDict] | None:
    try:
        payload_bytes = path.read_bytes()
        payload = json.loads(payload_bytes)
        
        # Verify HMAC if key is configured
        key_b64 = os.environ.get(CACHE_HMAC_KEY_ENV)
        if key_b64:
            import base64
            sig_path = path.with_suffix(path.suffix + ".sig")
            expected_sig = sig_path.read_text().strip()
            key = base64.b64decode(key_b64)
            actual_sig = _compute_hmac(payload_bytes, key)
            if not hmac.compare_digest(actual_sig, expected_sig):
                logger.warning("Catalog cache HMAC verification failed — ignoring cache")
                return None
        
        fetched_at = int(payload["fetched_at"])
        models = payload["models"]
        if time.time() - fetched_at > max_age_seconds:
            return None
        if not isinstance(models, list):
            return None
        return models
    except (OSError, ValueError, KeyError, TypeError):
        return None
```

---

## 5. Recommended HMAC Algorithm and Key Storage

| Component | Recommendation | Rationale |
|-----------|---------------|-----------|
| **Algorithm** | HMAC-SHA256 | FIPS-approved, widely supported, fast (< 1 ms), collision-resistant |
| **Key length** | 256 bits (32 bytes) | Matches SHA-256 output size; brute-force infeasible |
| **Key storage** | Environment variable `SOC_OPENROUTER_CACHE_HMAC_KEY` | Consistent with existing secret management pattern (env vars); no new infrastructure |
| **Key encoding** | Base64 | Safe for environment variables; avoids special character issues |
| **Key rotation** | Rotate when cache key is regenerated; old caches become unreadable (acceptable — cache is ephemeral, 15-min TTL) | Cache is transient; rotation forces re-fetch from live API |
| **Sidecar file** | `<cache_path>.sig` alongside cache file | Separates signature from payload; allows cache to be read without key if desired (degrades gracefully) |

---

## 6. Recommended Next Actions for Human Decision

1. **Accept risk without HMAC** if `runtime/` directory is only writable by trusted processes (current design).
2. **Add HMAC-SHA256** if cache file could be tampered with by untrusted local users or compromised processes. Estimated effort: 2–4 hrs (implementation sketch provided above).
3. **Key storage**: Use `SOC_OPENROUTER_CACHE_HMAC_KEY` env var with base64-encoded 256-bit key, consistent with existing secret management.

---