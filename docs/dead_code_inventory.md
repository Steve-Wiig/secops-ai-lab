# DEAD CODE INVENTORY — STALE / SUPERSEDED ⚠️

**Generated:** 2026-11-15 (stale)  
**Superseded by:** `docs/DEAD_CODE_REMOVAL_CANDIDATES.md` (census dated 2026-12-28)  
**Guardrail Notice:** Inventory only; no functions have been deleted.

## ⚠️ STALE INVENTORY NOTICE

This inventory (generated 2026-11-15) is **stale and superseded**. A full dead-code census performed on 2026-12-28 found that **29 of 66 Category 1 candidates (44%) actually have callers** — primarily in test files, CLI scripts, runtime modules, or internal module usage. The inventory over-flagged dead code.

**Current source of truth:** `docs/DEAD_CODE_REMOVAL_CANDIDATES.md`

Do not use this inventory for deletion decisions. Use `docs/DEAD_CODE_REMOVAL_CANDIDATES.md` instead.

---

**Original scope:** `engine/`, `overnight/`, `tools/`, `orchestrator/`  
**Original guardrail:** Inventory only; no functions have been deleted.

## Executive Summary

- **Total Functions Flagged with 0 Outside Callers (not in `__all__`):** 589
- **Category 1 (Action: delete):** 66 functions with ZERO callers anywhere (dead code)
- **Category 2 (Action: export or privatize):** 158 public engine/overnight functions with only internal callers
- **Category 3 (Action: investigate):** 146 tools/CLI functions called only internally or as script entrypoints
- **Category 4 (Action: retain/encapsulation):** 219 private `_` functions called only internally (valid module encapsulation)

---

## 1. High-Priority: Zero Callers Anywhere (Candidate for Deletion)

| Function Name | File:Line | Last Modified | Recommended Action | Notes |
|---|---|---|---|---|
| `enrich_alert` | `engine/alert_enrichment.py:87` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `health_gemini` | `engine/consensus_gate.py:157` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `run_development_cycle` | `engine/development_orchestrator.py:72` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `evaluate_worker_proposal` | `engine/development_worker_pipeline.py:95` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `clear_cache` | `engine/enrichment_scheduler.py:413` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `update_quota` | `engine/enrichment_scheduler.py:471` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_check_batch_quota` | `engine/enrichment_scheduler.py:527` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_close_cursor_safely` | `engine/hash_chain_sealer.py:243` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `with_db` | `engine/intake_eve.py:94` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `execute_with_connection` | `engine/intake_eve.py:139` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `get_pending_events` | `engine/intake_eve.py:393` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `execute_worker_in_isolation` | `engine/isolated_worker_runner.py:16` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `parse_ledger_event` | `engine/ledger.py:88` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `to_json` | `engine/ledger.py:83` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `fingerprint_failure` | `engine/memory_store.py:236` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `append_failure` | `engine/memory_store.py:261` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `load_failures` | `engine/memory_store.py:281` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `find_matching_failures` | `engine/memory_store.py:294` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_find_patch_location_strict` | `engine/multi_file_patcher.py:199` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `set_correlation_id` | `engine/observability.py:44` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `measure_latency` | `engine/observability.py:315` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `run_all_health_checks` | `engine/observability.py:512` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `process_llm_patch` | `engine/patch_parser.py:299` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `approve_job` | `engine/queue_manager.py:239` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_enforce_approval` | `engine/queue_manager.py:506` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `complete_job` | `engine/queue_manager.py:525` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `verify_quorum` | `engine/quorum_verifier.py:24` | 2026-09-21 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `transition_state` | `engine/reasoning_ledger.py:138` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `parse_sigma_rule` | `engine/sigma_parser.py:15` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `export_to_splunk` | `engine/sigma_parser.py:62` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `export_to_elastic` | `engine/sigma_parser.py:90` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `validate_sigma_syntax` | `engine/sigma_parser.py:119` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `process_alerts` | `engine/soc_pipeline.py:25` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `enforce_trust_boundary` | `engine/trust_boundary.py:37` | 2026-09-11 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `is_valid_for_candidate` | `engine/worker_vote_contract.py:24` | 2026-09-10 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `issue_writeback_authorization` | `engine/writeback/authorization.py:69` | 2026-09-23 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `sanitize_input` | `engine/writeback/so_cases.py:111` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `create_adapter` | `engine/writeback/thehive.py:290` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `wait_if_needed_model_aware` | `overnight/budget_manager.py:263` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_oldest_in_window` | `overnight/budget_manager.py:334` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_groq_suggested_wait` | `overnight/llm_client.py:582` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `quick_generate` | `overnight/llm_client.py:1090` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `quick_critique_loop` | `overnight/llm_client.py:1095` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `get_fallback_status` | `overnight/llm_client.py:1101` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `get_backlog_size` | `overnight/redis_state.py:82` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_legacy_store_proven_fix_disabled` | `overnight/self_improver.py:782` | 2026-10-04 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `get_last_auto_fix_outcome` | `overnight/self_improver.py:1220` | 2026-10-04 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_classify_and_route_local` | `overnight/self_improver.py:2097` | 2026-10-04 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `_call_local_slm_fallback` | `overnight/self_improver.py:2112` | 2026-10-04 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `compute_applied_fix_count` | `overnight/self_improver.py:2516` | 2026-10-04 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `verify_task` | `overnight/verifier.py:55` | 2026-09-12 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `parse_changelog_hashes` | `tools/changelog_completeness_check.py:157` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `scan_for_iocs` | `tools/ioc_scanner.py:3` | 2026-10-01 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `formatTime` | `tools/queue_backpressure_check.py:29` | 2026-09-04 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `generate_sigma_rule` | `tools/sigma_generator.py:12` | 2026-09-29 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `get_home` | `tools/web_ui/server.py:33` | 2026-10-03 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `toggle_pause` | `tools/web_ui/server.py:54` | 2026-10-03 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `add_backlog` | `tools/web_ui/server.py:74` | 2026-10-03 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `remove_backlog` | `tools/web_ui/server.py:88` | 2026-10-03 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `get_logs` | `tools/web_ui/server.py:102` | 2026-10-03 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `download_logs` | `tools/web_ui/server.py:109` | 2026-10-03 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `stream_logs` | `tools/web_ui/server.py:217` | 2026-10-03 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `set_default_pool_factory` | `orchestrator/context_stitcher.py:267` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `reset_default_pool` | `orchestrator/context_stitcher.py:273` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `initialize_schema` | `orchestrator/model_registry.py:110` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |
| `verify_integrity` | `orchestrator/model_registry.py:212` | 2026-11-14 | **delete** | Zero callers found anywhere in repository (neither internal nor external) |

---

## 2. Public API / Unexported Functions (Called Only Within Own Module)

| Function Name | File:Line | Last Modified | Recommended Action | Notes |
|---|---|---|---|---|
| `guarded_request` | `engine/aider_budget_shim.py:77` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `guarded_completion` | `engine/aider_budget_shim.py:183` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `read_output` | `engine/aider_development_worker.py:618` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `list_available` | `engine/aider_provider.py:108` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `select_primary` | `engine/aider_provider.py:142` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `list_available` | `engine/aider_provider.py:154` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `select_primary` | `engine/aider_provider.py:175` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `list_available` | `engine/aider_provider.py:190` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `select_primary` | `engine/aider_provider.py:196` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `process_raw_alert` | `engine/autopilot_runner.py:129` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `process_burst` | `engine/autopilot_stress_test.py:36` | 2026-10-01 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `sanitize_for_external_api` | `engine/cer_critic.py:19` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `compress_traceback` | `engine/cer_critic.py:45` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `replace_high_entropy` | `engine/cer_critic.py:33` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `hash_ast` | `engine/defeat_ledger.py:34` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `normalize_traceback` | `engine/defeat_ledger.py:50` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `generate_alert_signature` | `engine/deterministic_dedup.py:43` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `enrich_indicator` | `engine/deterministic_enrichment.py:70` | 2026-09-23 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `verify_diff_integrity` | `engine/development_candidate.py:77` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_db_connections` | `engine/enrichment_scheduler.py:271` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `initialize_connections` | `engine/enrichment_scheduler.py:303` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `is_sensitive` | `engine/enrichment_scheduler.py:202` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_last_chain_state` | `engine/hash_chain_sealer.py:96` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `create_pending_cursor` | `engine/hash_chain_sealer.py:120` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `fetch_pending_batches` | `engine/hash_chain_sealer.py:153` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `compute_chain_hashes` | `engine/hash_chain_sealer.py:174` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `insert_chain_links` | `engine/hash_chain_sealer.py:225` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `seal_audit_chain_with_connection` | `engine/hash_chain_sealer.py:340` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `seal_audit_chain` | `engine/hash_chain_sealer.py:390` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `transaction_scope` | `engine/intake_eve.py:51` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `execute_in_transaction` | `engine/intake_eve.py:122` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `shannon_entropy` | `engine/intake_eve.py:224` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `is_high_entropy` | `engine/intake_eve.py:241` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `redact_value` | `engine/intake_eve.py:248` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `sanitize_recursive` | `engine/intake_eve.py:255` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `sanitize_value` | `engine/intake_eve.py:282` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `sanitize_event` | `engine/intake_eve.py:287` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `enqueue_event` | `engine/intake_eve.py:327` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `process_eve_file` | `engine/intake_eve.py:344` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `validate_payload` | `engine/intake_wazuh.py:218` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `calculate_severity` | `engine/intake_wazuh.py:223` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `build_alert_record` | `engine/intake_wazuh.py:229` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `parse_and_validate` | `engine/intake_wazuh.py:247` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `persist_alert` | `engine/intake_wazuh.py:273` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `audit_alert` | `engine/intake_wazuh.py:343` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `intake_adapter` | `engine/intake_wazuh.py:348` | 2026-11-14 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `sanitize_ioc` | `engine/ioc_extractor.py:102` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `extract_iocs_from_text` | `engine/ioc_extractor.py:242` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `deduplicate_iocs` | `engine/ioc_extractor.py:272` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| `persist_iocs` | `engine/ioc_extractor.py:293` | 2026-09-21 | **export** | Public function called only internally; missing __all__ export or candidate for privatization |
| *... and 108 more* | | | | Full inventory retained |

---

## 3. Tools / CLI Entrypoints and Utility Functions

| Function Name | File:Line | Last Modified | Recommended Action | Notes |
|---|---|---|---|---|
| `parse_log_file` | `tools/analyze_drain_log.py:21` | 2026-08-29 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `analyze_multiple_logs` | `tools/analyze_drain_log.py:195` | 2026-08-29 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `run_batch` | `tools/batch_aider.py:12` | 2026-09-20 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `gather_events` | `tools/build_efficacy_matrix.py:23` | 2026-09-13 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `calculate_metrics` | `tools/build_efficacy_matrix.py:38` | 2026-09-13 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `score_and_rank` | `tools/build_efficacy_matrix.py:80` | 2026-09-13 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_latest_tag` | `tools/changelog_completeness_check.py:133` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `iter_commits_since_tag` | `tools/changelog_completeness_check.py:137` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_commits_since_tag` | `tools/changelog_completeness_check.py:152` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `find_missing_entries` | `tools/changelog_completeness_check.py:162` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `print_results` | `tools/changelog_completeness_check.py:181` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `validate_environment` | `tools/changelog_completeness_check.py:228` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `collect_commits` | `tools/changelog_completeness_check.py:242` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `parse_changelog` | `tools/changelog_completeness_check.py:245` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `compare_and_report` | `tools/changelog_completeness_check.py:251` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `health_bar` | `tools/dashboard.py:48` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_stats` | `tools/deferred_dedup.py:66` | 2026-09-20 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `cleanup_existing_backlog` | `tools/deferred_dedup.py:82` | 2026-09-20 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_module_name` | `tools/dependency_mapper.py:14` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `find_dependents` | `tools/dependency_mapper.py:19` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_gpu_info` | `tools/dynamic_vram_budget_check.py:106` | 2026-10-03 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `check_vram_budget` | `tools/dynamic_vram_budget_check.py:132` | 2026-10-03 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `create_mock_gpu_xml` | `tools/dynamic_vram_budget_check.py:231` | 2026-10-03 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `to_mib` | `tools/dynamic_vram_budget_check.py:85` | 2026-10-03 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `fake_encode` | `tools/embedding_prefix_check.py:45` | 2026-08-29 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `run_verification` | `tools/embedding_prefix_check.py:196` | 2026-08-29 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `load_prefixes_from_config` | `tools/embedding_prefix_idempotency_check.py:27` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `load_prefixes_from_env` | `tools/embedding_prefix_idempotency_check.py:40` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_prefixes` | `tools/embedding_prefix_idempotency_check.py:69` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `validate_against_service` | `tools/embedding_prefix_idempotency_check.py:85` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_doc_test_cases` | `tools/embedding_prefix_idempotency_check.py:118` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_query_test_cases` | `tools/embedding_prefix_idempotency_check.py:126` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_mock_test_cases` | `tools/embedding_prefix_idempotency_check.py:134` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_production_test_cases` | `tools/embedding_prefix_idempotency_check.py:138` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `check_idempotency` | `tools/embedding_prefix_idempotency_check.py:142` | 2026-08-30 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `sanitize_token` | `tools/external_credential_permission_check.py:26` | 2026-10-05 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `sanitize_auth` | `tools/external_credential_permission_check.py:34` | 2026-10-05 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `validate_config` | `tools/external_credential_permission_check.py:64` | 2026-10-05 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `get_mock_response` | `tools/external_credential_permission_check.py:132` | 2026-10-05 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `check_service` | `tools/external_credential_permission_check.py:145` | 2026-10-05 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `create_session` | `tools/external_credential_permission_check.py:210` | 2026-10-05 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `process_results` | `tools/external_credential_permission_check.py:217` | 2026-10-05 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `run_stress_test` | `tools/hash_chain_concurrency_check.py:124` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `append_hash` | `tools/hash_chain_concurrency_check.py:76` | 2026-11-14 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `validate_entry_schema` | `tools/hash_chain_verify.py:12` | 2026-10-04 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `compute_row_hash` | `tools/hash_chain_verify.py:19` | 2026-10-04 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `verify_chain_memory` | `tools/hash_chain_verify.py:38` | 2026-10-04 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `verify_chain_streaming` | `tools/hash_chain_verify.py:42` | 2026-10-04 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `load_mock_chain` | `tools/hash_chain_verify.py:50` | 2026-10-04 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| `request_fix` | `tools/llm_fix_agent.py:23` | 2026-09-07 | **investigate** | Public function called only internally; missing __all__ export or candidate for privatization |
| *... and 96 more* | | | | CLI scripts invoked directly |

---

## 4. Module-Private Encapsulated Helpers

These functions have a leading underscore (`_`), are called 1 or more times within their defining module, and have 0 external callers. They represent standard internal encapsulation and should be **retained**.
Total count: 219 functions.
