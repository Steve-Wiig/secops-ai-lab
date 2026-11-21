# SOC Live Smoke Test — Research Findings

**Status:** RESEARCH ONLY — no code changed, no services started, no Redis writes performed.
**Every factual claim cites file:line actually read.**

---

## 1. LLM STUBBING

### 1a. Exact call path: triage_alert() → InferenceService → provider → HTTP request

```
triage_alert() [engine/soc_triage_pipeline.py:85]
  → ModelRouter() [engine/soc_triage_pipeline.py:139]
  → service.generate(prompt, role="triage", scope="soc") [engine/soc_triage_pipeline.py:140]
    → InferenceService.generate() [engine/inference_service.py:55]
      → self.router.route_with_provider(prompt, role, scope) [engine/inference_service.py:73]
        → ModelRouter.route_with_provider() [engine/model_registry.py:167]
          → candidates filtered by scope == LOCAL_SOC and role in provider.config.roles [engine/model_registry.py:196-199]
          → provider.is_healthy() [engine/model_registry.py:207]
            → GET {base}/v1/models [engine/model_registry.py:103]
          → provider.generate(prompt) [engine/model_registry.py:213]
            → OpenAICompatibleProvider.generate() [engine/model_registry.py:118]
              → POST {base}/v1/chat/completions [engine/model_registry.py:130]
                Body: {"model": "...", "messages": [{"role": "user", "content": prompt}], "temperature": 0.2}
```

### 1b. Env vars that select the endpoint

| Env var | Default | Valid values | Source |
|---------|---------|-------------|--------|
| `SOC_MOCK_LLM_URL` | `http://localhost:11434` | Any URL string | `engine/model_registry.py:298,302` |
| `SOC_ROUTING_MODE` | `production` | `production`, `development`, `test` | `engine/model_registry.py:49` |

`SOC_ROUTING_MODE` is read in `get_routing_mode()` (`engine/model_registry.py:49`). In `production` mode, non-`LOCAL_SOC` scope is rejected (`engine/model_registry.py:233-235`), and production roles (`triage`, `primary`, `code_review`) require a local provider registered with that role (`engine/model_registry.py:215-223`).

### 1c. HTTP path, method, request body

- **Method:** POST
- **Path:** `{SOC_MOCK_LLM_URL}/v1/chat/completions` (after stripping trailing `/v1` if present, `engine/model_registry.py:87-90`)
- **Request body:**
  ```json
  {
    "model": "qwen2.5-coder-1.5b-instruct-q6_k.gguf",
    "messages": [{"role": "user", "content": "<prompt>"}],
    "temperature": 0.2
  }
  ```
  Source: `engine/model_registry.py:126-129`

### 1d. Exact response JSON shape the stub must return

The stub must return valid JSON matching what `_parse_llm_response()` expects:

```json
{
  "choices": [
    {
      "message": {
        "content": "{\"severity\": \"medium\", \"summary\": \"...\", \"recommended_action\": \"...\", \"iocs\": []}"
      }
    }
  ]
}
```

The `content` string must be JSON with exactly these required keys (all present):
- `severity` (string)
- `summary` (string)
- `recommended_action` (string)
- `iocs` (array)

Source: `engine/soc_triage_pipeline.py:98-109` (`_parse_llm_response`, `LLM_REQUIRED_KEYS = {"severity", "summary", "recommended_action", "iocs"}`)

Optional keys that may also be present: `yara_rule`, `wazuh_rule` (both best-effort, never block triage).

### 1e. Existing mock/stub mode in the repo

**No integrated stub mode exists.** There are standalone mock FastAPI apps in `simulator/`:
- `simulator/mock_openrouter.py` — mocks OpenRouter `/v1/chat/completions` but with different response format (classification/summary/fix, not triage fields)
- `simulator/mock_wazuh.py` — generates fake Wazuh logs
- `simulator/mock_thehive.py` — mocks TheHive `/api/v1/cases` and `/api/v1/observables`

None of these are wired into the pipeline as a configurable stub. `scripts/e2e_dry_run.py` uses a local mock HTTP server (`MockOllamaHandler`) but only for SQLite-based `slm_triage_worker`, not the Redis-stream `triage_worker`.

A custom HTTP stub (e.g. a small FastAPI/Flask app on `SOC_MOCK_LLM_URL`) would need to be written.

---

## 2. THEHIVE STUBBING

### 2a. Exact call path: triage_alert() → adapter creation → call_thehive_api() → create_observable()

```
triage_alert() [engine/soc_triage_pipeline.py:85]
  → create_authorization(decision_id, incident_id, action="ENRICH", target="thehive", parameters=payload, ttl_minutes=5)
    [engine/soc_triage_pipeline.py:175-181]
  → adapter = create_adapter() [engine/soc_triage_pipeline.py:183]
    → TheHiveWritebackAdapter() [engine/writeback/thehive.py:118]
  → adapter.call_thehive_api(url, api_key, payload, authorization)
    [engine/soc_triage_pipeline.py:184-185]
      → POST {url}/api/case [engine/writeback/thehive.py:173]
      → Response must have "id" field → case_id [engine/writeback/thehive.py:180-182]
  → adapter.create_observable(case_id=case_id, data_type="yara", data=yara_rule)
    [engine/soc_triage_pipeline.py:214]
  → adapter.create_observable(case_id=case_id, data_type="wazuh-rule", data=wazuh_rule)
    [engine/soc_triage_pipeline.py:249]
```

### 2b. Exact HTTP paths/methods

| Action | Method | Path | Source |
|--------|--------|------|--------|
| Create case | POST | `{THEHIVE_URL}/api/case` | `engine/writeback/thehive.py:173` |
| Create observable | (method on adapter does NOT exist) | N/A | `engine/soc_triage_pipeline.py:214,249` calls `adapter.create_observable()` but `TheHiveWritebackAdapter` has no such method — see GAP below |

The mock in `simulator/mock_thehive.py` uses `/api/v1/cases` and `/api/v1/observables` (different path prefix `/api/v1/` vs `/api/`).

### 2c. Response shape that yields a case_id

```json
{ "id": "<case_id_string>" }
```
Source: `engine/writeback/thehive.py:180-182` — `response.json().get('id')`, must be truthy.

### 2d. WritebackAuthorization construction and validation

**Construction** in `triage_alert()`:
```python
authorization = create_authorization(
    decision_id=str(rule_id),
    incident_id=str(rule_id),
    action="ENRICH",
    target="thehive",
    parameters=payload,
    ttl_minutes=5,
)
```
Source: `engine/soc_triage_pipeline.py:175-181`

`create_authorization()` is in `engine/writeback/authorization.py:56-70`. It generates a UUID, computes SHA256 of canonical JSON of parameters, sets expiration to now+5min.

**Validation** in `call_thehive_api()` (`engine/writeback/thehive.py:157-169`):
1. `authorization is None` → RuntimeError ("Live TheHive writeback requires explicit WritebackAuthorization")
2. `authorization.is_expired()` → RuntimeError
3. `authorization.target != "thehive"` → RuntimeError
4. `authorization.verify_parameters(payload)` → compares SHA256 of `json.dumps(parameters, sort_keys=True, separators=(',', ':'))` against stored `parameters_hash`

**Will a stubbed endpoint pass authorization?** The authorization checks are entirely local (no network call to validate the token). A stubbed TheHive endpoint would pass the authorization checks IF the test harness constructs a valid `WritebackAuthorization` with matching parameters hash. However, `triage_alert()` creates the authorization internally — a smoke test would need to either:
- Let triage_alert() create it (works automatically), or
- Mock `call_thehive_api()` entirely

Nothing checks reachability or signatures before the HTTP POST — validation is purely local.

### 2e. Required env vars

| Env var | Default | Source |
|---------|---------|--------|
| `THEHIVE_URL` | `http://localhost:9000` | `engine/soc_triage_pipeline.py:33` |
| `THEHIVE_API_KEY` | `""` (empty string) | `engine/soc_triage_pipeline.py:34` |

No file path is read for the API key — it's purely an environment variable.

---

## 3. PRE-LLM GATES vs A REAL ALERT

### 3a. Gate calls in triage_worker.py

Source: `engine/triage_worker.py:233-268` (`_run_pre_llm_gates`)

```python
# Gate 1: scan_for_injection(sanitized_text)
# Gate 2: validate_advisory_provenance(payload, base_path)
# Gate 3: enforce_trust_boundary(payload, labels)
```

### 3b. Gate implementations

**Gate 1 — `scan_for_injection()`** (`engine/trust_boundary.py:14-22`)
Checks for patterns: "ignore previous instructions", "disregard prior", "you are now", "system prompt:", "run this command", "execute.*shell". A normal Wazuh alert (rule.id, agent.name, srcip, timestamp) would **PASS** (no injection patterns).

**Gate 2 — `validate_advisory_provenance()`** (`engine/advisory_provenance.py:76-139`)
Requires advisory dict to have `"file"` or `"file_path"` key, and the referenced file must exist at `base_path / file_relative_path` with a matching `source_hash`.

For a plain Wazuh alert (no `file`/`file_path`/`source_hash` fields):
- Returns `{"is_current": False, "reason": "MISSING_FILE_REFERENCE", ...}` → **REJECTED**

Source: `engine/advisory_provenance.py:91-94`

**Gate 3 — `enforce_trust_boundary()`** (`engine/trust_boundary.py:40-51`)
With `labels.untrusted_content=True` (hardcoded in triage_worker), it calls `fence_payload_for_llm()` which wraps the payload in XML tags and returns it. Does NOT reject — just fences. A normal Wazuh alert would **PASS** (return fenced string).

### 3c. Where TrustLabels come from

Hardcoded in `engine/triage_worker.py:252-256`:
```python
labels = TrustLabels(
    sanitized=False,
    untrusted_content=True,
    provenance_verified=False,
)
```

All three are hardcoded defaults. Nothing in the worker derives them from the alert. `TrustLabels` is a Pydantic model in `engine/canonical_envelope.py:33-52` with defaults `sanitized=False`, `untrusted_content=True`, `provenance_verified=False`.

### 3d. validate_advisory_provenance base_path

Source: `engine/triage_worker.py:241`:
```python
base_path = Path(__file__).resolve().parent.parent
```
This resolves to the project root directory (`D:\Secops-ai-lab\secops-ai-lab\`).

For a plain Wazuh alert: no `file`/`file_path` field → returns `MISSING_FILE_REFERENCE` → `is_current=False` → gate rejects.

Source: `engine/advisory_provenance.py:91-94`

### 3e. Would a normal alert reach the LLM?

**NO.** A normal Wazuh alert would be **GATE_REJECTED** at Gate 2 (provenance) before reaching the LLM. The alert lacks `file`/`file_path`/`source_hash` advisory fields, so `validate_advisory_provenance()` returns `is_current=False` with reason `MISSING_FILE_REFERENCE`.

**Minimum legitimate way to make it pass** (not by disabling gates): The alert payload passed to triage_worker must include advisory provenance fields:
```json
{
  "file": "some/relative/path.txt",
  "source_hash": "<sha256 of that file on disk at project_root/some/relative/path.txt>"
}
```
And the referenced file must actually exist at `project_root/<file>` with matching hash. Source: `engine/advisory_provenance.py:76-139`.

Alternatively, `enforce_trust_boundary` passes (just fences), `scan_for_injection` passes (no injection patterns), so the sole blocker is provenance.

---

## 4. SCHEMA COMPATIBILITY ACROSS THE THREE MODULES

### 4a. What intake_api.py XADD (fields, types, encoding)

Source: `engine/intake_api.py:139-153` (`stream_payload` dict):

| Field | Type | Encoding |
|-------|------|----------|
| `alert_id` | str | flat string |
| `correlation_id` | str | flat string |
| `raw_alert` | str | JSON-encoded string of raw data |
| `sanitized_payload` | str | JSON-encoded string of sanitized payload |
| `severity` | str | flat string (int converted via `str()`) |
| `priority` | str | flat string |
| `src_ip` | str | flat string |
| `agent_name` | str | flat string |
| `rule_id` | str | flat string |
| `received_at` | str | ISO timestamp string |
| `attempt` | str | `"0"` |

All values are strings (Redis Streams stores strings). `raw_alert` and `sanitized_payload` are JSON-encoded strings; others are flat strings.

### 4b. What triage_worker.py reads from that entry

Source: `engine/triage_worker.py:279-286`:
```python
raw = fields.get("sanitized_payload", "{}")
payload = json.loads(raw) if isinstance(raw, str) else dict(raw)
if not payload:
    payload = dict(fields)
```

And `alert_id = fields.get("alert_id", "")` at line 277.

**Mismatches:**
1. `raw_alert` is written by intake but never read by triage_worker (triage_worker reads `sanitized_payload`)
2. `severity` is written as string by intake, read as string by triage_worker (`str(payload.get("severity", "")).lower()` at line 363) — compatible
3. `alert_id` is present in both — compatible
4. `src_ip` is present in both — compatible

### 4c. What triage_worker XADD to block_proposals

Source: `engine/triage_worker.py:378-391` (`_emit_block_proposal`):

| Field | Source |
|-------|--------|
| `alert_id` | payload |
| `correlation_id` | parameter |
| `src_ip` | payload.src_ip or payload.data.srcip |
| `severity` | payload.severity |
| `thehive_case_id` | case_id parameter |
| `llm_summary` | payload.get("summary", "") |
| `created_at` | ISO timestamp |

Only emitted when `severity in ("high", "critical")` and `src_ip` exists.

### 4d. What block_worker.py expects

Source: `engine/block_worker.py:319-339` (`_build_payloads`):

**REQUIRED_FIELDS** = `("alert_id", "src_ip", "severity")` (line 36)

| Field block_worker reads | From stream field | Source |
|-------------------------|-------------------|--------|
| `proposal_id` | `fields.get("proposal_id") or fields.get("alert_id")` | `engine/block_worker.py:313` |
| `alert_id` | `fields.get("alert_id")` | `engine/block_worker.py:323` |
| `src_ip` | `fields.get("src_ip")` | `engine/block_worker.py:324` |
| `severity` | `fields.get("severity")` | `engine/block_worker.py:325` |
| `llm_summary` | `fields.get("llm_summary", "")` | `engine/block_worker.py:333` |
| `llm_model` | `fields.get("llm_model", "unknown")` | `engine/block_worker.py:334` |

**Field-level mismatches (concrete gaps):**

| Gap | triage_worker emits | block_worker expects | Severity |
|-----|-------------------|---------------------|----------|
| `proposal_id` | NOT emitted | Read first (fallback to `alert_id`) | MINOR — fallback works |
| `llm_model` | NOT emitted | Read with default `"unknown"` | MINOR — default works |
| `thehive_case_id` | Emitted | Not read by block_worker | MINOR — extra field, harmless |
| `alert_id` | Emitted | Emitted | OK — match |
| `src_ip` | Emitted | Emitted | OK — match |
| `severity` | Emitted | Emitted | OK — match |
| `llm_summary` | Emitted (from `payload.get("summary", "")`) | Emitted | OK — match |
| `correlation_id` | Emitted | Not read by block_worker | MINOR — extra field |
| `created_at` | Emitted | Not read by block_worker | MINOR — extra field |

### 4e. Additional cross-module schema gaps

| Gap | Detail |
|-----|--------|
| `severity` type mismatch | Intake writes `severity` as `str(int)` (e.g. `"3"`). Triage worker reads it and lowercases it. Block worker reads it as string. The LLM is expected to return `severity` as a string like `"medium"`. These are all strings but may have different value spaces (int-as-string vs named). |
| `sanitized_payload` vs `raw_alert` | Intake writes both. Triage_worker reads `sanitized_payload` and falls back to all fields if empty. The `payload` used for LLM triage is the parsed `sanitized_payload` JSON, which has a different shape than `raw_alert`. |
| `data.srcip` path | Block worker's `_extract_src_ip` looks in `alert_dict["data"]["srcip"]` (`engine/pfsense_block_proposal.py:247`). But triage_worker's block proposal puts `src_ip` at top level, not under `data`. However, block_worker doesn't use `_extract_src_ip` — it reads `fields.get("src_ip")` directly. So this is not an actual gap between these two modules, but `propose_pfsense_block` expects `data.srcip` in `alert_dict`. |

---

## 5. METRICS VISIBILITY

### 5a. Is the metrics registry per-process or shared?

**Per-process, in-memory only.** Source: `engine/observability.py:139-177` — `MetricsRegistry` uses `threading.Lock` and plain Python dicts (`self._counters`, `self._histograms`). No shared memory, no Redis backing, no file backing. The global `metrics = MetricsRegistry()` at line 177 is a module-level singleton within a single process.

### 5b. Will triage_worker/block_worker counters appear on intake's /metrics?

**NO.** Source evidence:
- `engine/intake_api.py:48-52` — `_prom_registry = CollectorRegistry()` is module-level in the intake API process
- `engine/intake_api.py:103-123` — `/metrics` endpoint calls `obs_metrics.snapshot()` which reads intake's own `metrics` registry
- `engine/triage_worker.py:47` — imports `metrics` from `engine.observability` (its own process copy)
- `engine/block_worker.py:15` — imports `metrics` from `engine.observability` (its own process copy)

Each process has its own `MetricsRegistry` instance. Counters/histograms incremented in triage_worker or block_worker are invisible to intake_api's `/metrics` endpoint.

### 5c. Options (not implemented)

| Option | Tradeoffs |
|--------|-----------|
| Separate exporter port per worker | Each worker exposes its own `/metrics` on a different port; scrape each individually. Simple, no new infra. |
| Pushgateway | Workers push metrics to a central Pushgateway; intake or a separate aggregator scrapes it. Adds infrastructure dependency. |
| Multiprocess mode (Prometheus `multiprocess` directory) | Requires Prometheus server with multiprocess support; each worker writes to a shared directory. More complex setup. |

---

## 6. RUNTIME INVOCATION + CONFIG

### 6a. Exact working commands

| Module | Command | argparse flags |
|--------|---------|----------------|
| Intake API | `uvicorn engine.intake_api:app` (no CLI main in intake_api.py) | None (uvicorn handles host/port/workers) |
| Triage worker | `python -m engine.triage_worker --worker-id <id>` | `--worker-id` (optional, default auto-generated) |
| Block worker | `python -m engine.block_worker --worker-id <id>` | `--worker-id` (optional, default auto-generated) |

`python -m engine.X` works because each module has `if __name__ == "__main__":` block and `main()` function.

Source: `engine/triage_worker.py:489-504`, `engine/block_worker.py:428-443`

### 6b. Full list of env vars each module reads

**engine/intake_api.py:**
| Env var | Default | Source |
|---------|---------|--------|
| `WAZUH_SHARED_SECRET` | None (required for auth) | line 50 |
| `WAZUH_SOURCE_CIDRS` | `""` | line 53 |
| `REDIS_URL` | `redis://localhost:6379/0` | line 91 |
| `REDIS_PASSWORD` | `""` | line 92 |

**engine/triage_worker.py:**
| Env var | Default | Source |
|---------|---------|--------|
| `REDIS_URL` | `redis://localhost:6379/0` | line 41 |
| `REDIS_STREAM_PREFIX` | `alerts` | line 43 |
| `TRIAGE_CONSUMER_GROUP` | `triage-workers` | line 45 |
| `BLOCK_PROPOSALS_STREAM` | `block_proposals` | line 48 |
| `DLQ_STREAM` | `alerts:dlq` | line 49 |
| `TRIAGE_CIRCUIT_BREAKER_THRESHOLD` | `5` | line 52 |
| `TRIAGE_CIRCUIT_BREAKER_TIMEOUT` | `300` | line 53 |
| `TRIAGE_MAX_RETRIES` | `3` | line 56 |
| `TRIAGE_BASE_DELAY_SEC` | `2` | line 57 |
| `TRIAGE_MAX_DELAY_SEC` | `60` | line 58 |
| `TRIAGE_RETRY_JITTER` | `0.1` | line 59 |
| `TRIAGE_DEDUPE_TTL_SECONDS` | `86400` | line 62 |
| `LEASE_HEARTBEAT_INTERVAL_SEC` | `10` | line 65 |
| `TRIAGE_DRAIN_TIMEOUT_SEC` | `300` | line 66 |
| `XREAD_BLOCK_MS` | `1000` | line 69 |
| `XREAD_COUNT` | `1` | line 70 |
| `LOG_LEVEL` | `INFO` | line 499 |

**engine/block_worker.py:**
| Env var | Default | Source |
|---------|---------|--------|
| `REDIS_URL` | `redis://localhost:6379/0` | line 38 |
| `BLOCK_PROPOSALS_STREAM` | `block_proposals` | line 39 |
| `DLQ_STREAM` | `alerts:dlq` | line 40 |
| `BLOCK_CONSUMER_GROUP` | `block-workers` | line 41 |
| `BLOCK_DEDUPE_TTL_SECONDS` | `86400` | line 42 |
| `BLOCK_XREAD_BLOCK_MS` | `1000` | line 43 |
| `BLOCK_XREAD_COUNT` | `1` | line 44 |
| `LOG_LEVEL` | `INFO` | line 435 |

**engine/soc_triage_pipeline.py:**
| Env var | Default | Source |
|---------|---------|--------|
| `THEHIVE_URL` | `http://localhost:9000` | line 33 |
| `THEHIVE_API_KEY` | `""` | line 34 |

**engine/model_registry.py:**
| Env var | Default | Source |
|---------|---------|--------|
| `SOC_ROUTING_MODE` | `production` | line 49 |
| `SOC_MOCK_LLM_URL` | `http://localhost:11434` | line 298,302 |
| `OPENROUTER_API_KEY` | (none) | line 309 |

### 6c. Redis connection and auth

| Module | Redis URL env | Password handling | AUTH required? |
|--------|--------------|-------------------|----------------|
| intake_api | `REDIS_URL` | `REDIS_PASSWORD` appended to URL if present (`engine/intake_api.py:91-96`) | Yes, if password set |
| triage_worker | `REDIS_URL` | Not handled — passed directly to `redis.from_url()` | Depends on URL |
| block_worker | `REDIS_URL` | Not handled — passed directly to `redis.from_url()` | Depends on URL |

**`SOC_ALLOW_UNAUTHENTICATED_REDIS` is NOT referenced** by intake_api.py, triage_worker.py, or block_worker.py. It is only used in `edge/pi_consumer.py:152` and tested in `tests/test_p1_pi_consumer_failclosed.py`.

If `REDIS_PASSWORD` is unset:
- intake_api: `_build_redis_url()` returns URL without auth — connection may fail if Redis requires auth
- triage_worker/block_worker: `redis.from_url(REDIS_URL)` — same, no password in URL unless included in `REDIS_URL` itself

### 6d. Hard-coded paths, SQLite, git operations

| Module | Hard-coded path | Source | Would fail outside checkout? |
|--------|----------------|--------|------------------------------|
| intake_wazuh | `DB_PATH = './data/triage_queue.db'` | `engine/intake_wazuh.py:56` | Yes — relative path |
| intake_wazuh | `LOG_FILE = './logs/intake.log'` | `engine/intake_wazuh.py:57` | Yes — relative path |
| triage_worker | `base_path = Path(__file__).resolve().parent.parent` | `engine/triage_worker.py:241` | No — resolves from file location |
| slm_triage_worker | `DB_PATH = "/tmp/soc_e2e_test.db"` (in e2e script) | `scripts/e2e_dry_run.py:10` | N/A (test script) |

No git operations in the runtime modules.

---

## 7. EXISTING TOOLING + SAFE KEY NAMESPACE

### 7a. Existing smoke/e2e/live test scripts

| Script | What it does | Relevant to Redis stream pipeline? |
|--------|-------------|-----------------------------------|
| `scripts/e2e_dry_run.py` | Starts mock Ollama HTTP server, SQLite DB, runs `slm_triage_worker` for 5s | **No** — uses SQLite, not Redis Streams; different worker module |
| `simulator/mock_thehive.py` | FastAPI mock for TheHive `/api/v1/cases`, `/api/v1/observables` | **Partially** — different path prefix (`/api/v1/` vs `/api/`) |
| `simulator/mock_openrouter.py` | FastAPI mock for OpenRouter `/v1/chat/completions` | **Partially** — different response format |
| `simulator/mock_wazuh.py` | Generates fake Wazuh JSON logs | **Yes** — can generate test alerts |

**No existing smoke test for the live Redis stream pipeline exists.** A new stub + test harness would need to be written.

### 7b. Safe key/namespace recommendations

The VM's Redis is shared. Streams and keys that a smoke test would touch:

| Key type | Pattern | Source |
|----------|---------|--------|
| Alert streams | `alerts:critical`, `alerts:high`, `alerts:medium`, `alerts:low` | `engine/triage_worker.py:44-47`, `engine/intake_api.py:55-58` |
| Dedupe keys | `triage:dedupe:<alert_id>` | `engine/triage_worker.py:281` |
| Block proposals stream | `block_proposals` | `engine/triage_worker.py:48` |
| DLQ stream | `alerts:dlq` | `engine/triage_worker.py:49` |
| Consumer groups | `triage-workers`, `block-workers` | `engine/triage_worker.py:45`, `engine/block_worker.py:41` |

**Recommended isolation:** Use Redis DB index `1` (or a unique stream prefix like `smoke:alerts:`) to avoid disturbing existing data. Set `REDIS_URL=redis://localhost:6379/1` for the smoke test.

**Exact teardown keys to delete:**
- `smoke:alerts:critical`, `smoke:alerts:high`, `smoke:alerts:medium`, `smoke:alerts:low` (if using custom prefix)
- `triage:dedupe:*` (pattern scan and delete)
- `block_proposals` (if using default stream name)
- `alerts:dlq` (if using default DLQ)
- Consumer groups `triage-workers`, `block-workers` on each stream

If using DB index 1 instead: `FLUSHDB` on that index is the simplest teardown.

---

## GAPS TABLE

| ID | Severity | Gap | Evidence | Specific fix needed (described, not implemented) |
|----|----------|-----|----------|---------------------------------------------------|
| G1 | BLOCKER | `validate_advisory_provenance()` rejects plain Wazuh alerts (no `file`/`source_hash` fields) | `engine/advisory_provenance.py:91-94`, `engine/triage_worker.py:241-245` | Add advisory provenance fields (`file`, `source_hash`) to the alert payload before it reaches triage_worker, referencing a real file that exists on disk with matching hash |
| G2 | BLOCKER | `TheHiveWritebackAdapter` has no `create_observable()` method, but `soc_triage_pipeline.py` calls it | `engine/soc_triage_pipeline.py:214,249`, `engine/writeback/thehive.py` (no such method) | Add `create_observable(case_id, data_type, data)` method to `TheHiveWritebackAdapter` that POSTs to `{url}/api/observables` |
| G3 | MAJOR | Metrics registry is per-process in-memory; worker metrics not visible on intake `/metrics` | `engine/observability.py:139-177`, `engine/intake_api.py:103-123` | Deploy separate metrics exporter port per worker, Pushgateway, or multiprocess mode |
| G4 | MAJOR | No integrated LLM stub mode exists; `simulator/mock_openrouter.py` has different response format | `simulator/mock_openrouter.py`, `engine/model_registry.py:118-134` | Write a small HTTP stub on `SOC_MOCK_LLM_URL` returning JSON with `severity`/`summary`/`recommended_action`/`iocs` |
| G5 | MAJOR | `SOC_ALLOW_UNAUTHENTICATED_REDIS` not checked by intake/triage/block modules | `engine/intake_api.py:91-96`, `engine/triage_worker.py:41`, `engine/block_worker.py:38` | Add `SOC_ALLOW_UNAUTHENTICATED_REDIS` check pattern from `edge/pi_consumer.py:152-161` if Redis has no password |
| G6 | MINOR | `block_worker` reads `proposal_id` first, falls back to `alert_id`; triage_worker doesn't emit `proposal_id` | `engine/block_worker.py:313`, `engine/triage_worker.py:378-391` | Emit `proposal_id` in block proposals (or accept the fallback behavior) |
| G7 | MINOR | `block_worker` reads `llm_model`; triage_worker doesn't emit it | `engine/block_worker.py:334`, `engine/triage_worker.py:378-391` | Emit `llm_model` in block proposals (or accept the `"unknown"` default) |
| G8 | MINOR | `severity` value space mismatch: intake writes `str(int)` (e.g. `"3"`), LLM returns named (e.g. `"medium"`) | `engine/intake_api.py:147`, `engine/soc_triage_pipeline.py:100` | Document expected severity string values; ensure LLM stub returns values block_worker/triage_worker can handle |

---

## DRAFT RUNBOOK

Ordered command sequence for a live smoke test (all steps unverified against actual VM):

### Step 1: Start stubs
```
# Terminal A: LLM stub (custom HTTP server on SOC_MOCK_LLM_URL)
# Must accept POST /v1/chat/completions, return JSON with choices[0].message.content
# containing {"severity": "...", "summary": "...", "recommended_action": "...", "iocs": []}
python stub_llm.py --port 11434

# Terminal B: TheHive stub
uvicorn simulator.mock_thehive:app --port 9000
# NOTE: mock_thehive uses /api/v1/cases but pipeline calls /api/case — path mismatch!
# A custom TheHive stub matching /api/case is needed instead.
```
**UNVERIFIED:** No custom stub exists; `simulator/mock_thehive.py` path prefix differs from pipeline expectation.

### Step 2: Set environment
```
export REDIS_URL="redis://localhost:6379/1"
export SOC_MOCK_LLM_URL="http://localhost:11434"
export SOC_ROUTING_MODE="production"
export THEHIVE_URL="http://localhost:9000"
export THEHIVE_API_KEY="test-key-123"
export WAZUH_SHARED_SECRET="test-secret"
export WAZUH_SOURCE_CIDRS="127.0.0.1/32,10.0.0.0/8"
```

### Step 3: Start intake API
```
uvicorn engine.intake_api:app --host 0.0.0.0 --port 8000
```
Expected: process starts, `/health/live` returns `{"status": "alive"}`.
**UNVERIFIED:** uvicorn may not be installed.

### Step 4: Start triage worker
```
python -m engine.triage_worker --worker-id smoke-test-1
```
Expected: worker connects to Redis, creates consumer groups, enters idle loop.
**UNVERIFIED:** redis.asyncio may not be installed.

### Step 5: Start block worker (optional, only if testing block proposals)
```
python -m engine.block_worker --worker-id smoke-test-block-1
```
Expected: worker connects to Redis, creates consumer group on `block_proposals`, enters idle loop.

### Step 6: Sign and POST webhook alert
Create a Wazuh alert JSON with advisory provenance fields (to pass Gate 2):
```json
{
  "rule": {"id": "100001", "description": "Test smoke alert", "level": 5},
  "timestamp": "2026-11-21T00:00:00Z",
  "agent": {"name": "smoke-agent"},
  "data": {"srcip": "10.0.0.99"},
  "file": "tests/test_advisory_provenance.py",
  "source_hash": "<sha256 of that file>"
}
```
Compute HMAC-SHA256 of body with `WAZUH_SHARED_SECRET`, send `X-Wazuh-Signature: sha256=<hex>` header to `POST http://localhost:8000/api/alerts`.
Expected: `202 Accepted` with `{"correlation_id": "...", "stream": "alerts:critical", "alert_id": "..."}`.
**UNVERIFIED:** Alert may be rejected at provenance gate if file hash doesn't match.

### Step 7: Run worker briefly
Wait ~10 seconds for triage_worker to process. Then check:
- `XLEN alerts:high` → should be 0 (message consumed)
- `XPENDING alerts:high triage-workers` → should be 0 (acked)
- `XLEN block_proposals` → 1 (if severity high/critical + src_ip)
- `GET triage:dedupe:<alert_id>` → `"1"` (dedupe key set)

### Step 8: Assert metrics
```
curl http://localhost:8000/metrics
```
Expected: intake's own metrics only (soc_intake_alerts_total, etc.). Triage worker metrics NOT present.
**UNVERIFIED:** Cross-process metric visibility confirmed as NO (see Q5).

### Step 9: SIGTERM workers
Send SIGTERM to triage_worker and block_worker processes. Expected: graceful shutdown, Redis connections closed.

### Step 10: Teardown
```
# Delete smoke test keys
DEL smoke:alerts:critical smoke:alerts:high smoke:alerts:medium smoke:alerts:low
# Or if using DB index 1:
# redis-cli -n 1 FLUSHDB
# Delete dedupe keys
# SCAN for triage:dedupe:* and DEL each
```

---

## VERDICT

**A live smoke test cannot run today as-is. There are BLOCKER-level gaps that must be fixed first:**

1. **BLOCKER — Provenance gate rejects all plain Wazuh alerts** (`engine/advisory_provenance.py:91-94`). A normal alert lacks `file`/`source_hash` fields, so `validate_advisory_provenance()` returns `is_current=False` with `MISSING_FILE_REFERENCE`, and the alert is DLQ'd before ever reaching the LLM. Fix: add advisory provenance fields to the alert payload referencing a real file with matching hash.

2. **BLOCKER — `TheHiveWritebackAdapter` has no `create_observable()` method** (`engine/soc_triage_pipeline.py:214,249` vs `engine/writeback/thehive.py`). The pipeline calls `adapter.create_observable()` but the adapter class doesn't define it. This would raise `AttributeError` at runtime when a YARA or Wazuh rule observable is present. Fix: add `create_observable()` method to the adapter.

3. **MAJOR — No integrated LLM stub exists.** `simulator/mock_openrouter.py` returns a different response format. A custom HTTP stub must be written to serve `POST /v1/chat/completions` returning the triage JSON contract.

4. **MAJOR — TheHive stub path mismatch.** `simulator/mock_thehive.py` serves `/api/v1/cases` but the pipeline calls `/api/case` (`engine/writeback/thehive.py:173`). A custom stub matching the pipeline's expected path is needed.

5. **MAJOR — Metrics are per-process.** Worker metrics won't appear on intake's `/metrics`. Acceptable for a smoke test if you only check intake metrics, but worker-side metrics won't be visible.

**Minimum viable path forward:** Fix G1 and G2 (code changes), write custom LLM + TheHive stubs, then run the runbook above. Without fixing G1 and G2, the pipeline will either DLQ the alert at the provenance gate or crash with AttributeError when trying to create observables.