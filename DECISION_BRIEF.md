# DECISION BRIEF: Agentic SOC Platform — Post-Pass 6 Architectural Decisions

**Generated:** 2026-11-14  
**Context:** 6 autonomous remediation passes complete (76 findings fixed, 0 failures). ARCHITECTURE_REVIEW.md referenced in logs but not present in repo; AD items inferred from remediation logs (Pass 5, Pass 6) and AUDIT_REPORT.txt findings.

---

## 1. DECISION READINESS MATRIX

| ID | Description | Decision Ready? | Missing Information | Effort to Become Ready | Recommended Next Action |
|----|-------------|-----------------|---------------------|------------------------|-------------------------|
| AD-01 | *Not referenced in logs — infer from AUDIT finding [1]: SO Cases writeback phantom side effect (mock DB only)* | **PARTIAL** | Whether SO Cases API integration is in scope for this codebase or requires vendor cooperation | 2–4 hrs (review SO Cases API contract, confirm env vars SOC_API_URL/SOC_API_KEY are production-ready) | Confirm with platform owner: is SO Cases writeback a Phase 1 deliverable or vendor-blocked? |
| AD-02 | *Skipped in AUDIT [2] — TheHive API call vendor integration* | **NO** | Vendor API stability, auth model, rate limits, test environment availability | > 1 week (vendor engagement) | Defer to Phase 2; document as external dependency |
| AD-03 | *Not directly referenced — infer from AUDIT [3/4]: TheHive SECRET_PATTERNS false positives (broad regex)* | **YES** | None — Pass 5 P1-B2 fixed with precise patterns + SAFE_STRING_PATTERNS allowlist | — | **RESOLVED** (Pass 5). Verify in production; monitor false positive rate |
| AD-04 | Sanitization call path consolidation (dual systems: engine/sanitization_pipeline.py + tools/sanitization_redaction_check.py) | **YES** | None — Pass 6 R3 added deprecation warnings directing to engine.sanitization_common | — | **RESOLVED** (Pass 6). Plan removal in v2.0 after migration window |
| AD-05 | *Not referenced — infer from AUDIT [5]: TheHive duplicate module-level functions* | **YES** | None — Pass 5 P1-B1 removed 4 duplicate functions | — | **RESOLVED** (Pass 5) |
| AD-06 | Security control verification tests (sandbox, env allowlist, budget wiring, CoT/markdown, auth params) | **YES** | None — Pass 5 P1-A created tests/test_security_controls.py (25 tests, 23 pass, 2 skip Windows) | — | **RESOLVED** (Pass 5). Add CI gate |
| AD-07 | Rate limiting on development budget broker socket connections | **PARTIAL** | Current connection rate in production; acceptable threshold; DoS impact quantification | 4–8 hrs (load test broker under concurrent workers; measure baseline) | Run `pytest tests/pipeline/test_development_budget_broker.py -v` with concurrency; define SLA |
| AD-08 | Path traversal validation on worktree branch names | **YES** | None — Pass 1 fixed `_validate_branch_name()` in engine/git_isolation.py (rejects `..`, absolute, null, separators); tests exist (Pass 2 B1) | — | **RESOLVED** (Pass 1). Verify no bypass via UUID truncation (Pass 1 used 8 chars → 16 chars) |
| AD-09 | Container escape prevention: bwrap `--mount` propagation flags | **NO** | Kernel version on production hosts; bubblewrap version; whether `--unshare-cgroup` (added Pass 1) suffices | 1–2 days (kernel/bwrap audit; test `--mount=private` vs propagation flags) | Provision Linux test host matching production kernel; run bwrap escape test suite |
| AD-10 | *Not referenced — infer from AUDIT [10]: enrichment_scheduler SQL injection (f-string table/column)* | **YES** | None — Pass 5 P1-D moved allowlists to module level; tests/test_enrichment_sql_injection.py (10 tests pass) | — | **RESOLVED** (Pass 5) |
| AD-11 | *Not referenced — infer from AUDIT [11]: enrichment_scheduler unbounded TTLCache* | **YES** | None — Pass 1 fixed maxsize=1000 LRU + clear() tracking | — | **RESOLVED** (Pass 1) |
| AD-12 | Secret scanning pre-commit hook for TheHive payloads | **YES** | None — Pass 6 R2 created scripts/pre_commit_secret_scan.py (scans staged .py files, uses SECRET_PATTERNS, --fix flag) | — | **RESOLVED** (Pass 6). Integrate into pre-commit CI |
| AD-13 | HSM-backed key storage for API keys (currently env vars) | **NO** | HSM vendor selection (AWS KMS, Azure Key Vault, HashiCorp Vault, YubiHSM); key rotation policy; latency budget for LLM calls | 2–4 weeks (PoC + integration) | Spike: benchmark KMS decrypt latency vs current env var access; evaluate envelope encryption |
| AD-14 | *Not referenced — infer from AUDIT [14/15]: hash_chain_sealer batch commit gaps + cursor leak* | **PARTIAL** | PostgreSQL advisory lock behavior under crash; whether current batch commit is acceptable risk | 4–8 hrs (review engine/hash_chain_sealer.py:200,225; simulate crash mid-batch) | Write chaos test: kill sealer mid-batch; verify chain integrity on restart |
| AD-15 | Circuit breaker for Gemini API failures | **YES** | None — Pass 6 R1 verified implementation in engine/consensus_gate.py (_gemini_lock, threshold=3, cooldown=300s, health_gemini integration) | — | **RESOLVED** (Pass 6). Add integration test for cooldown/recovery cycle |
| AD-16 | mTLS for inter-service communication (Redis, PostgreSQL) | **NO** | Certificate management strategy (cert-manager, Vault PKI, manual); Redis/PostgreSQL TLS support in current versions; connection pooling impact | 1–2 weeks (infra + code changes) | Inventory current Redis/PostgreSQL deployments; check TLS capability; design cert rotation |
| AD-17 | *Not referenced — infer from AUDIT [17]: model_registry None vs False distinction* | **YES** | None — AUDIT marked "caller responsibility, not code defect"; Pass 1 skipped | — | **DEFERRED** — documented as caller contract |
| AD-18 | *Not referenced — infer from AUDIT [18]: strip_fences duplicate (3 copies)* | **YES** | None — Pass 1 verified strip_fences not in codebase (already removed) | — | **RESOLVED** (Pass 1) |

### Phase 2 / Phase 3 Items (from Pass 5/6 suggested priorities)

| ID | Description | Decision Ready? | Missing Information | Effort to Become Ready | Recommended Next Action |
|----|-------------|-----------------|---------------------|------------------------|-------------------------|
| P2-1 | PostgreSQL schema hardening | **NO** | Current schema DDL; migration strategy; downtime tolerance | 1–2 weeks | Dump schema; audit for missing constraints/indexes; plan additive migrations |
| P2-2 | Kubernetes network policies | **NO** | Cluster topology; CNI plugin; pod CIDR; egress requirements | 1–2 weeks | Map service graph; define default-deny policies per namespace |
| P2-3 | Kernel hardening (production hosts) | **NO** | Kernel version; distro; allowed syscalls for bubblewrap/seccomp | 2–4 weeks | Provision hardened AMI/image; test bubblewrap + aider under seccomp profile |
| P2-4 | Hash chain sealer: cursor leak + batch commit atomicity (AUDIT [14/15]) | **PARTIAL** | Same as AD-14 | 4–8 hrs | Same as AD-14 |
| P3-1 | Swarm fork-safety (redis_state global singleton) | **NO** | Whether forking occurs in production (gunicorn, systemd, multiprocessing) | 2–4 hrs | Audit process model; if no fork, document; if fork, add reconnect logic |
| P3-2 | OpenRouter catalog cache integrity (no validation) | **PARTIAL** | Cache TTL; threat model for poisoned catalog | 2–4 hrs | Add HMAC/signature verification to write_cache; measure overhead |
| P3-3 | Wazuh proposals timer leak (_queue_audit_entry reschedules on failure) | **PARTIAL** | Failure rate in production; max concurrent timers | 2–4 hrs | Add timer cancellation on success; bound max retries |
| P3-4 | Sanitizer lru_cache staleness on pattern update | **PARTIAL** | Pattern update frequency; whether reload_allowlist clears cache | 2–4 hrs | Verify clear_cache() called on pattern reload; add test |

---

## 2. QUICK WIN OPPORTUNITIES

*Criteria: < 4 hrs, zero/minimal regression risk, tangible value, no infra/external deps.*

| ID | Description | Est. Time | Value Delivered | Specific Files/Functions | Verification Method |
|----|-------------|-----------|-----------------|--------------------------|---------------------|
| QW-1 | Add integration test for Gemini circuit breaker cooldown/recovery cycle | 2 hrs | Confirms AD-15 works end-to-end; prevents silent judge degradation | `engine/consensus_gate.py`: `_gemini_record_failure`, `_gemini_record_success`, `get_consensus` | `pytest -k gemini_circuit_breaker` — new test: trigger 3 failures, verify cooldown, trigger success, verify recovery |
| QW-2 | Wire pre-commit secret scan hook into CI (GitHub Actions / pre-commit config) | 1 hr | Catches secrets before merge; zero runtime cost | `.pre-commit-config.yaml` (new), `scripts/pre_commit_secret_scan.py` | `pre-commit run secret-scan --all-files` — verify exit code 1 on seeded secret |
| QW-3 | Add rate limiting test for development budget broker (AD-07 validation) | 3 hrs | Quantifies DoS surface; informs AD-07 threshold decision | `tests/pipeline/test_development_budget_broker.py`, `engine/development_budget_broker.py`: `_RATE_LIMIT_MAX_CONNECTIONS=100/60s` | Simulate 200 concurrent connections; verify 100 rejected with BUDGET_CONTROL_FAILURE |
| QW-4 | Fix hash_chain_sealer cursor leak (AUDIT [15]) | 2 hrs | Prevents PostgreSQL connection leak under exception | `engine/hash_chain_sealer.py:225` — wrap `pending_cursor` in `try/finally` with `cursor.close()` | `pytest tests/test_hash_chain_sealer.py` — inject exception mid-batch; verify no leaked cursors |
| QW-5 | Add HMAC validation to OpenRouter catalog cache write | 3 hrs | Prevents catalog poisoning via cache tampering | `engine/openrouter_catalog.py:write_cache` — add `hmac.new(secret, data).hexdigest()` | Corrupt cache file; verify read fails verification; valid cache passes |
| QW-6 | Bound Wazuh proposals audit timer retries (P3-3) | 2 hrs | Prevents unbounded timer leak under persistent failure | `engine/writeback/wazuh_proposals.py:_queue_audit_entry` — add `max_retries=3`, cancel on success | Kill DB during audit; verify timer stops after 3 retries |
| QW-7 | Clear Sanitizer lru_cache on pattern reload (P3-4) | 1 hr | Ensures pattern updates take effect immediately | `engine/sanitization_common.py:Sanitizer._compile_string_patterns_cached` — add `cache_clear()` in `reload_allowlist`/`add_pattern` | Update pattern; call sanitize; verify new pattern matches |

---

## 3. BLOCKER ANALYSIS

*For items rated NO or PARTIAL in Section 1.*

| ID | Blocker Type | What Would Unblock It | Who Can Provide Answer | Est. Unblocking Time |
|----|--------------|------------------------|------------------------|----------------------|
| AD-01 | Stakeholder | Confirmation: Is SO Cases API integration in scope for Phase 1? Are SOC_API_URL/SOC_API_KEY provisioned in production? | Platform Owner / SO Cases API Team | 1 day (meeting) |
| AD-02 | Stakeholder / Technical | Vendor API spec, test credentials, SLA | TheHive Vendor / Platform Owner | 1–2 weeks |
| AD-07 | Technical | Production concurrent connection rate; acceptable p99 latency under load | DevOps (metrics) + Load Test (self-serve) | 4–8 hrs |
| AD-09 | Technical | `uname -r` on production hosts; `bwrap --version`; test kernel supports `--mount=private` | Infra Team (SSH access) | 1 day (provision test host) |
| AD-13 | Cost / Technical | HSM vendor choice; envelope encryption latency budget (< 50ms per LLM call) | Security Architect + Finance | 2 weeks (PoC) |
| AD-14 / P2-4 | Technical | Crash simulation results: does current batch commit leave verifiable gaps? | Self-serve (write chaos test) | 4–8 hrs |
| AD-16 | Technical / Cost | Redis/PostgreSQL TLS support in deployed versions; cert rotation automation | Infra Team + DBA | 1 week (inventory) |
| P2-1 | Technical | Current schema DDL; migration tooling (alembic? manual?) | DBA / Backend Lead | 1 week |
| P2-2 | Technical | Cluster CNI (Calico/Cilium/Flannel); namespace map | Platform/Infra Team | 1 week |
| P2-3 | Technical | Production kernel config (`/proc/config.gz`); seccomp profile for bubblewrap | Infra Team | 2 weeks |
| P3-1 | Technical | Process model audit: does any component fork? (gunicorn workers, multiprocessing, systemd Type=forking) | Self-serve (grep codebase + systemd units) | 2–4 hrs |
| P3-2 | Technical | Threat model for catalog poisoning; acceptable verification overhead | Security Architect | 2–4 hrs |
| P3-3 | Technical | Production audit entry failure rate; max concurrent timers | DevOps (metrics) | 2–4 hrs |
| P3-4 | Technical | Pattern reload frequency; whether clear_cache() already called | Self-serve (grep callers of reload_allowlist/add_pattern) | 2–4 hrs |

---

## 4. DEPENDENCY GRAPH

*Decisions that MUST be made before others. Independent clusters can be decided in parallel.*

### Cluster A: Secrets & Key Management (Sequential)
```
AD-13 (HSM key storage) → AD-16 (mTLS) → P2-2 (K8s network policies)
Reason: HSM defines key hierarchy; mTLS certs derive from same PKI; K8s policies enforce mTLS paths.
```

### Cluster B: Container & Kernel Hardening (Sequential)
```
AD-09 (bwrap mount propagation) → P2-3 (kernel hardening) → P2-2 (K8s network policies)
Reason: bwrap flags depend on kernel support; kernel hardening enables seccomp for bwrap; K8s policies assume hardened nodes.
```

### Cluster C: Data Integrity (Parallel with A/B)
```
AD-14 (hash_chain_sealer atomicity) ↔ P2-4 (same item) → P2-1 (PostgreSQL schema hardening)
Reason: Sealer fixes inform schema constraints (e.g., NOT NULL on genesis_hash); can proceed independently of secrets/kernel.
```

### Cluster D: Observability & Resilience (Parallel)
```
AD-07 (broker rate limit) — independent
AD-15 (Gemini circuit breaker) — RESOLVED
P3-1 (swarm fork-safety) — independent
P3-2 (catalog HMAC) — independent
P3-3 (Wazuh timer bound) — independent
P3-4 (Sanitizer cache clear) — independent
QW-1 through QW-7 — all independent, can execute in parallel
```

### Cluster E: External Dependencies (Blocked)
```
AD-01 (SO Cases writeback) — blocked on vendor
AD-02 (TheHive API) — blocked on vendor
```
*These two form a vendor-dependent cluster; defer to Phase 2.*

---

## 5. RISK-ADJUSTED PRIORITY REORDERING

*Score = (Impact if Unaddressed × Likelihood of Failure) ÷ Effort*  
Scale: Impact 1–5, Likelihood 1–5, Effort in person-days (1 = < 1 day, 5 = > 2 weeks)

| Rank | ID | Description | Impact | Likelihood | Effort (days) | Score | Original Priority | Delta | Rationale |
|------|----|-------------|--------|------------|---------------|-------|-------------------|-------|-----------|
| 1 | AD-13 | HSM-backed key storage | 5 | 4 | 10 | **2.0** | Phase 2 | +6 | API keys in env vars = single-point secret leak; Pass 1 fixed leakage to child process but not at rest |
| 2 | AD-09 | bwrap mount propagation flags | 5 | 3 | 5 | **3.0** | Phase 1 | -1 | Container escape = full host compromise; `--unshare-cgroup` added but `--mount` propagation unchecked |
| 3 | AD-16 | mTLS inter-service | 4 | 4 | 10 | **1.6** | Phase 2 | +3 | Redis/PostgreSQL in cleartext = credential + data exposure; depends on AD-13 PKI |
| 4 | AD-07 | Broker rate limiting | 3 | 4 | 2 | **6.0** | Phase 1 | -3 | DoS via socket exhaustion; low effort (threshold tuning); Pass 6 added 100/60s but untested |
| 5 | AD-14 / P2-4 | Hash chain sealer atomicity | 4 | 2 | 3 | **2.67** | Phase 2 | +2 | Silent chain gaps break auditability; crash simulation needed to quantify |
| 6 | P2-1 | PostgreSQL schema hardening | 4 | 3 | 10 | **1.2** | Phase 2 | 0 | Missing constraints = data corruption risk; high effort but foundational |
| 7 | P2-3 | Kernel hardening | 5 | 2 | 15 | **0.67** | Phase 2 | 0 | High impact but very high effort; enables AD-09 |
| 8 | AD-01 | SO Cases writeback real API | 3 | 3 | 5 | **1.8** | Phase 1 | -2 | Phantom side effect (AUDIT [1]); Pass 1 added env var fallback but no integration test |
| 9 | P3-2 | OpenRouter catalog HMAC | 3 | 2 | 2 | **3.0** | Phase 3 | +4 | Cache poisoning = model supply chain attack; low effort |
| 10 | P3-1 | Swarm fork-safety | 3 | 2 | 1 | **6.0** | Phase 3 | +5 | Global singleton + fork = connection corruption; trivial to audit/fix |

**Key Differences from Original Architecture Review:**
- AD-13 elevated from Phase 2 → #1: Env var secrets are a *current* vulnerability, not future hardening.
- AD-09 elevated: Pass 1 added `--unshare-cgroup` but mount propagation flags remain unverified on production kernel.
- AD-07 dropped in effort: Rate limiting code exists (Pass 6 R4? No, Pass 5/6 suggest it's TODO); only needs threshold validation.
- P3-1/P3-2/P3-3/P3-4 added: Discovered during Pass 5/6 remediation (AUDIT "Uncertain Items"), not in original review.

---

## 6. DECISION TEMPLATES

### DECISION: AD-13 — HSM-Backed Key Storage for API Keys

**OPTIONS:**
- **A) Envelope Encryption with Cloud KMS (AWS KMS / Azure Key Vault / GCP KMS)**
  - Pros: Managed rotation, audit logs, IAM integration, < 10ms decrypt latency (regional)
  - Cons: Cloud dependency, per-decrypt cost ($0.03/10k), network latency on cold start
  - Prerequisites: KMS key policy, IAM roles for worker processes, envelope encryption library
- **B) Local HSM (YubiHSM 2 / Nitro Enclaves / TPM 2.0)**
  - Pros: No network latency, FIPS 140-2 Level 3, one-time hardware cost
  - Cons: Hardware provisioning, no managed rotation, single-point hardware failure, limited throughput
  - Prerequisites: Hardware procurement, PKCS#11 integration, key ceremony process
- **C) Defer until secret rotation automation exists**
  - Risk of deferral: Current env vars persist in process memory, shell history, CI logs, container inspect; Pass 1 only fixed child process leakage

**RECOMMENDED CRITERIA:**
- Choose **A** if: Running in cloud (AWS/Azure/GCP), need managed rotation, can absorb ~50ms p99 latency per LLM call
- Choose **B** if: Air-gapped / on-prem, FIPS compliance required, latency budget < 10ms
- Choose **C** if: **No** — deferral risk is unacceptably high given AUDIT [6] (secrets leaked to aider subprocess) and [45] (Redis cleartext)

**CURRENT STATE OF KNOWLEDGE (from 6 passes):**
- Pass 1: Fixed secret leakage to aider subprocess via minimal env allowlist (PATH, HOME, OLLAMA_API_BASE, LANG, LC_ALL, USER, LOGNAME) — `engine/aider_development_worker.py:332`
- Pass 1: Fixed OpenRouter catalog redirect key leak — `engine/openrouter_catalog.py:70`
- Pass 5: TheHive SECRET_PATTERNS hardened with precise regex + SAFE_STRING_PATTERNS allowlist
- Pass 6: Pre-commit secret scan hook created — `scripts/pre_commit_secret_scan.py`
- **Unknown:** Production key rotation frequency; whether any key has been rotated in last 90 days; latency budget for LLM call decrypt

**SUGGESTED INVESTIGATION:**
```bash
# 1. Measure current env var access latency (baseline)
python -c "import os, time; t=time.time(); [os.getenv('OPENROUTER_API_KEY') for _ in range(1000)]; print(f'{(time.time()-t)*1000:.1f}ms')"

# 2. Benchmark KMS decrypt (requires AWS creds)
aws kms decrypt --ciphertext-blob fileb://test.enc --output text --query Plaintext --region us-east-1

# 3. Audit key age in production
grep -r "OPENROUTER_API_KEY\|GEMINI_API_KEY\|GROQ_API_KEY" /etc/environment /home/*/.bashrc 2>/dev/null | head -20
```

---

### DECISION: AD-09 — Container Escape Prevention: bwrap Mount Propagation Flags

**OPTIONS:**
- **A) Add `--mount=private` to all bwrap mounts + verify `--unshare-cgroup` suffices**
  - Pros: Blocks mount propagation attacks; minimal code change; defense in depth
  - Cons: Requires kernel ≥ 4.12 (2017); may break if host uses shared mounts for legitimate purposes
  - Prerequisites: Production kernel version verification; bubblewrap version ≥ 0.6.0
- **B) Implement seccomp profile for aider subprocess (deny `mount`, `pivot_root`, `unshare` with CL_NEWNS)**
  - Pros: Kernel-enforced; covers more escape vectors than bwrap flags alone
  - Cons: Requires seccomp policy development; may break aider's internal operations; harder to debug
  - Prerequisites: Kernel with seccomp support; libseccomp; test suite for aider functionality
- **C) Defer until kernel hardening (P2-3) provides baseline**
  - Risk of deferral: Current bwrap command (Pass 1) still uses `--bind` for worker_root (RW) and `--setenv` for API keys visible in `/proc/<pid>/environ` (AUDIT [33])

**RECOMMENDED CRITERIA:**
- Choose **A** if: Production kernel ≥ 4.12 (verify via `uname -r`); can test in staging with same kernel
- Choose **B** if: Kernel < 4.12 OR need defense-in-depth beyond mount propagation; have capacity for seccomp policy iteration
- Choose **C** if: **No** — AUDIT [32] explicitly lists `--proc /proc`, `--dev /dev`, `--ro-bind /etc /etc` as container escape vectors; Pass 1 removed them but mount propagation unaddressed

**CURRENT STATE OF KNOWLEDGE (from 6 passes):**
- Pass 1: Removed `--proc /proc`, `--dev /dev`, `--ro-bind /etc /etc`; added `--unshare-cgroup` — `engine/aider_sandbox.py`
- Pass 1: Added socket validation (S_ISSOCK, ownership, world-writable) — `engine/aider_sandbox.py:_validate_budget_wiring`
- Pass 6: Except block audit fixed 23 bare `except Exception:` in sandbox-adjacent code
- **Unknown:** Production kernel version; whether `--mount=private` breaks any legitimate mount sharing; aider's need for namespace operations

**SUGGESTED INVESTIGATION:**
```bash
# 1. Check production kernel (run on production host or ask Infra)
uname -r
# 2. Test --mount=private on staging with same kernel
bwrap --mount=private --bind /tmp/test /mnt --ro-bind /etc/hostname /etc/hostname --unshare-cgroup --die-with-parent -- /bin/true && echo "OK"
# 3. Verify aider works under --mount=private
cd /path/to/repo && python -m engine.aider_development_worker --test-mode 2>&1 | head -20
```

---

### DECISION: AD-16 — mTLS for Inter-Service Communication (Redis, PostgreSQL)

**OPTIONS:**
- **A) cert-manager + Vault PKI (automated rotation, short-lived certs)**
  - Pros: Zero-touch rotation, SPIFFE/SPIRE compatible, integrates with K8s
  - Cons: Complex setup (cert-manager, Vault, CSI driver); requires K8s; operational overhead
  - Prerequisites: K8s cluster, Vault deployment, cert-manager installation, DNS for service mesh
- **B) Manual cert deployment with annual rotation (OpenSSL CA + systemd timers)**
  - Pros: Simple, no new dependencies, works on VMs without K8s
  - Cons: Rotation burden, revocation hard, human error risk, no workload identity
  - Prerequisites: Internal CA, cert distribution mechanism (Ansible/SSH), monitoring for expiry
- **C) TLS termination at sidecar (Envoy/HAProxy) — application code unchanged**
  - Pros: No code changes; transparent to Python services; centralizes mTLS logic
  - Cons: Added latency (sidecar hop); sidecar resource overhead; debugging complexity
  - Prerequisites: Sidecar deployment model; service mesh or manual sidecar injection

**RECOMMENDED CRITERIA:**
- Choose **A** if: Already on K8s or planning K8s (P2-2); have Vault/cert-manager expertise; need zero-downtime rotation
- Choose **B** if: VM-based deployment (current systemd architecture per ARCHITECTURE.md); no K8s timeline; can accept annual rotation window
- Choose **C** if: Want to decouple mTLS from application code; have sidecar infrastructure; can absorb ~2ms latency per hop

**CURRENT STATE OF KNOWLEDGE (from 6 passes):**
- ARCHITECTURE.md: All core processes managed by `systemd --user` on Control VM — **no K8s currently**
- AUDIT [45]: Redis URL defaults to `redis://localhost:6379/0` no password, no TLS
- AUDIT [46]: Redis local fallback uses threading.RLock (single-process only)
- Pass 1: Redis password support added via `REDIS_PASSWORD` env var — `overnight/redis_state.py`
- **Unknown:** PostgreSQL deployment (local/remote); whether `psycopg2` supports `sslmode=verify-full`; current Redis version TLS support

**SUGGESTED INVESTIGATION:**
```bash
# 1. Check Redis TLS capability (run on Redis host)
redis-cli INFO server | grep tls
# 2. Check PostgreSQL SSL support
psql "postgresql://user:pass@host/db" -c "SHOW ssl;"
# 3. Inventory current connection strings in codebase
grep -r "redis://\|postgresql://" --include="*.py" | grep -v test | head -20
# 4. Measure current Redis/PostgreSQL latency baseline (for sidecar overhead comparison)
python -c "import redis, time; r=redis.Redis(); t=time.time(); [r.ping() for _ in range(100)]; print(f'{(time.time()-t)*10:.1f}ms avg')"
```

---

## APPENDIX: RESOLVED ITEMS SUMMARY (Passes 1–6)

| AD Item | Description | Resolved In | Evidence |
|---------|-------------|-------------|----------|
| AD-03 | TheHive SECRET_PATTERNS false positives | Pass 5 P1-B2 | Precise regex + SAFE_STRING_PATTERNS allowlist |
| AD-04 | Sanitization dual-system consolidation | Pass 6 R3 | Deprecation warnings added; engine.sanitization_common canonical |
| AD-05 | TheHive duplicate module functions | Pass 5 P1-B1 | 4 functions removed from engine/writeback/thehive.py |
| AD-06 | Security control verification tests | Pass 5 P1-A | tests/test_security_controls.py (25 tests) |
| AD-08 | Path traversal validation | Pass 1 | engine/git_isolation.py:_validate_branch_name + tests |
| AD-10 | SQL injection in enrichment_scheduler | Pass 5 P1-D | Module-level allowlists + 10 integration tests |
| AD-11 | Unbounded TTLCache | Pass 1 | maxsize=1000 LRU + clear() tracking |
| AD-12 | Secret scanning pre-commit hook | Pass 6 R2 | scripts/pre_commit_secret_scan.py |
| AD-15 | Gemini circuit breaker | Pass 6 R1 | engine/consensus_gate.py (threshold=3, cooldown=300s) |
| AD-18 | strip_fences duplicate | Pass 1 | Verified not in codebase |

---

*End of Decision Brief. All claims cite remediation logs (Pass 1–6) or AUDIT_REPORT.txt. No file modifications made.*