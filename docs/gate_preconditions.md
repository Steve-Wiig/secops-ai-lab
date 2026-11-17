# Gate Preconditions

## engine/trust_boundary.py:37 — enforce_trust_boundary

REQUIRES: TrustLabels object with `untrusted_content` field (pydantic model, default=True). If True, fences payload via fence_payload_for_llm; else json.dumps.
CURRENT DATA: slm_triage_worker.py:242 calls fence_payload_for_llm(payload_dict) directly — no TrustLabels constructed or passed. EventEnvelope carries TrustLabels (canonical_envelope.py:30) but worker does not extract them for this call.
VERDICT: WOULD-BREAK (TrustLabels missing at call site; payload reaches fence unconditionally, bypassing labels)
EVIDENCE: slm_triage_worker.py:242; canonical_envelope.py:30 TrustLabels definition

## orchestrator/model_registry.py:212 — verify_integrity

REQUIRES: adapter_data dict with 'sha256' key (populated by get_adapter() from model_registry.adapter_sha256 column) + file_path to adapter binary.
CURRENT DATA: get_adapter() at model_registry.py:194-205 SELECTs adapter_sha256 and returns it as 'sha256' key. No Python INSERT path found populating adapter_sha256 (source of truth unclear — likely external migration/seed).
VERDICT: SAFE-TO-WIRE (get_adapter already populates the sha256 field correctly; wiring is data-complete IF DB column is populated upstream)
EVIDENCE: model_registry.py:194 SELECT adapter_sha256; :205 returns 'sha256' key

## engine/quorum_verifier.py:24 — verify_quorum

REQUIRES: Set[WorkerVote] + min_votes int. Checks: non-empty, count >= min_votes, same candidate, unique workers, recency (within max_age_seconds).
ADDITIONAL vs enforce_quorum: recency check (timestamp age) and configurable min_votes. enforce_quorum hardcodes exactly 3 votes, requires Ed25519 signatures, no self-voting, 2/3 approval — but does NOT check vote recency.
VERDICT: ADDITIONAL-COVERAGE (only extra is vote recency; quorum is already enforced by enforce_quorum at development_worker_gate.py:182)
EVIDENCE: quorum_verifier.py:54-59 _all_votes_recent; strict_quorum.py has no recency check
