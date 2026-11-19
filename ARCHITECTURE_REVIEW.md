# ARCHITECTURE REVIEW — SOC-AUTOPILOT

## SYSTEM MAP
1. Intake (EVE/Wazuh) → engine/intake_eve.py:intake_wazuh.py → SQLite triage_queue → trust=UNTRUSTED
2. Triage Worker → engine/slm_triage_worker.py → EventEnvelope validation → trust=SANITIZED
3. Correlation/Enrichment → engine/correlation_engine.py, enrichment_scheduler.py → trust=ENRICHED
4. LLM Inference → engine/model_registry.py (ModelRouter) → LOCAL_SOC only in production → trust=BOUNDED
5. Deterministic Policy → engine/deterministic_policy.py → FAIL_CLOSED on telemetry loss → trust=POLICY
6. Quorum Verification → engine/strict_quorum.py (Ed25519) / quorum_verifier.py (legacy) → trust=CRYPTO
7. Writeback → engine/writeback/so_cases.py → authorization gate → trust=PRIVILEGED

## TOP 5 STRUCTURAL RISKS
1. TRUST BOUNDARY: TrustLabels tiering defined (canonical_envelope.py:30-55) but never constructed at intake — fence_payload_for_llm wired (trust_boundary.py:26) yet labels.untrusted_content defaults True with no provenance_verified gate. EVIDENCE: intake_eve.py/intake_wazuh.py never emit TrustLabels; slm_triage_worker.py reads envelope.trust_labels but upstream never sets provenance_verified. WHY STRUCTURAL: Trust boundary enforcement exists at LLM layer but is absent at ingestion layer where untrusted data enters. SHAPE OF FIX: M — add TrustLabels construction at intake with cryptographic provenance verification.

2. DUPLICATE SANITIZATION OWNERSHIP: engine/sanitization_pipeline.py (deprecated, delegates to sanitization_common) vs tools/sanitization_redaction_check.py (Sanitizer class, CLI verification) — both consume SECRET_PATTERNS from engine/sanitization_common.py but implement divergent redaction logic (regex+entropy+quarantine vs pattern-based group redaction). EVIDENCE: sanitization_pipeline.py:1-8 deprecation notice; sanitization_redaction_check.py:18-20 same notice; both call SECRET_PATTERNS. WHY STRUCTURAL: Two implementations, one responsibility (secret redaction); unclear which is canonical for runtime vs verification. SHAPE OF FIX: S — consolidate to single runtime sanitizer in engine/; tools/ becomes thin CLI wrapper.

3. DUPLICATE QUORUM IMPLEMENTATIONS: engine/quorum_verifier.py (set-based, time-window, no crypto) vs engine/strict_quorum.py (Ed25519, 2-of-3, generator independence) — both verify quorum but with different trust models. EVIDENCE: quorum_verifier.py:1-55 (legacy); strict_quorum.py:1-55 (P0 hardened); verify_p0.sh:6 checks both wired. WHY STRUCTURAL: Two quorum verifiers for different contexts (dev vs prod) but no architectural boundary documenting which owns what; dev-worker gate uses evaluate_worker_quorum while SOC uses strict_quorum. SHAPE OF FIX: M — document ownership split or unify behind single interface with mode parameter.

4. DUPLICATE MODEL REGISTRY: engine/model_registry.py (inference routing, ProviderScope, fail-closed) vs orchestrator/model_registry.py (adapter metadata, SHA256 integrity, routing YAML) — both named ModelRegistry but serve disjoint purposes. EVIDENCE: engine/model_registry.py:1-300 (ModelRouter, OpenAICompatibleProvider); orchestrator/model_registry.py:1-250 (ModelRegistryClient, adapter integrity). WHY STRUCTURAL: Name collision obscures that engine routes inference while orchestrator manages adapter deployment artifacts; no shared types. SHAPE OF FIX: S — rename orchestrator.ModelRegistryClient → AdapterRegistry to eliminate ambiguity.

5. FAILURE MODE INCONSISTENCY: Redis (overnight/redis_state.py:44-51) fails OPEN with local fallback; PostgreSQL (enrichment_scheduler.py:271-294) fails CLOSED (RuntimeError); SQLite (quota_ledger.py:138-146) fails CLOSED (QuotaLedgerError); OpenRouter/Gemini (observability.py:360-400) fail OPEN (UNHEALTHY status); Budget Broker (development_budget_broker.py:150-180) fails OPEN (error responses). EVIDENCE: redis_state.py falls back to memory; enrichment_scheduler raises on pg connect; quota_ledger wraps sqlite3.Error; health checks return UNHEALTHY without halting. WHY STRUCTURAL: No unified failure-mode policy — critical dependencies (quota, policy) fail closed correctly, but Redis-backed swarm state silently degrades, and LLM health checks are advisory only. SHAPE OF FIX: L — define failure-mode taxonomy per dependency criticality; enforce via wrapper interfaces.

## STRUCTURAL DECISIONS NEEDED
1. TRUST LABEL CONSTRUCTION | option A: build at intake with HMAC-signed provenance | option B: build at triage with collector attestation | recommended: A
2. QUORUM UNIFICATION | option A: single QuorumVerifier interface with crypto_mode flag | option B: keep dev/prod separate but document boundary in ARCHITECTURE.md | recommended: A
3. MODEL REGISTRY RENAME | option A: engine→InferenceRouter, orchestrator→AdapterRegistry | option B: merge into single registry with dual responsibilities | recommended: A

## ARCHITECTURALLY SOUND — DO NOT CHANGE
1. Canonical EventEnvelope (engine/canonical_envelope.py) with extra="forbid", strict=True, TrustLabels schema — correctly enforces boundary at type level.
2. Deterministic Policy (engine/deterministic_policy.py) with authoritative_trusted_source gate and FAIL_CLOSED on MandatoryTelemetryFailure — correct authority model.
3. Strict Queue Transitions (engine/strict_queue_transitions.py) centralizes all terminal status changes via transition_queue_state — eliminates direct SQL drift.
4. Ed25519 VoteValidator (contracts/worker_identity.py) with replay protection, clock skew bounds, generator independence — cryptographically sound quorum.
5. ModelRouter fail-closed for PRODUCTION_ROLES (engine/model_registry.py:180-195) — correctly rejects cloud scope in production mode.

## UNVERIFIABLE ON THIS HOST
- Redis health checks (engine/observability.py:335, overnight/redis_state.py) — redis module missing
- PostgreSQL connections (engine/enrichment_scheduler.py:271) — psycopg2 missing
- Unix domain socket budget broker (engine/development_budget_broker.py) — AF_UNIX unsupported on Windows
- systemd service units — zero *.service files in repo (confirmed); ARCHITECTURE.md references 4 units not versioned
- fcntl file locking (engine/queue_manager.py, quota_ledger.py) — Unix-only