# Configuration Drift Audit (Track B3)

**Generated:** 2026-11-15  
**Total Configuration Keys Discovered:** 87  
**Documented Keys:** 6  
**Undocumented Keys (Drift Risk):** 81  
**Conflicting Defaults Identified:** 2  

---

## 1. Conflicting Hardcoded Defaults (High Risk)

| Configuration Key | Conflicting Defaults | Locations |
|---|---|---|
| `REDIS_HOST` | 127.0.0.1, localhost | `tools/dashboard.py:228` (default: `127.0.0.1`)<br>`tools/pi_redis_ingestor.py:28` (default: `localhost`) |
| `SOC_MOCK_LLM_URL` | http://192.168.1.19:12434, http://localhost:11434 | `engine/model_registry.py:298` (default: `http://192.168.1.19:12434`)<br>`engine/model_registry.py:302` (default: `http://localhost:11434`) |

---

## 2. Full Configuration Inventory & Documentation Status

| Key | Locations | Documented | Defaults | Conflict / Risk Status |
|---|---|---|---|---|
| `ALLOW_PAID_CALLS` | `overnight/llm_client.py:22` | No | `` | None |
| `ARCHIVE_BASE` | `memory/retention.py:41` | No | `ARCHIVE_BASE` | None |
| `BACKLOG_TASK_DESCRIPTION` | `tools/llm_analyze.py:81` | No | `Refactor this module.` | None |
| `BACKPRESSURE_THRESHOLD` | `tools/queue_backpressure_check.py:17` | No | `0.85` | None |
| `CI_PIPELINE_ID` | `tools/sanitization_field_policy_check.py:244` | No | `(none/required)` | None |
| `CMR_MOUNT` | `memory/retention.py:42` | No | `CMR_MOUNT` | None |
| `CONFIG_FILE` | `tools/external_credential_permission_check.py:110` | No | `DEFAULT_CONFIG_PATH` | None |
| `CREDENTIAL_SANITIZER_LOG_FILE` | `tools/wiki_sanitization_check.py:80` | No | `(none/required)` | None |
| `DEFEAT_THRESHOLD` | `engine/defeat_ledger.py:21` | No | `3` | None |
| `EMBEDDING_DIM` | `tools/embedding_prefix_check.py:38`, `tools/embedding_prefix_check.py:314` | No | `str(DEFAULT_DIM` | None |
| `EMBEDDING_DOC_PREFIX` | `tools/embedding_prefix_check.py:36`, `tools/embedding_prefix_check.py:304` | No | `DEFAULT_DOC_PREFIX` | None |
| `EMBEDDING_QUERY_PREFIX` | `tools/embedding_prefix_check.py:37`, `tools/embedding_prefix_check.py:309` | No | `DEFAULT_QUERY_PREFIX` | None |
| `EMBEDDING_SERVICE_URL` | `tools/embedding_prefix_idempotency_check.py:90` | No | `(none/required)` | None |
| `ENTROPY_THRESHOLD` | `tools/sanitization_entropy_check.py:34` | No | `(none/required)` | None |
| `GEMINI_API_KEY` | `engine/consensus_gate.py:168`, `engine/consensus_gate.py:265`, `overnight/docstring_injector.py:196`, `overnight/generate_docs.py:100`, `overnight/llm_client.py:788`, `overnight/overnight_verify_and_develop.py:329`, `overnight/phase6_generate.py:168` | No | `` | None |
| `GEMINI_CIRCUIT_BREAKER_THRESHOLD` | `engine/consensus_gate.py:34` | No | `3` | None |
| `GEMINI_COOLDOWN_SEC` | `engine/consensus_gate.py:35` | No | `300` | None |
| `GROQ_API_KEY` | `overnight/llm_client.py:789` | No | `` | None |
| `HANDOFF_LOG_PATH` | `engine/writeback/thehive.py:240` | No | `handoff_log.txt` | None |
| `HASH_CHAIN_LEDGER` | `tools/hash_chain_concurrency_check.py:160` | No | `/tmp/hash_chain.ledger` | None |
| `HOME` | `engine/aider_development_worker.py:530` | Yes | `` | None |
| `IS_BACKLOG_TASK` | `tools/llm_analyze.py:80` | No | `(none/required)` | None |
| `LAB_URL` | `tools/queue_backpressure_check.py:100` | No | `(none/required)` | None |
| `LEDGER_PATH` | `tools/memory_schema_migrate_check.py:46`, `tools/payload_ref_integrity_check.py:98` | Yes | `(none/required), ledger.json` | Required in some callers, defaulted in others |
| `LOCALAPPDATA` | `tools/wiki_sanitization_check.py:55` | No | `Path.home(` | None |
| `MAX_QUEUE_DEPTH` | `tools/queue_backpressure_check.py:16` | No | `1000` | None |
| `MISTRAL_API_KEY` | `overnight/llm_client.py:790` | No | `` | None |
| `OPENROUTER_API_KEY` | `engine/cer_critic.py:66`, `overnight/llm_client.py:787`, `tools/llm_analyze.py:58`, `tools/web_ui/server.py:27`, `tools/web_ui/server.py:118` | Yes | `(none/required), ` | Required in some callers, defaulted in others |
| `OPENROUTER_FREE_MODEL` | `engine/cer_critic.py:15` | No | `nvidia/nemotron-3-ultra-550b-a55b:free` | None |
| `PATH` | `engine/aider_development_worker.py:529` | Yes | `` | None |
| `PG_POOL_MAXCONN` | `orchestrator/context_stitcher.py:23` | No | `10` | None |
| `PG_POOL_MINCONN` | `orchestrator/context_stitcher.py:22` | No | `1` | None |
| `PROJECT_ROOT` | `tools/memory_schema_migrate_check.py:35` | No | `(none/required)` | None |
| `QUEUE_API_ENDPOINT` | `tools/queue_backpressure_check.py:18` | No | `/api/v1/queue/status` | None |
| `QUEUE_SERVICE_TOKEN` | `tools/queue_backpressure_check.py:58` | No | `(none/required)` | None |
| `QUOTA_LEDGER_DB_PATH` | `engine/quota_ledger.py:30` | No | `quota_ledger.db` | None |
| `QUOTA_LEDGER_POOL_CONNECTIONS` | `engine/quota_ledger.py:35` | No | `false` | None |
| `RECOVERY_MANIFEST_FILE` | `tools/queue_stale_recovery_check.py:116` | No | `DEFAULT_MANIFEST_FILENAME` | None |
| `REDIS_DB` | `tools/pi_redis_ingestor.py:30` | No | `0` | None |
| `REDIS_HOST` | `tools/dashboard.py:228`, `tools/pi_redis_ingestor.py:28` | No | `127.0.0.1, localhost` | CONFLICT: Different defaults (127.0.0.1, localhost) |
| `REDIS_PASSWORD` | `overnight/pi_idle_reviewer.py:16`, `overnight/redis_state.py:16`, `tools/dashboard.py:225`, `tools/pi_redis_ingestor.py:34` | No | `(none/required), ` | Required in some callers, defaulted in others |
| `REDIS_PORT` | `tools/pi_redis_ingestor.py:29` | No | `6379` | None |
| `REDIS_URL` | `overnight/redis_state.py:15` | Yes | `redis://localhost:6379/0` | None |
| `REQUIRED_RECOVERY_LOG_PATTERN` | `tools/queue_stale_recovery_check.py:110` | No | `DEFAULT_REQUIRED_RECOVERY_LOG_PATTERN` | None |
| `RETENTION_DAYS` | `memory/retention.py:322` | No | `90` | None |
| `SANITIZER_ANALYTICAL_FIELDS` | `engine/sanitization_pipeline.py:134` | No | `default_fields` | None |
| `SANITIZER_CONFIG` | `tools/sanitization_redaction_check.py:90` | No | `(none/required)` | None |
| `SCHEMA_PATH` | `tools/memory_schema_migrate_check.py:42` | No | `(none/required)` | None |
| `SLM_DEFAULTS_CONFIG` | `tools/vector_partition_index_check.py:134` | No | `config/vector_index_defaults.json` | None |
| `SLM_ENV` | `tools/vector_partition_index_check.py:457` | No | `(none/required)` | None |
| `SLM_INDEX_SCHEMA_VERSION` | `tools/vector_partition_index_check.py:241` | No | `(none/required)` | None |
| `SLM_MAX_SHARD_SIZE_GB` | `tools/vector_partition_index_check.py:209` | No | `(none/required)` | None |
| `SOC_API_KEY` | `engine/writeback/so_cases.py:54` | No | `` | None |
| `SOC_API_URL` | `engine/writeback/so_cases.py:53` | No | `` | None |
| `SOC_AUTOPILOT_AIDER_TIMEOUT` | `overnight/self_improver.py:1117` | No | `600` | None |
| `SOC_AUTOPILOT_DEVELOPMENT_WORKER` | `overnight/self_improver.py:1000` | Yes | `legacy` | None |
| `SOC_BATCH_SIZE` | `engine/hash_chain_sealer.py:447` | No | `(none/required)` | None |
| `SOC_DBNAME` | `engine/hash_chain_sealer.py:436` | No | `(none/required)` | None |
| `SOC_DB_HOST` | `engine/ioc_extractor.py:36` | No | `localhost` | None |
| `SOC_DB_NAME` | `engine/ioc_extractor.py:33` | No | `soc_memory` | None |
| `SOC_DB_PASSWORD` | `engine/ioc_extractor.py:35` | No | `` | None |
| `SOC_DB_PATH` | `engine/intake_eve.py:20` | No | `/var/lib/soc/triage_queue.db` | None |
| `SOC_DB_PORT` | `engine/ioc_extractor.py:37` | No | `5432` | None |
| `SOC_DB_USER` | `engine/ioc_extractor.py:34` | No | `orchestrator` | None |
| `SOC_HOST` | `engine/hash_chain_sealer.py:441` | No | `(none/required)` | None |
| `SOC_LOG_PATH` | `engine/intake_eve.py:21` | No | `/var/log/soc/intake.log` | None |
| `SOC_MOCK_LLM_URL` | `engine/model_registry.py:298`, `engine/model_registry.py:302` | No | `http://192.168.1.19:12434, http://localhost:11434` | CONFLICT: Different defaults (http://192.168.1.19:12434, http://localhost:11434) |
| `SOC_PASSWORD` | `engine/hash_chain_sealer.py:439` | No | `(none/required)` | None |
| `SOC_PORT` | `engine/hash_chain_sealer.py:443` | No | `(none/required)` | None |
| `SOC_PROPOSALS_DB` | `engine/writeback/pfsense_alias.py:9` | No | `soc_proposals.db` | None |
| `SOC_QUEUE_PATH` | `tools/queue_stale_recovery_check.py:54` | No | `(none/required)` | None |
| `SOC_ROUTING_MODE` | `engine/model_registry.py:49` | No | `production` | None |
| `SOC_USER` | `engine/hash_chain_sealer.py:437` | No | `(none/required)` | None |
| `STALE_THRESHOLD_SECONDS` | `tools/queue_stale_recovery_check.py:104` | No | `DEFAULT_STALE_THRESHOLD_SECONDS` | None |
| `TRIAGE_DB_PATH` | `engine/intake_wazuh.py:24` | No | `./data/triage_queue.db` | None |
| `TRIAGE_LOG_FILE` | `engine/intake_wazuh.py:25` | No | `./logs/intake.log` | None |
| `VRAM_BUDGET_MB` | `tools/dynamic_vram_budget_check.py:164` | No | `(none/required)` | None |
| `WAZUH_AUDIT_BATCH_MODE` | `engine/writeback/wazuh_proposals.py:124` | No | `false` | None |
| `WAZUH_AUDIT_BATCH_SIZE` | `engine/writeback/wazuh_proposals.py:85` | No | `100` | None |
| `WAZUH_AUDIT_FLUSH_INTERVAL` | `engine/writeback/wazuh_proposals.py:98` | No | `5.0` | None |
| `WAZUH_AUDIT_MAX_RETRIES` | `engine/writeback/wazuh_proposals.py:111` | No | `3` | None |
| `WAZUH_DB_PATH` | `engine/writeback/wazuh_proposals.py:272` | No | `(none/required)` | None |
| `WAZUH_PROPOSALS_DB` | `engine/writeback/wazuh_proposals.py:20` | No | `/var/lib/wazuh-slm/proposals.db` | None |
| `XDG_CACHE_HOME` | `tools/wiki_sanitization_check.py:64` | No | `str(Path.home(` | None |
| `ZSTD_COMMAND` | `memory/retention.py:43` | No | `ZSTD_COMMAND` | None |
| `allowlist_sha256` | `tools/wiki_sanitization_check.py:329` | No | `[]` | None |
| `allowlist_uuid` | `tools/wiki_sanitization_check.py:330` | No | `[]` | None |

---

## 3. Critical Keys Requiring .env.example Provisioning

The following critical environment keys (credentials, connection endpoints, filesystem paths) must be defined in `.env.example`:

| Key | Inferred Default / Format | Purpose |
|---|---|---|
| `EMBEDDING_SERVICE_URL` | `(none/required)` | Runtime configuration |
| `GEMINI_API_KEY` | `` | Runtime configuration |
| `GROQ_API_KEY` | `` | Runtime configuration |
| `HANDOFF_LOG_PATH` | `handoff_log.txt` | Runtime configuration |
| `LAB_URL` | `(none/required)` | Runtime configuration |
| `LEDGER_PATH` | `(none/required)` | Runtime configuration |
| `MISTRAL_API_KEY` | `` | Runtime configuration |
| `OPENROUTER_API_KEY` | `(none/required)` | Runtime configuration |
| `PATH` | `` | Runtime configuration |
| `QUEUE_SERVICE_TOKEN` | `(none/required)` | Runtime configuration |
| `QUOTA_LEDGER_DB_PATH` | `quota_ledger.db` | Runtime configuration |
| `REDIS_DB` | `0` | Runtime configuration |
| `REDIS_HOST` | `127.0.0.1` | Runtime configuration |
| `REDIS_PASSWORD` | `(none/required)` | Runtime configuration |
| `REDIS_PORT` | `6379` | Runtime configuration |
| `REDIS_URL` | `redis://localhost:6379/0` | Runtime configuration |
| `SCHEMA_PATH` | `(none/required)` | Runtime configuration |
| `SOC_API_KEY` | `` | Runtime configuration |
| `SOC_API_URL` | `` | Runtime configuration |
| `SOC_DBNAME` | `(none/required)` | Runtime configuration |
| `SOC_DB_HOST` | `localhost` | Runtime configuration |
| `SOC_DB_NAME` | `soc_memory` | Runtime configuration |
| `SOC_DB_PASSWORD` | `` | Runtime configuration |
| `SOC_DB_PATH` | `/var/lib/soc/triage_queue.db` | Runtime configuration |
| `SOC_DB_PORT` | `5432` | Runtime configuration |
| `SOC_DB_USER` | `orchestrator` | Runtime configuration |
| `SOC_HOST` | `(none/required)` | Runtime configuration |
| `SOC_LOG_PATH` | `/var/log/soc/intake.log` | Runtime configuration |
| `SOC_MOCK_LLM_URL` | `http://192.168.1.19:12434` | Runtime configuration |
| `SOC_PASSWORD` | `(none/required)` | Runtime configuration |
| `SOC_PORT` | `(none/required)` | Runtime configuration |
| `SOC_PROPOSALS_DB` | `soc_proposals.db` | Runtime configuration |
| `SOC_QUEUE_PATH` | `(none/required)` | Runtime configuration |
| `TRIAGE_DB_PATH` | `./data/triage_queue.db` | Runtime configuration |
| `WAZUH_DB_PATH` | `(none/required)` | Runtime configuration |
| `WAZUH_PROPOSALS_DB` | `/var/lib/wazuh-slm/proposals.db` | Runtime configuration |