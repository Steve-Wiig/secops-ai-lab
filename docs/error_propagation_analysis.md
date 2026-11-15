# Error Propagation Path Analysis (Track B4)

**Generated:** 2026-11-15  
**Error Classes in Hierarchy:** 29  
**Total Raise Sites:** 74  
**Total Exception Handlers Audited:** 18  

---

## 1. High-Risk Paths Audit: Writeback, Consensus Gate, Worker Dispatch

| Subsystem | Error Class Caught | Handler Location | Handling Behavior | Recommendation |
|---|---|---|---|---|
| `engine` | `QuorumViolation` | `engine/development_worker_gate.py:178` | SILENTLY SWALLOWED -> returns expression | CRITICAL: add logger.exception() before handling |
| `writeback` | `ProposalError` | `engine/writeback/wazuh_proposals.py:847` | SILENTLY SWALLOWED | CRITICAL: add logger.exception() before handling |

---

## 2. All Catch Sites Inventory

| Caught Error Class | Handler Location | Handling Behavior | Assessment |
|---|---|---|---|
| `TransitionError` | `engine/development_orchestrator.py:178` | SILENTLY SWALLOWED -> returns expression | Risk (Check Logging) |
| `TransitionError` | `engine/development_orchestrator.py:155` | SILENTLY SWALLOWED | Risk (Check Logging) |
| `QuorumViolation` | `engine/development_worker_gate.py:178` | SILENTLY SWALLOWED -> returns expression | Risk (Check Logging) |
| `LocalInferenceUnavailableError` | `engine/inference_service.py:91` | re-raised | Safe (Logged / Re-raised) |
| `IntakeError` | `engine/intake_wazuh.py:387` | logged, handled | Safe (Logged / Re-raised) |
| `StateTransitionViolation` | `engine/queue_manager.py:499` | logged, handled | Safe (Logged / Re-raised) |
| `StateTransitionViolation` | `engine/queue_manager.py:453` | logged, handled | Safe (Logged / Re-raised) |
| `StateTransitionViolation` | `engine/queue_manager.py:477` | logged, handled | Safe (Logged / Re-raised) |
| `ValidationError` | `engine/sigma_parser.py:56` | SILENTLY SWALLOWED | Risk (Check Logging) |
| `StateTransitionViolation` | `engine/slm_triage_worker.py:309` | logged, handled | Safe (Logged / Re-raised) |
| `StateTransitionViolation` | `engine/slm_triage_worker.py:317` | logged, handled | Safe (Logged / Re-raised) |
| `StateTransitionViolation` | `engine/slm_triage_worker.py:325` | logged, handled | Safe (Logged / Re-raised) |
| `MandatoryTelemetryFailure` | `engine/soc_pipeline.py:131` | logged, handled | Safe (Logged / Re-raised) |
| `WritebackFailure, WritebackAuthorizationError` | `engine/soc_pipeline.py:114` | logged, handled | Safe (Logged / Re-raised) |
| `ProposalError` | `engine/writeback/wazuh_proposals.py:847` | SILENTLY SWALLOWED | Risk (Check Logging) |
| `ParseError` | `tools/dynamic_vram_budget_check.py:128` | SILENTLY SWALLOWED | Risk (Check Logging) |
| `CIMissingError` | `tools/sanitization_field_policy_check.py:278` | SILENTLY SWALLOWED -> returns expression | Risk (Check Logging) |
| `ValidationError` | `tools/vector_partition_index_check.py:467` | SILENTLY SWALLOWED -> returns expression | Risk (Check Logging) |

---

## 3. Raise Sites Inventory by Error Class

| Error Class | Total Raise Sites | Sample Locations |
|---|---|---|
| `AdapterNotFoundError` | 2 | `orchestrator/model_registry.py:181`<br>`orchestrator/model_registry.py:200` |
| `ApprovalValidationError` | 3 | `engine/quota_ledger.py:267`<br>`engine/quota_ledger.py:272`<br>`engine/quota_ledger.py:275` |
| `CIMissingError` | 1 | `tools/sanitization_field_policy_check.py:245` |
| `DatabaseError` | 4 | `engine/intake_wazuh.py:375`<br>`orchestrator/context_stitcher.py:224`<br>`orchestrator/model_registry.py:125`<br>`orchestrator/model_registry.py:210` |
| `InvalidStatusError` | 1 | `orchestrator/model_registry.py:203` |
| `LocalInferenceUnavailableError` | 2 | `engine/model_registry.py:235`<br>`engine/model_registry.py:245` |
| `MandatoryTelemetryFailure` | 3 | `engine/audit_telemetry.py:26`<br>`engine/audit_telemetry.py:32`<br>`engine/audit_telemetry.py:48` |
| `ParseError` | 1 | `engine/intake_wazuh.py:263` |
| `ProposalApprovalError` | 5 | `engine/writeback/wazuh_proposals.py:420`<br>`engine/writeback/wazuh_proposals.py:433`<br>`engine/writeback/wazuh_proposals.py:435`<br>`engine/writeback/wazuh_proposals.py:471`<br>`engine/writeback/wazuh_proposals.py:473` |
| `ProposalRejectedError` | 1 | `engine/writeback/wazuh_proposals.py:386` |
| `ProposalStorageError` | 5 | `engine/writeback/wazuh_proposals.py:328`<br>`engine/writeback/wazuh_proposals.py:404`<br>`engine/writeback/wazuh_proposals.py:446`<br>`engine/writeback/wazuh_proposals.py:484`<br>`engine/writeback/wazuh_proposals.py:634` |
| `ProposalSuccess` | 3 | `engine/writeback/wazuh_proposals.py:796`<br>`engine/writeback/wazuh_proposals.py:801`<br>`engine/writeback/wazuh_proposals.py:806` |
| `QuorumViolation` | 7 | `engine/strict_quorum.py:27`<br>`engine/strict_quorum.py:32`<br>`engine/strict_quorum.py:36`<br>`engine/strict_quorum.py:66`<br>`engine/strict_quorum.py:46`<br>*... (7 total)* |
| `QuotaAdapterNotFoundError` | 1 | `engine/quota_ledger.py:323` |
| `QuotaLedgerError` | 6 | `engine/quota_ledger.py:221`<br>`engine/quota_ledger.py:332`<br>`engine/quota_ledger.py:389`<br>`engine/quota_ledger.py:420`<br>`engine/quota_ledger.py:140`<br>*... (6 total)* |
| `SigmaParserError` | 5 | `engine/sigma_parser.py:32`<br>`engine/sigma_parser.py:37`<br>`engine/sigma_parser.py:55`<br>`engine/sigma_parser.py:57`<br>`engine/sigma_parser.py:59` |
| `StateTransitionViolation` | 6 | `engine/strict_queue_transitions.py:31`<br>`engine/strict_queue_transitions.py:71`<br>`engine/strict_queue_transitions.py:131`<br>`engine/strict_queue_transitions.py:41`<br>`engine/strict_queue_transitions.py:99`<br>*... (6 total)* |
| `StitcherError` | 1 | `orchestrator/context_stitcher.py:226` |
| `TransitionError` | 2 | `contracts/promotion_state.py:60`<br>`contracts/promotion_state.py:65` |
| `ValidationError` | 7 | `engine/intake_wazuh.py:268`<br>`tools/vector_partition_index_check.py:362`<br>`tools/vector_partition_index_check.py:377`<br>`tools/vector_partition_index_check.py:352`<br>`tools/vector_partition_index_check.py:394`<br>*... (7 total)* |
| `WritebackAuthorizationError` | 5 | `engine/writeback/so_cases.py:32`<br>`engine/writeback/so_cases.py:34`<br>`engine/writeback/so_cases.py:36`<br>`engine/writeback/so_cases.py:38`<br>`engine/writeback/so_cases.py:40` |
| `WritebackFailure` | 3 | `engine/writeback/so_cases.py:98`<br>`engine/writeback/so_cases.py:85`<br>`engine/writeback/so_cases.py:94` |