# Unwired Controls Verdict

| FUNCTION | VERDICT | EVIDENCE | ACTION |
|---|---|---|---|
| engine/trust_boundary.py:37 — enforce_trust_boundary | UNWIRED-GATE | Zero callers; fence_payload_for_llm wired separately | Wire at slm_triage_worker.py:242 |
| engine/quorum_verifier.py:24 — verify_quorum | UNWIRED-GATE | Zero callers; strict_quorum.enforce_quorum differs (Ed25519, raises) | Wire at development_worker_gate.py |
| orchestrator/model_registry.py:212 — verify_integrity | UNWIRED-GATE | Zero callers; pi_consumer._verify_patch_integrity differs (HMAC) | Wire at model_registry get_adapter path |
| || engine/writeback/authorization.py — issue_writeback_authorization | STALE_ENTRY | Function does not exist in codebase. File contains create_authorization (line 47) and parse_writeback_authorization (line 73). Actual alias is WritebackAuthorization = Authorization (line 114). Remove from dead-code inventory. | Remove from inventory | | DUPLICATE | Pass-through alias to create_authorization (wired at soc_pipeline.py:93) | Delete, twin is create_authorization |
| engine/consensus_gate.py:157 — health_gemini | UNWIRED-GATE | Zero callers; run_all_health_checks() omits Gemini | Wire at observability.py:512 run_all_health_checks |

- enforce_trust_boundary: no — TrustLabels gating not enforced anywhere (fence_payload_for_llm wired at slm_triage_worker.py:242 without TrustLabels check)
- verify_quorum: no — enforce_quorum uses Ed25519 signatures and raises; no bool-based quorum gate exists
- verify_integrity: no — _verify_patch_integrity does HMAC on patches, not adapter SHA256; no adapter integrity gate exists
- health_gemini: no — run_all_health_checks() at observability.py:512 omits Gemini; no other Gemini health check exists
