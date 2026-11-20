# Production Runtime Design: SOC Triage Pipeline

**Document Version:** 1.1.1  
**Classification:** Internal — Healthcare SOC Deployment  
**Author:** Enterprise AI Security Architect  
**Date:** 2025

---

## Executive Summary

This document specifies the production runtime architecture for the SOC triage pipeline (`engine/soc_triage_pipeline.py` + `engine/pfsense_block_proposal.py`) as a resilient, observable, auditable service suitable for deployment at Centene or similar healthcare SOC environments (HIPAA, high availability, audit requirements).

**Key Design Decisions:**
- **Queue**: Redis Streams (not SQLite) for multi-worker concurrency, persistence, and backpressure
- **Workers**: Asyncio-based (`asyncio`) with lease heartbeats, NOT thread pool — avoids GIL contention with local LLM inference on 16GB GPU
- **Intake**: Wazuh webhook → Redis Streams (not file watch or stdin); HMAC + source IP allowlist authentication
- **Pre-LLM Gates**: Injection scan, advisory provenance, trust boundary enforcement (mirrors `slm_triage_worker.py`) BEFORE LLM call
- **Block Proposals**: Separate worker process (strict-mode only), triggered by triage completion event; writes proposals only, NO pfSense credentials
- **Observability**: Prometheus `/metrics` + structured JSON logs (existing `engine/observability.py`)
- **Health**: Liveness (process alive) + Readiness (Redis reachable + not draining); LLM/TheHive via breaker state + metrics
- **Deployment**: systemd units (VM) or K8s Deployment (cluster) with identical config via env vars; GPU only on Ollama pod
- **Secrets**: HashiCorp Vault agent file mounts — never env vars for API keys

---

## 1. SERVICE TOPOLOGY

### 1.1 Alert Flow Architecture

```
┌─────────────┐    HTTPS POST (JSON)    ┌──────────────┐    Redis Streams    ┌─────────────────┐
│   Wazuh     │ ──────────────────────▶ │  Intake API  │ ─────────────────▶  │  Triage Workers │
│   Manager   │   webhook /api/alerts   │  (FastAPI)   │   XADD alerts:*     │  (asyncio pool) │
└─────────────┘                         └──────────────┘                     └────────┬────────┘
       │                                    │                                          │
       │ HMAC-SHA256 header +               │                                          │
       │ source IP allowlist                │                                          │
       ▼                                    ▼                                          ▼
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│                              PRE-LLM SECURITY GATES (fail-closed)                        │
│  1. Prompt Injection Scan (`engine/trust_boundary.py:scan_for_injection`)               │
│  2. Advisory Provenance (`engine/advisory_provenance.py:validate_advisory_provenance`)  │
│  3. Trust Boundary (`engine/trust_boundary.py:enforce_trust_boundary`)                   │
│  → Any gate failure = REVIEW verdict, alert completed, NO LLM call                      │
└──────────────────────────────────────────────────────────────────────────────────────────┘
                                                                                          │
                                                                                          ▼
                                                                         ┌────────────────────────┐
                                                                         │  Local LLM (Ollama)    │
                                                                         │  16GB GPU: qwen2.5-    │
                                                                         │  coder-1.5b/7b-instruct│
                                                                         └────────────┬───────────┘
                                                                                      │
                                          ┌──────────────────────────────────────────┼──────────────────┐
                                          ▼                                          ▼                  ▼
                                 ┌─────────────────┐                       ┌─────────────────┐  ┌───────────────┐
                                 │   TheHive       │                       │  Redis Stream   │  │ Dead Letter   │
                                 │   Writeback     │                       │  block_proposals│  │  Stream (DLQ) │
                                 │   (adapter)     │                       │  (for pfSense)  │  │  (failed >3x) │
                                 └─────────────────┘                       └────────┬────────┘  └───────────────┘
                                                                                   │
                                                                                   ▼
                                                                        ┌──────────────────────┐
                                                                        │  Block Proposal      │
                                                                        │  Worker (strict mode)│
                                                                        │  → run_development_  │
                                                                        │    cycle() → PENDING │
                                                                        │    HUMAN MERGE       │
                                                                        │  (NO pfSense creds)  │
                                                                        └──────────────────────┘
```

**Webhook Authentication (fail-closed):**
- **HMAC-SHA256**: `X-Wazuh-Signature: sha256=<hex>` header validated against shared secret (Vault-managed, rotated 90 days). Invalid/missing → `401 Unauthorized`.
- **Source IP Allowlist**: Only configured Wazuh Manager IPs permitted (CIDR notation). Mismatch → `403 Forbidden`.
- Both checks in FastAPI middleware **before** payload parsing.

### 1.2 Component Responsibilities

| Component | Process | Concurrency | Key Integration Points |
|-----------|---------|-------------|------------------------|
| **Intake API** | FastAPI (uvicorn, 2 workers) | Async HTTP | HMAC + IP allowlist middleware → `engine/intake_wazuh.py:sanitize_payload()` → Redis Streams `XADD` |
| **Triage Workers** | Python asyncio (configurable N) | 1 task per alert | Pre-LLM gates (injection/provenance/trust) → `engine/soc_triage_pipeline.py:triage_alert()` via `InferenceService` |
| **Block Proposal Worker** | Separate process (single) | Sequential | `engine/pfsense_block_proposal.py:propose_pfsense_block()` → writes proposal to git; **NO pfSense credentials** |
| **Reaper** | Background task in triage worker | Periodic (30s) | `engine/queue_manager.py:reap_stale_jobs()` |
| **Metrics Exporter** | `/metrics` endpoint in Intake API | Prometheus format | `engine/observability.py:metrics.snapshot()` |

**Critical note:** `engine/soc_triage_pipeline.py:triage_alert()` **does NOT include** the pre-LLM security gates (injection scan, advisory provenance, trust boundary). Those gates exist in `engine/slm_triage_worker.py:run_worker()` and **must be replicated** in the new async triage worker before calling `triage_alert()`.

### 1.3 Worker Concurrency Model: **asyncio (not thread pool)**

**Rationale for asyncio over threads:**
- Local LLM inference (Ollama) is I/O-bound HTTP calls to `localhost:11434` — asyncio handles 50+ concurrent requests on 16GB GPU without thread overhead
- `engine/inference_service.py:InferenceService.generate()` is already synchronous; wrap in `asyncio.to_thread()` or use `httpx.AsyncClient` in `OpenAICompatibleProvider`
- SQLite `TriageQueueManager` uses blocking `sqlite3` — but we **replace SQLite with Redis Streams** (see §2), eliminating blocking DB calls
- Lease heartbeats (`engine/slm_triage_worker.py:_start_lease_heartbeat`) already use threading; migrate to `asyncio.create_task()` with `asyncio.sleep()`

**GPU Memory Model (corrected):**
- **Single weight copy** in VRAM (~4-5 GB for qwen2.5-coder-7b-q6_k, ~1.5 GB for 1.5b)
- **KV cache scales** with `OLLAMA_NUM_PARALLEL × context_length` — each parallel slot allocates its own KV cache
- **Set `OLLAMA_NUM_PARALLEL=4` explicitly** (default is 1). This is the single concurrency knob for LLM throughput.
- **Smaller model = MORE concurrency headroom**, not less: 1.5b model leaves ~12 GB for KV caches → can increase `OLLAMA_NUM_PARALLEL` to 8-12
- **Triage worker concurrency** = `replicas × TRIAGE_WORKER_CONCURRENCY` must equal tuned `OLLAMA_NUM_PARALLEL` budget (e.g., 2 replicas × 2 = 4)

**Concurrency configuration:**
```bash
# env vars (all derived from single OLLAMA_NUM_PARALLEL budget)
OLLAMA_NUM_PARALLEL=4              # Single source of truth for LLM parallelism
TRIAGE_WORKER_CONCURRENCY=2        # Per-process; replicas × this = OLLAMA_NUM_PARALLEL (2 × 2 = 4)
TRIAGE_WORKER_REPLICAS=2           # K8s replicas or systemd template count
```

### 1.4 Strict-Mode Block Proposals: Separate Worker

**Why separate process?**
- `propose_pfsense_block()` calls `run_development_cycle()` which spawns subprocesses, uses git, and performs cryptographic operations — **CPU/memory intensive, not I/O-bound**
- Must run with `--strict` mode CLI semantics; cannot be async
- Failure in block proposal must not block triage throughput
- Audit trail: every block proposal is a distinct, traceable event
- **Block worker writes proposals ONLY** — enforcement credentials exist ONLY in the human-approved post-merge deploy pipeline (separate CI/CD)

**Trigger mechanism:**
- Triage worker emits event to Redis Stream `block_proposals` on `severity in ("high", "critical")` AND `src_ip` present
- Block worker consumes with `XREADGROUP` (consumer group for at-least-once + idempotent processing)
- Payload: `{alert_id, src_ip, severity, llm_summary, llm_model, triage_correlation_id}`

---

## 2. BACKPRESSURE & RESILIENCE

### 2.1 Queue Choice: **Redis Streams (not SQLite, not in-memory)**

**Justification against healthcare SOC constraints:**

| Requirement | Redis Streams | SQLite (current) | In-Memory |
|-------------|---------------|------------------|-----------|
| Multi-worker concurrency | ✅ Consumer groups | ❌ Single-writer | ❌ No persistence |
| Persistence across restarts | ✅ AOF/RDB | ✅ | ❌ |
| Backpressure (maxlen) | ✅ `MAXLEN ~` | ❌ Manual | ❌ OOM risk |
| At-least-once + idempotent consumers | ✅ `XREADGROUP` + ACK + dedupe | ⚠️ Manual | ❌ |
| Horizontal scaling | ✅ Add consumers | ❌ | ❌ |
| HIPAA audit trail | ✅ Stream = append-only log | ✅ WAL | ❌ |
| Rate limiting visibility | ✅ `XINFO STREAM` | ❌ | ❌ |
| Local LLM 16GB GPU constraint | ✅ Decouples intake from inference | ❌ Blocks intake | ❌ |

**Stream configuration:**
```redis
# Alert intake streams (partitioned by severity for priority)
XADD alerts:critical MAXLEN ~ 10000 * <payload>
XADD alerts:high MAXLEN ~ 20000 * <payload>
XADD alerts:medium MAXLEN ~ 50000 * <payload>
XADD alerts:low MAXLEN ~ 100000 * <payload>

# Block proposal stream (single partition, low volume)
XADD block_proposals MAXLEN ~ 1000 * <payload>

# Dead letter stream (unbounded retention for audit)
XADD alerts:dlq * <payload>
```

**Priority handling — Weighted Round-Robin (anti-starvation):**
Workers consume across priority streams using weighted round-robin instead of strict priority, preventing low-severity starvation:
- Weights: critical=8, high=4, medium=2, low=1
- Each worker iteration: pick next stream per weight, `XREAD COUNT 1`, process, repeat
- Ensures critical/high get majority throughput while low/medium still make progress

**Idempotent Consumer / Deduplication (before TheHive case creation):**
```python
# In triage worker, before calling triage_alert()
alert_id = payload["alert_id"]
dedupe_key = f"triage:dedupe:{alert_id}"
# SETNX with 24h TTL — only first worker proceeds
if not await redis.set(dedupe_key, "1", nx=True, ex=86400):
    logger.info("Duplicate alert_id %s skipped", alert_id)
    await redis.xack(stream, group, msg_id)  # ACK and skip
    return
try:
    case_id = await triage_alert_async(payload)
finally:
    # Keep dedupe key for full TTL regardless of outcome
    pass
```

### 2.2 Retry Policy for LLM / TheHive Transient Failures

**LLM (Ollama) failures** — `engine/model_registry.py:OpenAICompatibleProvider.generate()` raises:
- `ConnectionError("QUOTA_EXCEEDED")` → **retry with exponential backoff**
- `ConnectionError("SERVER_ERROR")` → **retry with exponential backoff**
- `PermissionError("AUTH_FAILURE")` → **fail fast (config error)**
- `ValueError("MALFORMED_RESPONSE")` → **retry once (transient)**

**TheHive failures** — `engine/writeback/thehive.py:call_thehive_api()` raises:
- `requests.exceptions.RequestException` (timeout, connection) → **retry**
- HTTP 429 / 5xx → **retry**
- HTTP 401 / 403 → **fail fast (credential error)**
- HTTP 400 (validation) → **fail fast (payload error)**

**Retry configuration (env vars):**
```bash
TRIAGE_MAX_RETRIES=3                    # Total attempts including first
TRIAGE_BASE_DELAY_SEC=2                 # Base for exponential backoff
TRIAGE_MAX_DELAY_SEC=60                 # Cap
TRIAGE_RETRY_JITTER=0.1                 # ±10% jitter
TRIAGE_CIRCUIT_BREAKER_THRESHOLD=5      # Consecutive failures before open
TRIAGE_CIRCUIT_BREAKER_TIMEOUT=300      # Seconds before half-open
```

**Implementation:** Wrap `triage_alert()` in async retry decorator using `tenacity` (add dependency) or custom async retry loop with `asyncio.sleep()`.

### 2.3 Dead-Letter Handling for Permanently Failed Alerts

**Criteria for DLQ:**
- Exceeded `TRIAGE_MAX_RETRIES` (default 3)
- Non-retryable error: `AUTH_FAILURE`, payload validation, `MALFORMED_RESPONSE` (after 1 retry)
- Circuit breaker open (LLM/TheHive sustained outage)

**DLQ payload structure:**
```json
{
  "original_alert": {...},
  "attempt_count": 3,
  "last_error": "TheHive API error: 401 - Invalid API key",
  "error_class": "AUTH_FAILURE",
  "failed_at": "2025-01-15T10:30:00Z",
  "correlation_id": "uuid",
  "worker_id": "triage-worker-3",
  "llm_model_attempted": "qwen2.5-coder-7b-instruct-q6_k.gguf"
}
```

**DLQ consumer:** Separate `dlq-processor` service (manual or scheduled) that:
1. Alerts SOC analyst via TheHive case (escalation)
2. Allows replay after root cause fix (`XADD alerts:high` with same payload)
3. Maintains immutable audit trail (HIPAA requirement)

### 2.4 Circuit Breaker Pattern for LLM Provider Outages

**Implementation:** Per-provider circuit breaker in `ModelRouter.route_with_provider()` (enhance existing health check caching).

**States:**
- **CLOSED**: Normal operation, failures counted
- **OPEN**: After `TRIAGE_CIRCUIT_BREAKER_THRESHOLD` consecutive failures (default 5), **pause job claiming** (backpressure) — workers stop claiming new work, finish in-flight, retry after `TRIAGE_CIRCUIT_BREAKER_TIMEOUT`. **Never routes directly to DLQ.**
- **HALF_OPEN**: After `TRIAGE_CIRCUIT_BREAKER_TIMEOUT` (default 300s), allow 1 probe request; if success → CLOSED, else → OPEN

**Integration with existing P0-1 guard:** `engine/model_registry.py:LocalInferenceUnavailableError` already exists — circuit breaker **emits this same exception** so existing fail-closed logic in `slm_triage_worker.py` handles it identically.

**DLQ only after per-alert retry budget exhausted:** An alert reaches DLQ only after `TRIAGE_MAX_RETRIES` (default 3) attempts with the same error class. Circuit breaker OPEN state simply pauses new claims — in-flight retries continue with backoff.

### 2.5 Graceful Shutdown: Drain Queue Before Exit

**Signal handling (systemd/K8s):**
- `SIGTERM` → stop accepting new work, finish in-flight, exit
- `SIGINT` → same as SIGTERM
- `SIGKILL` → force kill (last resort)

**Shutdown sequence (asyncio):**
```python
async def shutdown(signal):
    logger.info(f"Received {signal.name}, initiating graceful shutdown...")
    # 1. Stop intake API (stop accepting webhooks)
    await intake_server.shutdown()
    
    # 2. Stop claiming new jobs from Redis
    worker.claiming = False
    
    # 3. Extend leases for in-flight jobs to max (prevent reaping) — DURING drain
    await worker.extend_leases_to_max()
    
    try:
        # 4. Wait for in-flight jobs (with timeout)
        max_wait = int(os.getenv("TRIAGE_DRAIN_TIMEOUT_SEC", "300"))
        await asyncio.wait_for(worker.drain_inflight(), timeout=max_wait)
    finally:
        # 5. Heartbeat leases one final time during cleanup
        await worker.heartbeat_inflight()
        
        # 6. Close Redis connections
        await redis.close()
        
        # 7. Close TheHive adapter session
        adapter.close()
    
    logger.info("Graceful shutdown complete")
```

**K8s preStop hook:** `/usr/bin/sleep 30` + `terminationGracePeriodSeconds: 300`

---

## 3. OBSERVABILITY

### 3.1 Health Probe Design

**Liveness Probe (`/health/live`):**
- Checks: Process is running, event loop not blocked
- Returns: `200 OK` with `{"status": "alive"}`
- **Does NOT check** Redis, LLM, TheHive — if those are down, worker should keep running (retry/DLQ)
- K8s: `livenessProbe.httpGet.path=/health/live`, `initialDelaySeconds=10`, `periodSeconds=10`

**Readiness Probe (`/health/ready`):**
- **Intake API**: Redis `PING` < 100ms (`engine/observability.py:health_redis()`) + not in "draining" state — **ONLY these two checks**
- **Triage Worker**: Redis reachable + not draining — **ONLY these two checks**
- **LLM/TheHive health**: Surfaced via circuit breaker state gauge (`soc_triage_circuit_breaker_state`) + metrics, **never** as readiness gate
- Returns: `200 OK` with `{"status": "ready", "checks": {...}}` or `503` with failed checks
- K8s: `readinessProbe.httpGet.path=/health/ready`, `initialDelaySeconds=5`, `periodSeconds=5`

**Startup Probe (`/health/startup`):**
- Same as readiness but longer timeout for cold starts (model loading)
- K8s: `startupProbe.httpGet.path=/health/ready`, `failureThreshold=30`, `periodSeconds=10`

### 3.2 Metrics Exposition: **Prometheus `/metrics` + Structured JSON Logs**

**Why both?**
- Prometheus: Dashboards, alerting, historical trends (Grafana)
- JSON logs: Correlation IDs, full context, immutable audit (Splunk/ELK, HIPAA)

**Prometheus metrics (expose via `prometheus-client` on `/metrics`):**

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `soc_triage_alerts_total` | Counter | `severity`, `status` (success/failed/dlq) | Total alerts processed |
| `soc_triage_latency_seconds` | Histogram | `severity` | End-to-end triage latency (p50, p95, p99) |
| `soc_triage_llm_latency_seconds` | Histogram | `model`, `provider` | LLM inference latency |
| `soc_triage_thehive_latency_seconds` | Histogram | `status` (success/failed) | TheHive API latency |
| `soc_triage_retries_total` | Counter | `component` (llm/thehive), `error_class` | Retry attempts |
| `soc_triage_circuit_breaker_state` | Gauge | `component` (llm/thehive) | 0=closed, 1=open, 2=half-open |
| `soc_triage_queue_depth` | Gauge | `severity` | Pending alerts per priority |
| `soc_triage_rejection_rate` | Gauge | — | Failed / Total (last 5 min window) |
| `soc_triage_observable_attachment_rate` | Gauge | `type` (yara/wazuh-rule) | Attachment success rate |
| `soc_triage_block_proposals_total` | Counter | `status` (submitted/rejected) | Block proposal outcomes |
| `soc_triage_worker_heartbeat_age_seconds` | Gauge | `worker_id` | Time since last heartbeat |

**Reuse existing metrics:** `engine/observability.py:metrics` registry → add `prometheus_client` exporter that wraps snapshot.

**Structured JSON logs:** Already implemented via `engine/observability.py:JsonFormatter` and `correlation_context()`. Ensure all components use `logger.info(..., extra={"correlation_id": cid, ...})`.

### 3.3 Key SLIs (Service Level Indicators)

| SLI | Target | Measurement |
|-----|--------|-------------|
| **Triage Latency p95** | < 30 seconds | `histogram_quantile(0.95, soc_triage_latency_seconds)` |
| **Alert Throughput** | > 100 alerts/min sustained | `rate(soc_triage_alerts_total[5m])` |
| **Rejection Rate** | < 1% | `soc_triage_rejection_rate` |
| **Observable Attachment Rate** | > 95% (yara), > 90% (wazuh-rule) | `soc_triage_observable_attachment_rate` |
| **Block Proposal Submission** | 100% for high/critical with src_ip | `soc_triage_block_proposals_total{status="submitted"}` |
| **Queue Depth (critical)** | < 100 | `soc_triage_queue_depth{severity="critical"}` |
| **Worker Availability** | 100% (N workers healthy) | `up{job="triage-worker"}` |

### 3.4 Alerting Thresholds (When to Page a Human)

| Alert | Condition | Severity | Runbook |
|-------|-----------|----------|---------|
| `TriageLatencyHigh` | p95 > 60s for 5m | critical | Check LLM GPU memory, Ollama logs, TheHive latency |
| `TriageRejectionRateHigh` | > 5% for 5m | critical | Check DLQ, TheHive auth, LLM circuit breaker |
| `TriageQueueBacklogCritical` | critical queue > 100 for 10m | critical | Scale workers, check LLM availability |
| `LLMCircuitBreakerOpen` | LLM breaker open > 2m | critical | Check Ollama service, GPU OOM, model loading |
| `TheHiveCircuitBreakerOpen` | TheHive breaker open > 5m | warning | Check TheHive API, network, API key rotation |
| `WorkerHeartbeatStale` | Any worker heartbeat > 2m | warning | Check worker process, OOM kill, lease loss |
| `DLQGrowthRate` | DLQ > 100 new entries/hour | warning | Investigate root cause, replay if fixed |
| `BlockProposalStalled` | No block proposals for high/critical in 1h | warning | Check block worker, Redis stream consumer lag |

---

## 4. DEPLOYMENT MODEL

### 4.1 Deployment Target: **systemd (VM) OR K8s Deployment (Cluster) — Same Artifacts**

**Container image:** `ghcr.io/centene/soc-triage:latest` (multi-arch amd64/arm64)

**systemd units (VM):**
```ini
# /etc/systemd/system/soc-triage-intake.service
[Unit]
Description=SOC Triage Intake API
After=network.target redis.service
Requires=redis.service

[Service]
Type=exec
User=soc-triage
EnvironmentFile=/etc/soc-triage/env
ExecStart=/opt/soc-triage/bin/uvicorn engine.intake_api:app --host 0.0.0.0 --port 8080 --workers 2
Restart=on-failure
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target

# /etc/systemd/system/soc-triage-worker@.service (template, N instances)
[Unit]
Description=SOC Triage Worker %i
After=network.target redis.service soc-triage-intake.service
Requires=redis.service

[Service]
Type=exec
User=soc-triage
EnvironmentFile=/etc/soc-triage/env
ExecStart=/opt/soc-triage/bin/python -m engine.triage_worker --worker-id %i
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target

# /etc/systemd/system/soc-triage-block-worker.service
[Unit]
Description=SOC Block Proposal Worker
After=network.target redis.service
Requires=redis.service

[Service]
Type=exec
User=soc-triage
EnvironmentFile=/etc/soc-triage/env
ExecStart=/opt/soc-triage/bin/python -m engine.block_worker
Restart=on-failure
RestartSec=30
StandardOutput=journal
StandardError=journal
```

**K8s Deployment (cluster):**
```yaml
# intake-api-deployment.yaml
# vault.hashicorp.io/agent-inject: "true"
# vault.hashicorp.io/role: "soc-triage"
# vault.hashicorp.io/agent-inject-secret-thehive: "secret/data/soc/triage/thehive"
# vault.hashicorp.io/agent-inject-template-thehive: |
#   {{- with secret "secret/data/soc/triage/thehive" -}}
#   THEHIVE_API_KEY={{ .Data.data.api_key }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-redis: "secret/data/soc/triage/redis"
# vault.hashicorp.io/agent-inject-template-redis: |
#   {{- with secret "secret/data/soc/triage/redis" -}}
#   REDIS_PASSWORD={{ .Data.data.password }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-worker-keys: "secret/data/soc/triage/worker_keys"
# vault.hashicorp.io/agent-inject-template-worker-keys: |
#   {{- with secret "secret/data/soc/triage/worker_keys" -}}
#   {{ .Data.data.keys_json }}
#   {{- end }}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: soc-triage-intake
spec:
  replicas: 2
  selector:
    matchLabels:
      app: soc-triage-intake
  template:
    metadata:
      annotations:
        vault.hashicorp.io/agent-inject: "true"
        vault.hashicorp.io/role: "soc-triage"
        vault.hashicorp.io/agent-inject-secret-thehive: "secret/data/soc/triage/thehive"
        vault.hashicorp.io/agent-inject-template-thehive: |
          {{- with secret "secret/data/soc/triage/thehive" -}}
          THEHIVE_API_KEY={{ .Data.data.api_key }}
          {{- end }}
        vault.hashicorp.io/agent-inject-secret-redis: "secret/data/soc/triage/redis"
        vault.hashicorp.io/agent-inject-template-redis: |
          {{- with secret "secret/data/soc/triage/redis" -}}
          REDIS_PASSWORD={{ .Data.data.password }}
          {{- end }}
        vault.hashicorp.io/agent-inject-secret-worker-keys: "secret/data/soc/triage/worker_keys"
        vault.hashicorp.io/agent-inject-template-worker-keys: |
          {{- with secret "secret/data/soc/triage/worker_keys" -}}
          {{ .Data.data.keys_json }}
          {{- end }}
    spec:
      containers:
      - name: intake
        image: ghcr.io/centene/soc-triage:latest
        command: ["uvicorn", "engine.intake_api:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "2"]
        ports:
        - containerPort: 8080
        envFrom:
        - configMapRef:
            name: soc-triage-config
        livenessProbe:
          httpGet:
            path: /health/live
            port: 8080
          initialDelaySeconds: 10
          periodSeconds: 10
        readinessProbe:
          httpGet:
            path: /health/ready
            port: 8080
          initialDelaySeconds: 5
          periodSeconds: 5
        resources:
          requests:
            memory: "512Mi"
            cpu: "500m"
          limits:
            memory: "1Gi"
            cpu: "1000m"
---
# triage-worker-deployment.yaml
# vault.hashicorp.io/agent-inject: "true"
# vault.hashicorp.io/role: "soc-triage"
# vault.hashicorp.io/agent-inject-secret-thehive: "secret/data/soc/triage/thehive"
# vault.hashicorp.io/agent-inject-template-thehive: |
#   {{- with secret "secret/data/soc/triage/thehive" -}}
#   THEHIVE_API_KEY={{ .Data.data.api_key }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-redis: "secret/data/soc/triage/redis"
# vault.hashicorp.io/agent-inject-template-redis: |
#   {{- with secret "secret/data/soc/triage/redis" -}}
#   REDIS_PASSWORD={{ .Data.data.password }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-worker-keys: "secret/data/soc/triage/worker_keys"
# vault.hashicorp.io/agent-inject-template-worker-keys: |
#   {{- with secret "secret/data/soc/triage/worker_keys" -}}
#   {{ .Data.data.keys_json }}
#   {{- end }}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: soc-triage-worker
spec:
  replicas: 2  # TRIAGE_WORKER_REPLICAS; replicas × TRIAGE_WORKER_CONCURRENCY = OLLAMA_NUM_PARALLEL (2 × 2 = 4)
  selector:
    matchLabels:
      app: soc-triage-worker
  template:
    metadata:
      annotations:
        vault.hashicorp.io/agent-inject: "true"
        vault.hashicorp.io/role: "soc-triage"
        vault.hashicorp.io/agent-inject-secret-thehive: "secret/data/soc/triage/thehive"
        vault.hashicorp.io/agent-inject-template-thehive: |
          {{- with secret "secret/data/soc/triage/thehive" -}}
          THEHIVE_API_KEY={{ .Data.data.api_key }}
          {{- end }}
        vault.hashicorp.io/agent-inject-secret-redis: "secret/data/soc/triage/redis"
        vault.hashicorp.io/agent-inject-template-redis: |
          {{- with secret "secret/data/soc/triage/redis" -}}
          REDIS_PASSWORD={{ .Data.data.password }}
          {{- end }}
        vault.hashicorp.io/agent-inject-secret-worker-keys: "secret/data/soc/triage/worker_keys"
        vault.hashicorp.io/agent-inject-template-worker-keys: |
          {{- with secret "secret/data/soc/triage/worker_keys" -}}
          {{ .Data.data.keys_json }}
          {{- end }}
    spec:
      containers:
      - name: worker
        image: ghcr.io/centene/soc-triage:latest
        command: ["python", "-m", "engine.triage_worker"]
        envFrom:
        - configMapRef:
            name: soc-triage-config
        resources:
          requests:
            memory: "2Gi"
            cpu: "1000m"
          limits:
            memory: "4Gi"
            cpu: "2000m"
        # NO GPU request — only Ollama pod holds GPU
---
# ollama-deployment.yaml (GPU holder)
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ollama
spec:
  replicas: 1
  selector:
    matchLabels:
      app: ollama
  template:
    spec:
      containers:
      - name: ollama
        image: ollama/ollama:latest
        ports:
        - containerPort: 11434
        env:
        - name: OLLAMA_NUM_PARALLEL
          value: "4"  # Single concurrency knob for LLM parallelism
        resources:
          requests:
            memory: "8Gi"
            cpu: "2000m"
            nvidia.com/gpu: "1"
          limits:
            memory: "12Gi"
            cpu: "4000m"
            nvidia.com/gpu: "1"
        volumeMounts:
        - name: ollama-models
          mountPath: /root/.ollama
      volumes:
      - name: ollama-models
        persistentVolumeClaim:
          claimName: ollama-models-pvc
---
# block-worker-deployment.yaml
# vault.hashicorp.io/agent-inject: "true"
# vault.hashicorp.io/role: "soc-triage"
# vault.hashicorp.io/agent-inject-secret-thehive: "secret/data/soc/triage/thehive"
# vault.hashicorp.io/agent-inject-template-thehive: |
#   {{- with secret "secret/data/soc/triage/thehive" -}}
#   THEHIVE_API_KEY={{ .Data.data.api_key }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-redis: "secret/data/soc/triage/redis"
# vault.hashicorp.io/agent-inject-template-redis: |
#   {{- with secret "secret/data/soc/triage/redis" -}}
#   REDIS_PASSWORD={{ .Data.data.password }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-worker-keys: "secret/data/soc/triage/worker_keys"
# vault.hashicorp.io/agent-inject-template-worker-keys: |
#   {{- with secret "secret/data/soc/triage/worker_keys" -}}
#   {{ .Data.data.keys_json }}
#   {{- end }}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: soc-triage-block-worker
spec:
  replicas: 1
  selector:
    matchLabels:
      app: soc-triage-block-worker
  template:
    metadata:
      annotations:
        vault.hashicorp.io/agent-inject: "true"
        vault.hashicorp.io/role: "soc-triage"
        vault.hashicorp.io/agent-inject-secret-thehive: "secret/data/soc/triage/thehive"
        vault.hashicorp.io/agent-inject-template-thehive: |
          {{- with secret "secret/data/soc/triage/thehive" -}}
          THEHIVE_API_KEY={{ .Data.data.api_key }}
          {{- end }}
        vault.hashicorp.io/agent-inject-secret-redis: "secret/data/soc/triage/redis"
        vault.hashicorp.io/agent-inject-template-redis: |
          {{- with secret "secret/data/soc/triage/redis" -}}
          REDIS_PASSWORD={{ .Data.data.password }}
          {{- end }}
        vault.hashicorp.io/agent-inject-secret-worker-keys: "secret/data/soc/triage/worker_keys"
        vault.hashicorp.io/agent-inject-template-worker-keys: |
          {{- with secret "secret/data/soc/triage/worker_keys" -}}
          {{ .Data.data.keys_json }}
          {{- end }}
    spec:
      containers:
      - name: block-worker
        image: ghcr.io/centene/soc-triage:latest
        command: ["python", "-m", "engine.block_worker"]
        envFrom:
        - configMapRef:
            name: soc-triage-config
        resources:
          requests:
            memory: "1Gi"
            cpu: "500m"
          limits:
            memory: "2Gi"
            cpu: "1000m"
        # NO GPU request
```

### 4.2 Configuration Management: **Vault Agent File Mounts + ConfigMap (non-secret only)**

**ConfigMap (`soc-triage-config`) — non-secret config ONLY:**
```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: soc-triage-config
data:
  TRIAGE_WORKER_CONCURRENCY: "2"
  TRIAGE_WORKER_REPLICAS: "2"
  TRIAGE_MAX_RETRIES: "3"
  TRIAGE_BASE_DELAY_SEC: "2"
  TRIAGE_MAX_DELAY_SEC: "60"
  TRIAGE_CIRCUIT_BREAKER_THRESHOLD: "5"
  TRIAGE_CIRCUIT_BREAKER_TIMEOUT: "300"
  TRIAGE_DRAIN_TIMEOUT_SEC: "300"
  REDIS_URL: "redis://redis:6379"
  REDIS_STREAM_PREFIX: "alerts"
  THEHIVE_URL: "https://thehive.soc.centene.internal"
  SOC_ROUTING_MODE: "production"
  SOC_MOCK_LLM_URL: "http://ollama:11434"
  LOG_LEVEL: "INFO"
  LOG_FORMAT: "json"
  OLLAMA_NUM_PARALLEL: "4"
```

**Secrets — Vault Agent Injector mounts to tmpfs (`/run/secrets/`):**
```yaml
# Vault Agent Injector annotations on each pod:
# vault.hashicorp.io/agent-inject: "true"
# vault.hashicorp.io/role: "soc-triage"
# vault.hashicorp.io/agent-inject-secret-thehive: "secret/data/soc/triage/thehive"
# vault.hashicorp.io/agent-inject-template-thehive: |
#   {{- with secret "secret/data/soc/triage/thehive" -}}
#   THEHIVE_API_KEY={{ .Data.data.api_key }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-redis: "secret/data/soc/triage/redis"
# vault.hashicorp.io/agent-inject-template-redis: |
#   {{- with secret "secret/data/soc/triage/redis" -}}
#   REDIS_PASSWORD={{ .Data.data.password }}
#   {{- end }}
# vault.hashicorp.io/agent-inject-secret-worker-keys: "secret/data/soc/triage/worker_keys"
# vault.hashicorp.io/agent-inject-template-worker-keys: |
#   {{- with secret "secret/data/soc/triage/worker_keys" -}}
#   {{ .Data.data.keys_json }}
#   {{- end }}
```

**Mount paths (read by application at runtime):**
- `/run/secrets/thehive_api_key` → `THEHIVE_API_KEY`
- `/run/secrets/redis_password` → `REDIS_PASSWORD`
- `/run/secrets/worker_keys.json` → `WORKER_KEY_REGISTRY_PATH`

**Local development:** `.env` file (gitignored) with same keys — **never committed**.

**Never:** Hardcode secrets in code, commit `.env`, use env vars for API keys in production, use K8s `Secret` resources for sensitive data.

### 4.3 Dependency Startup Ordering

```
1. Redis (standalone or cluster) ──▶ Healthy (PING)
2. Ollama (local LLM) ──▶ Model loaded (/v1/models returns qwen2.5-coder-*)
3. Intake API ──▶ Ready (Redis reachable ONLY — Ollama/TheHive verified via breaker state + metrics, never readiness)
4. Triage Workers ──▶ Ready (Redis + not draining ONLY — Ollama/TheHive verified via breaker state + metrics, never readiness)
5. Block Worker ──▶ Ready (Redis + git + dev cycle deps)
6. Wazuh Manager ──▶ Register webhook to Intake API /api/alerts
```

**Implementation:** K8s `initContainers` for Redis/Ollama checks; systemd `After=` and `Requires=` as shown above.

### 4.4 Rollback Strategy If New Version Causes Alert Loss

**Canary deployment with shadow mode:**
1. Deploy new version alongside vN (blue/green or canary)
2. Run **shadow mode**: mirror production traffic to new version, discard results, compare metrics
3. Promote to 10% → 50% → 100% over 24h if SLIs met
4. **Rollback trigger**: Any alert loss (DLQ growth, queue depth anomaly, rejection rate spike)

**Rollback procedure (< 5 min):**
```bash
# K8s
kubectl rollout undo deployment/soc-triage-worker
kubectl rollout undo deployment/soc-triage-intake

# systemd
systemctl stop soc-triage-worker@*
systemctl start soc-triage-worker@*  # Old version still on disk
```

**Data safety:** Redis Streams retain all alerts during rollback — no alert loss if consumers restart with same consumer group.

---

## 5. SECURITY CONSIDERATIONS

### 5.1 Credential Storage

| Credential | Storage | Rotation | Access |
|------------|---------|----------|--------|
| TheHive API Key | HashiCorp Vault (KV v2) → Vault Agent → `/run/secrets/thehive_api_key` | 90 days | Read-only at runtime via file mount |
| Redis Password | HashiCorp Vault (KV v2) → Vault Agent → `/run/secrets/redis_password` | 90 days | Read-only at runtime via file mount |
| OPENROUTER_API_KEY | Vault (dev only) → file mount | 90 days | Read-only, dev namespace only |
| Worker Ed25519 Keys | Vault (KV v2) → Vault Agent → `/run/secrets/worker_keys.json` | On worker identity change | Worker process only (600 perms on mount) |
| pfSense SSH/API Keys | **NOT in triage service** — exist ONLY in post-merge deploy pipeline (separate CI/CD, separate Vault path) | 90 days | Deploy pipeline only |

**Implementation:**
- Vault Agent Injector mounts secrets to tmpfs (`/run/secrets/`) — never disk, never env vars
- Application reads secrets from files at runtime (not module load)
- `engine/writeback/thehive.py:TheHiveWritebackAdapter` reads API key from `/run/secrets/thehive_api_key` file
- `SOC_ALLOW_UNAUTHENTICATED_REDIS=1` forbidden in prod — Redis AUTH mandatory

### 5.2 Network Segmentation

```
┌─────────────────────────────────────────────────────────────────┐
│                    SOC MANAGEMENT VLAN (10.10.0.0/16)           │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │ Wazuh Mgr   │  │ TheHive     │  │ Vault       │              │
│  │ (source)    │  │ (target)    │  │ (secrets)   │              │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘              │
└─────────┼────────────────┼────────────────┼─────────────────────┘
          │                │                │
          ▼                ▼                ▼
┌─────────────────────────────────────────────────────────────────┐
│                 TRIAGE SERVICE VLAN (10.20.0.0/16)              │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │ Intake API  │  │ Triage      │  │ Block       │              │
│  │ :8080       │  │ Workers     │  │ Worker      │              │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘              │
└─────────┼────────────────┼────────────────┼─────────────────────┘
          │                │                │
          ▼                ▼                ▼
┌─────────────────────────────────────────────────────────────────┐
│                 INFERENCE VLAN (10.30.0.0/16)                   │
│  ┌─────────────┐  ┌─────────────┐                               │
│  │ Ollama      │  │ Redis       │                               │
│  │ :11434 (GPU)│  │ :6379       │                               │
│  └─────────────┘  └─────────────┘                               │
└─────────────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    PFSENSE MGMT VLAN (10.40.0.0/16)             │
│  ┌─────────────┐                                               │
│  │ pfSense     │  ◀── Post-merge deploy pipeline ONLY (human-approved,   │
│  │ (firewall)  │       git-mediated)                                     │
│  └─────────────┘                                               │
└─────────────────────────────────────────────────────────────────┘
```

**Rules:**
- Triage service **CANNOT** reach pfSense directly — block proposals go through `run_development_cycle()` → git → human approval → separate CI/CD pipeline deploys to pfSense
- No AI worker initiates pfSense changes. Only the human-approved post-merge deploy pipeline (separate CI/CD) deploys to pfSense.
- TheHive API accessible only from Triage VLAN (mTLS recommended)
- Redis requires AUTH (`REDIS_PASSWORD`) — `SOC_ALLOW_UNAUTHENTICATED_REDIS=1` forbidden in prod

### 5.3 Audit Trail: Immutable Log for Every Alert Processed

**Three-layer audit:**
1. **Redis Stream** (`alerts:*`) — Append-only log, **time-based trim via `XTRIM MINID`** (retain 6 years per HIPAA §164.316(b)(2)(i) documentation retention). `MAXLEN ~` approximate trimming is NOT used for audit streams.
2. **Structured JSON Logs** (stdout → journald → Splunk/SIEM) — **System of record** for correlation IDs, full context, immutable retention per SIEM policy
3. **TheHive Case** — Business-level audit with analyst actions

**Required log fields (every triage):**
```json
{
  "timestamp": "2025-01-15T10:30:00.123Z",
  "correlation_id": "uuid",
  "alert_id": "wazuh-rule-12345",
  "severity": "high",
  "src_ip": "203.0.113.42",
  "agent_name": "web-01",
  "llm_model": "qwen2.5-coder-7b-instruct-q6_k.gguf",
  "llm_latency_ms": 2450,
  "thehive_case_id": "CASE-1234",
  "thehive_latency_ms": 180,
  "yara_attached": true,
  "wazuh_rule_attached": false,
  "block_proposal_submitted": true,
  "block_proposal_id": "BP-789",
  "status": "completed",
  "worker_id": "triage-worker-3",
  "processing_time_ms": 5200
}
```

**Immutability & Retention:**
- Redis Streams: `XTRIM MINID <entry-id-6-years-ago>` via scheduled job — never `XDEL`, never `MAXLEN ~` on audit streams
- DLQ stream: Never trimmed
- SIEM (Splunk/ELK): Primary immutable store per HIPAA 6-year documentation retention requirement (§164.316(b)(2)(i)); no mandated 90-day log period

### 5.4 Rate Limiting to Prevent LLM Cost Runaway

**Even with local LLM (no per-token cost), GPU saturation = denial of service.**

**Rate limiters (token bucket, per-worker):**
```python
# In triage worker, before calling InferenceService.generate()
LLM_RATE_LIMIT = TokenBucket(
    rate=int(os.getenv("LLM_REQUESTS_PER_MINUTE", "30")),  # 30 req/min per worker
    burst=int(os.getenv("LLM_BURST", "5"))
)

THEHIVE_RATE_LIMIT = TokenBucket(
    rate=int(os.getenv("THEHIVE_REQUESTS_PER_MINUTE", "60")),
    burst=int(os.getenv("THEHIVE_BURST", "10"))
)
```

**Global circuit breaker** (see §2.4) protects against sustained LLM outage.

**Alert on rate limit saturation:**
- `LLMRateLimitExceeded` > 10/min → warning (investigate alert storm)
- `LLMRateLimitExceeded` > 50/min → critical (possible Wazuh misconfig / attack)

---

## 6. MIGRATION PATH

### 6.1 Current State → Target State Mapping

| Current | Target | Reuse? | Effort |
|---------|--------|--------|--------|
| `triage_alert(alert_dict)` sync function | `TriageWorker.process_alert()` async method | ✅ Core logic | Low |
| `engine/intake_wazuh.py` stdin → SQLite | FastAPI `/api/alerts` → Redis Streams | ✅ `sanitize_payload()`, `validate_payload()` | Medium |
| `engine/queue_manager.py` SQLite | Redis Streams consumer groups | ❌ Rewrite queue layer | High |
| `engine/slm_triage_worker.py` thread + SQLite | asyncio + Redis Streams | ✅ Prompt fencing, policy, trust boundary | Medium |
| `engine/pfsense_block_proposal.py` CLI | Block Worker consuming `block_proposals` stream | ✅ `propose_pfsense_block()` | Low |
| `engine/observability.py` metrics | Prometheus exporter + existing JSON logs | ✅ `metrics` registry, `record_writeback()` | Low |
| `engine/writeback/thehive.py` adapter | Same adapter, async wrapper | ✅ `TheHiveWritebackAdapter` | Low |

### 6.2 What Can Be Reused (Minimal Changes)

1. **`engine/soc_triage_pipeline.py:triage_alert()`** — Core logic unchanged; wrap in async retry + circuit breaker
2. **`engine/pfsense_block_proposal.py:propose_pfsense_block()`** — Pure function; called by block worker
3. **`engine/writeback/thehive.py:TheHiveWritebackAdapter`** — Use as-is; add async `call_thehive_api_async()` wrapper
4. **`engine/observability.py`** — All metrics, logging, health checks; add Prometheus exporter
5. **`engine/model_registry.py` / `inference_service.py`** — Add async provider (`httpx.AsyncClient`) alongside sync
6. **`engine/intake_wazuh.py:sanitize_payload()`, `validate_payload()`, `calculate_severity()`** — Pure functions; reuse in FastAPI endpoint
7. **`engine/queue_priority.py:severity_to_priority()`** — Reuse for Redis stream routing logic

### 6.3 What Needs Rewriting

1. **Queue layer** — Replace `engine/queue_manager.py` SQLite with Redis Streams consumer groups
2. **Intake API** — New FastAPI service (`engine/intake_api.py`)
3. **Triage Worker** — New asyncio-based worker (`engine/triage_worker.py`)
4. **Block Worker** — New stream consumer (`engine/block_worker.py`)
5. **Health/Metrics endpoints** — Add to Intake API
6. **Circuit breaker** — Add to `ModelRouter` or wrapper
7. **DLQ handling** — New `engine/dlq_processor.py`
8. **Deployment configs** — systemd units, K8s manifests, Helm chart

### 6.4 Phased Rollout Plan

#### Phase 0: Foundation (Week 1-2)
- [ ] Provision Redis cluster (3-node, AOF enabled, persistence)
- [ ] Deploy Ollama with qwen2.5-coder-7b-instruct-q6_k.gguf on GPU node
- [ ] Create Vault secrets paths, K8s namespace, network policies
- [ ] Build container image with all dependencies
- [ ] Implement `engine/intake_api.py` (FastAPI, webhook → Redis Streams)
- [ ] Implement Redis Streams consumer group logic in `engine/triage_worker.py`
- [ ] Port `engine/observability.py` metrics to Prometheus exporter

#### Phase 1: Shadow Mode (Week 3-4)
- [ ] Deploy Intake API + 1 Triage Worker to staging
- [ ] Configure Wazuh to **duplicate** alerts to new Intake API (original CLI pipeline unchanged)
- [ ] Run shadow for 1 week: compare TheHive cases, latency, rejection rate
- [ ] Tune `TRIAGE_WORKER_CONCURRENCY`, rate limits, circuit breaker thresholds
- [ ] Validate DLQ handling with injected failures

#### Phase 2: Partial Cutover (Week 5-6)
- [ ] Route **low/medium severity** alerts to new pipeline (10% → 50% → 100%)
- [ ] Keep high/critical on CLI pipeline for safety
- [ ] Deploy Block Worker in shadow mode (emit proposals, don't execute dev cycle)
- [ ] Monitor SLIs daily; alert on any regression

#### Phase 3: Full Cutover (Week 7)
- [ ] Route **all severities** to new pipeline
- [ ] Decommission CLI intake (`engine/intake_wazuh.py` stdin mode)
- [ ] Enable Block Worker dev cycle execution (strict mode)
- [ ] Run chaos tests: kill workers, restart Redis, Ollama OOM, TheHive downtime
- [ ] Document runbooks, handoff to SOC operations

#### Phase 4: Hardening (Week 8+)
- [ ] mTLS between all services
- [ ] Automated failover testing (monthly)
- [ ] Capacity planning: alert volume growth, GPU scaling
- [ ] HIPAA audit log verification
- [ ] Cost optimization: model quantization, batch inference

---

## Appendix A: Redis Stream Schemas

### Alert Intake Stream (`alerts:{severity}`)
```json
{
  "alert_id": "wazuh-rule-12345",
  "correlation_id": "uuid",
  "raw_alert": "{...}",           // Full Wazuh JSON
  "sanitized_payload": "{...}",   // Output of sanitize_payload()
  "severity": 4,                  // Numeric 0-5 (queue_priority)
  "priority": 2,                  // queue_priority.py output
  "src_ip": "203.0.113.42",
  "agent_name": "web-01",
  "rule_id": "12345",
  "received_at": "2025-01-15T10:30:00.123Z",
  "attempt": 0
}
```

### Block Proposal Stream (`block_proposals`)
```json
{
  "proposal_id": "BP-789",
  "correlation_id": "uuid",
  "alert_id": "wazuh-rule-12345",
  "src_ip": "203.0.113.42",
  "severity": "high",
  "llm_summary": "Brute force SSH from known malicious IP",
  "llm_model": "qwen2.5-coder-7b-instruct-q6_k.gguf",
  "thehive_case_id": "CASE-1234",
  "created_at": "2025-01-15T10:30:05.456Z"
}
```

### Dead Letter Stream (`alerts:dlq`)
```json
{
  "original_stream": "alerts:high",
  "original_id": "redis-stream-entry-id",
  "alert_id": "wazuh-rule-12345",
  "correlation_id": "uuid",
  "attempt_count": 3,
  "last_error": "TheHive API error: 401 - Invalid API key",
  "error_class": "AUTH_FAILURE",
  "failed_at": "2025-01-15T10:35:00Z",
  "worker_id": "triage-worker-3",
  "llm_model_attempted": "qwen2.5-coder-7b-instruct-q6_k.gguf",
  "full_payload": "{...}"
}
```

---

## Appendix B: Environment Variable Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `TRIAGE_WORKER_CONCURRENCY` | `2` | Max concurrent triage tasks per worker process |
| `TRIAGE_MAX_RETRIES` | `3` | Total attempts per alert (incl. first) |
| `TRIAGE_BASE_DELAY_SEC` | `2` | Exponential backoff base |
| `TRIAGE_MAX_DELAY_SEC` | `60` | Backoff cap |
| `TRIAGE_RETRY_JITTER` | `0.1` | ±Jitter fraction |
| `TRIAGE_CIRCUIT_BREAKER_THRESHOLD` | `5` | Consecutive failures to open breaker |
| `TRIAGE_CIRCUIT_BREAKER_TIMEOUT` | `300` | Seconds before half-open |
| `TRIAGE_DRAIN_TIMEOUT_SEC` | `300` | Max wait for in-flight on shutdown |
| `REDIS_URL` | `redis://localhost:6379` | Redis connection string |
| `REDIS_PASSWORD` | (required) | Redis AUTH password |
| `REDIS_STREAM_PREFIX` | `alerts` | Stream key prefix |
| `THEHIVE_URL` | `http://localhost:9000` | TheHive base URL |
| `THEHIVE_API_KEY` | (required) | TheHive API key |
| `SOC_ROUTING_MODE` | `production` | `production` \| `development` \| `test` |
| `SOC_MOCK_LLM_URL` | `http://localhost:11434` | Ollama base URL |
| `LLM_REQUESTS_PER_MINUTE` | `30` | Per-worker rate limit |
| `LLM_BURST` | `5` | Token bucket burst |
| `THEHIVE_REQUESTS_PER_MINUTE` | `60` | Per-worker TheHive rate limit |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `LOG_FORMAT` | `json` | `json` \| `text` |

---

## Appendix C: File References for Integration Points

**⚠️ ALL FILE:LINE REFERENCES BELOW ARE UNVERIFIED — MUST BE GREP-CONFIRMED BEFORE IMPLEMENTATION**

| Design Element | Source File:Line |
|----------------|------------------|
| `triage_alert()` core logic | `engine/soc_triage_pipeline.py:138` |
| Alert validation | `engine/soc_triage_pipeline.py:39` |
| LLM prompt building | `engine/soc_triage_pipeline.py:63` |
| LLM response parsing | `engine/soc_triage_pipeline.py:94` |
| TheHive payload + adapter | `engine/soc_triage_pipeline.py:115` |
| YARA/Wazuh observable attachment | `engine/soc_triage_pipeline.py:165` |
| `propose_pfsense_block()` | `engine/pfsense_block_proposal.py:25` |
| Severity validation for blocks | `engine/pfsense_block_proposal.py:35` |
| IP extraction | `engine/pfsense_block_proposal.py:95` |
| Intake sanitization | `engine/intake_wazuh.py:140` |
| Queue priority mapping | `engine/queue_priority.py:45` |
| SQLite queue manager | `engine/queue_manager.py:70` |
| Lease heartbeat | `engine/slm_triage_worker.py:140` |
| Stale job reaping | `engine/queue_manager.py:220` |
| Model router + providers | `engine/model_registry.py:180` |
| Inference service | `engine/inference_service.py:38` |
| TheHive adapter | `engine/writeback/thehive.py:140` |
| Observability metrics | `engine/observability.py:180` |
| Health checks | `engine/observability.py:300` |
| Worker key registry | `contracts/worker_key_registry.py:25` |
| Development cycle (strict) | `engine/development_orchestrator.py` |
| Prompt injection scan | `engine/trust_boundary.py:scan_for_injection` |
| Advisory provenance | `engine/advisory_provenance.py:validate_advisory_provenance` |
| Trust boundary enforcement | `engine/trust_boundary.py:enforce_trust_boundary` |

---

## Changelog

### Version 1.1 — Architecture Review Corrections Applied

| # | Section | Correction |
|---|---------|------------|
| 1 | §5.1 | Removed pfSense SSH/API keys from Block Worker; enforcement credentials exist ONLY in human-approved post-merge deploy pipeline |
| 2 | §1.1/§1.2 | Added explicit pre-LLM gate stage (injection scan + advisory provenance + trust boundary) mirroring `slm_triage_worker.run_worker`; stated `triage_alert()` alone does NOT include these gates |
| 3 | §1.1 | Added webhook authentication: HMAC-SHA256 shared-secret header validated fail-closed (401) + Wazuh source IP allowlist |
| 4 | §2.1 | Replaced "exactly-once" with "at-least-once + idempotent consumers"; added alert_id dedupe via Redis SETNX with TTL before TheHive case creation |
| 5 | §2.4 | Circuit breaker OPEN pauses job claiming (backpressure), never routes directly to DLQ; DLQ only after per-alert retry budget exhausted |
| 6 | §1.3 | Fixed VRAM model: single weight copy, KV cache scales with OLLAMA_NUM_PARALLEL × context; set OLLAMA_NUM_PARALLEL=4 explicitly (default 1); smaller model = MORE concurrency headroom |
| 7 | §4.1 | Removed all GPU requests from triage/block worker pods; only Ollama holds GPU; single concurrency knob: replicas × per-process concurrency = tuned OLLAMA_NUM_PARALLEL budget |
| 8 | §5.3 | Replaced MAXLEN audit claim with MINID time-based trim + JSON logs to SIEM as system of record; corrected HIPAA to 6-year documentation retention (§164.316(b)(2)(i)); no mandated 90-day log period |
| 9 | §3.1 | Intake readiness = Redis reachable + not draining ONLY; LLM/TheHive health surfaced via breaker state + metrics, never readiness |
| 10 | §2.5 | Extend/heartbeat leases DURING drain (try/finally), not after |
| 11 | §4.2/§5.1 | Resolved secrets contradiction: standardized on Vault-agent file mounts to tmpfs (`/run/secrets/`); env vars only for non-secret config |
| 12 | §2.1 | Weighted round-robin across priority streams (critical=8, high=4, medium=2, low=1) instead of strict priority for anti-starvation |
| 13 | Appendix C | Marked all file:line references UNVERIFIED — must be grep-confirmed before implementation |

### Version 1.1.1 — Residual Fixes

| # | Section | Correction |
|---|---------|------------|
| 1 | §5.2 | Deleted "Only Block Worker initiates pfSense changes"; replaced with "No AI worker initiates pfSense changes. Only the human-approved post-merge deploy pipeline (separate CI/CD) deploys to pfSense." |
| 2 | §5.2 | Changed VLAN diagram pfSense arrow annotation from "Block worker ONLY (strict mode, human-approved, git-mediated)" to "Post-merge deploy pipeline ONLY (human-approved, git-mediated)" |
| 3 | §4.1 | Removed `envFrom: secretRef: soc-triage-secrets` from all three K8s deployments (intake, triage-worker, block-worker); added Vault Agent Injector annotations to each pod template; kept configMapRef |
| 4 | §3.1 / §4.3 | Aligned readiness with startup ordering: Intake Ready = Redis reachable ONLY; Triage Worker Ready = Redis + not draining ONLY; removed "circuit breaker CLOSED" from Triage Worker readiness check; Ollama/TheHive verified via breaker state + metrics, never readiness |
| 5 | §1.3 / §4.1 / §4.2 / Appendix B | Standardized concurrency: OLLAMA_NUM_PARALLEL=4, TRIAGE_WORKER_CONCURRENCY=2, TRIAGE_WORKER_REPLICAS=2 (2×2=4); updated env block, example, manifest comment, ConfigMap, and Appendix B default (was 8) |

Fixed typos: "headroom" → "headroom", "90-day" → "90-day".

---

**END OF DOCUMENT**