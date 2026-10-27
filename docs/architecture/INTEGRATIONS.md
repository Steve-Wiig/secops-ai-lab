# External System Integrations

This document describes how the platform connects to each external system.

## Wazuh

Wazuh is the primary alert source. The `engine/intake_wazuh.py` adapter reads raw JSON payloads from stdin, validates and sanitizes them, computes severity, and persists them to the local SQLite triage queue (`DB_PATH`). It uses `sqlite3` with WAL mode and creates `audit_log` and `triage_queue` tables.

## TheHive

TheHive is a case management platform integrated via `engine/writeback/thehive.py`. The `TheHiveWritebackAdapter` builds sanitized payloads, verifies no secrets remain using regex patterns, and submits cases via REST API (`POST /api/case`). It requires an authorization token for live mode and logs handoffs to a file (`HANDOFF_LOG_PATH`).

## SO Cases (ServiceNow)

SO Cases writeback is handled by `engine/writeback/so_cases.py`. The `SOCasesWriteback` class verifies `Authorization` objects (action, target, incident match, parameter hash, expiration) before executing actions (`NO_ACTION`, `ENRICH`, `ESCALATE`, `REVIEW_REQUIRED`). Escalation creates mock cases in `_mock_db`.

## SQLite

SQLite is used for local persistence across multiple layers:
- `engine/intake_wazuh.py`: `triage_queue.db` for queued alerts and `audit_log`.
- `engine/enrichment_scheduler.py`: `quota_ledger` and `enrichment_costs` tables for provider quotas, plus `quota_audit_log` for compliance.
Connections are managed via `sqlite3.connect` with `check_same_thread=False` in intake, and via context managers (`initialize_connections`) in enrichment.

## Redis

Redis is used as a caching and message broker layer (referenced in architecture). The platform connects to Redis for distributed caching of enrichment results and inter-service messaging, though specific adapter files are not included in the current chat set.

## OpenRouter

OpenRouter is a development-scope inference provider configured in `engine/model_registry.py`. The `openrouter` provider uses `https://openrouter.ai/api` as its base URL, requires the `OPENROUTER_API_KEY` environment variable, and is registered with `ProviderScope.DEVELOPMENT` and roles `("primary", "code_review", "dev_triage")`.

## Ollama

Ollama provides local SOC inference via `engine/model_registry.py`. The `local_ollama` provider connects to `http://localhost:11434` (or `SOC_MOCK_LLM_URL`), uses `ProviderScope.LOCAL_SOC`, and supports roles `("triage", "code_review", "primary")`. The `android_qwen` provider connects to `http://192.168.1.19:12434` for local Qwen model inference.
