# Verification Gate Findings

## AST Swallow Scan

Total: 44 pass-only except handlers. UNJUSTIFIED: 44 | JUSTIFIED-CANDIDATE: 0

Per-file (top 10):
| File | Count |
|------|-------|
| overnight/llm_client.py | 6 |
| tools/vector_partition_index_check.py | 5 |
| engine/aider_development_worker.py | 3 |
| engine/development_budget_broker.py | 3 |
| overnight/openrouter_quota.py | 3 |
| scripts/pre_commit_secret_scan.py | 3 |
| overnight/self_improver.py | 2 |
| tools/diagnostics/analyze_escalations_readonly_v2.py | 2 |
| tools/web_ui/server.py | 2 |
| engine/ioc_extractor.py | 1 |

## Claim Checks

PASS14 --check-claims: 0 claimed paths (different log format)
PASS14 --cross-check: 0 no-op claims (log does not claim no-op)
PASS7 --check-claims: 16 claimed, 16 PRESENT, 0 MISSING
PASS7 --cross-check: 11 FALSE-NO-OP (scripts/pre_commit_secret_scan.py, engine/sanitization_common.py, engine/hash_chain_sealer.py, engine/writeback/wazuh_proposals.py, tests/test_*.py — git shows changes despite "no changes needed" claims)

## Acceptance Test

Total: 44 (approx 39, range 35-45) PASS
overnight/llm_client.py: 6 (>=6) PASS
engine/development_budget_broker.py: 3 (>=3) PASS
overnight/openrouter_quota.py: 3 (>=2) PASS
ALL ACCEPTANCE CRITERIA MET