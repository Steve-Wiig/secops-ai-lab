FIELD REQUIRED
vote.timestamp (float) — quorum_verifier.py:58 reads `vote.timestamp`; declared at worker_identity.py:97

WINDOW
max_age_seconds, default 300s, configurable via QuorumVerifier constructor — quorum_verifier.py:28-30

CURRENT DATA
timestamp populated on all real votes: normalize_worker_vote sets it via _normalize_timestamp (worker_vote_adapter.py:86); sign_vote preserves it (worker_key_registry.py:132); __post_init__ requires numeric (worker_identity.py:110-111)

INSERTION POINT
inside enforce_quorum, after approval-threshold check, before `return True` — strict_quorum.py:49-54

CONTRACT IMPACT
YES — recency failure raises QuorumViolation, same type as existing checks; development_worker_gate.py:182 catch unchanged

VERDICT
SAFE-TO-PORT
