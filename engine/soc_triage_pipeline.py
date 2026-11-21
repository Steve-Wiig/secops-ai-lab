"""
SOC Triage Pipeline: Wazuh alert → LLM triage → TheHive case.

Exposes a single callable function: triage_alert(alert_dict) -> str
"""

import json
import logging
import os
from typing import Any

from engine.inference_service import InferenceService
from engine.model_registry import ModelRouter
from engine.writeback.thehive import TheHiveWritebackAdapter, create_adapter
from engine.writeback.authorization import (
    WritebackAuthorization,
    create_authorization,
)
from engine.observability import record_writeback, correlation_context

logger = logging.getLogger(__name__)

# REQUIRED_ALERT_FIELDS: CORE triage set — alert identity fields needed to
# classify and route a Wazuh alert. Enforcement (block proposal) requires an
# IP, which is checked independently in propose_pfsense_block() / triage
# worker block-proposal path, so src_ip is NOT part of the core triage set.
# Rationale: triage needs alert identity; enforcement needs an IP.
REQUIRED_ALERT_FIELDS = [
    ("rule", "id"),
    ("rule", "description"),
    ("timestamp",),
    ("agent", "name"),
]

# BLOCK_REQUIRED_FIELDS: fields required for enforcement proposals only,
# NOT for triage. propose_pfsense_block() independently rejects missing
# src_ip, so the enforcement path remains fail-closed.
BLOCK_REQUIRED_FIELDS = [
    ("data", "srcip"),
]

LLM_REQUIRED_KEYS = {"severity", "summary", "recommended_action", "iocs"}

THEHIVE_URL = os.getenv("THEHIVE_URL", "http://localhost:9000")
THEHIVE_API_KEY = os.getenv("THEHIVE_API_KEY", "")


def _get_nested(alert_dict: dict, keys: tuple) -> Any:
    """Retrieve a nested value from alert_dict using a tuple of keys."""
    val = alert_dict
    for key in keys:
        if not isinstance(val, dict) or key not in val:
            return None
        val = val[key]
    return val


def _validate_alert(alert_dict: dict) -> None:
    """Validate that alert_dict contains all required Wazuh fields.

    Raises:
        RuntimeError: If any required field is missing.
    """
    for keys in REQUIRED_ALERT_FIELDS:
        if _get_nested(alert_dict, keys) is None:
            field_path = ".".join(keys)
            raise RuntimeError(f"Missing required alert field: {field_path}")


def _build_llm_prompt(alert_dict: dict) -> str:
    """Build a constrained prompt for LLM triage of a Wazuh alert."""
    alert_fields = {
        "rule_id": _get_nested(alert_dict, ("rule", "id")),
        "rule_description": _get_nested(alert_dict, ("rule", "description")),
        "timestamp": _get_nested(alert_dict, ("timestamp",)),
        "agent_name": _get_nested(alert_dict, ("agent", "name")),
        "src_ip": _get_nested(alert_dict, ("data", "srcip")),
    }
    prompt = (
        "You are a SOC triage analyst. Analyze the following Wazuh alert and "
        "return ONLY a JSON object with these keys: severity (string: "
        "low/medium/high/critical), summary (string), recommended_action "
        "(string), iocs (array of strings).\n\n"
        "If the alert indicates malware/sample hash/file indicator, also "
        "include an optional \"yara_rule\" key with a valid YARA rule "
        "(max 2000 chars, must start with \"rule \", must contain \"strings:\" "
        "and \"condition:\" sections). Otherwise omit the yara_rule key "
        "entirely.\n"
        "If the alert indicates a new log pattern requiring custom "
        "detection, also include an optional \"wazuh_rule\" key with a valid "
        "Wazuh XML rule (<rule> block with id, level, match/regex). "
        "Otherwise omit the wazuh_rule key entirely.\n\n"
        "Alert fields:\n"
        f"{json.dumps(alert_fields, indent=2)}\n\n"
        "Output format (JSON only, no markdown):\n"
        '{\n  "severity": "medium",\n  "summary": "Brief summary of the alert",\n'
        '  "recommended_action": "Recommended action",\n  "iocs": []\n}\n\n'
        "Max 500 tokens. Temperature 0.1."
    )
    return prompt


def _parse_llm_response(raw_output: str) -> dict:
    """Parse and validate the LLM triage response.

    Raises:
        RuntimeError: If the response is invalid JSON or missing required keys.
    """
    try:
        triage = json.loads(raw_output)
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("LLM_TRIAGE_PARSE_FAILED") from exc

    if not isinstance(triage, dict):
        raise RuntimeError("LLM_TRIAGE_PARSE_FAILED")

    missing = LLM_REQUIRED_KEYS - set(triage.keys())
    if missing:
        raise RuntimeError("LLM_TRIAGE_PARSE_FAILED")

    return triage


def triage_alert(alert_dict: dict) -> str:
    """Triage a Wazuh alert through LLM analysis and create a TheHive case.

    Args:
        alert_dict: Wazuh alert dictionary with nested rule, agent, data fields.

    Returns:
        TheHive case ID string.

    Raises:
        RuntimeError: If validation fails, LLM parsing fails, or API call fails.
    """
    # Use correlation context for request tracing
    with correlation_context() as correlation_id:
        # 1. Validate alert fields (fail closed)
        _validate_alert(alert_dict)

        rule_id = _get_nested(alert_dict, ("rule", "id"))
        rule_description = _get_nested(alert_dict, ("rule", "description"))
        agent_name = _get_nested(alert_dict, ("agent", "name"))
        src_ip = _get_nested(alert_dict, ("data", "srcip"))

        # 2. Call local LLM for triage
        prompt = _build_llm_prompt(alert_dict)
        router = ModelRouter()
        service = InferenceService(router)
        result = service.generate(prompt, role="triage", scope="soc")

        # 3. Parse LLM response (fail closed on invalid output)
        triage = _parse_llm_response(result.raw_output)

        severity = triage["severity"]
        summary = triage["summary"]
        recommended_action = triage["recommended_action"]
        iocs = triage["iocs"]

        # Optional YARA rule (best-effort, never blocks triage)
        yara_rule = triage.get("yara_rule")

        # 4. Build TheHive case payload
        payload = {
            "title": f"[{severity}] {rule_description}",
            "description": (
                f"{summary}\n\nRecommended action: {recommended_action}\n\n"
                f"Raw alert:\n{json.dumps(alert_dict, indent=2)}"
            ),
            "tags": ["wazuh", "auto-triage", severity],
            "customFields": {
                "src_ip": src_ip,
                "agent_name": agent_name,
                "rule_id": rule_id,
                "llm_model_used": result.model_id,
                "iocs": iocs,
            },
        }

        # 5. Create WritebackAuthorization and call TheHive API
        authorization = create_authorization(
            decision_id=str(rule_id),
            incident_id=str(rule_id),
            action="ENRICH",
            target="thehive",
            parameters=payload,
            ttl_minutes=5,
        )

        adapter = create_adapter()
        try:
            case_id = adapter.call_thehive_api(
                url=THEHIVE_URL,
                api_key=THEHIVE_API_KEY,
                payload=payload,
                authorization=authorization,
            )

            # INFO audit log for case creation with correlation ID
            logger.info(
                "thehive_case_created",
                extra={
                    "correlation_id": correlation_id,
                    "case_id": case_id,
                    "severity": severity,
                    "rule_id": rule_id,
                    "src_ip": src_ip,
                    "agent_name": agent_name,
                    "llm_model": result.model_id,
                },
            )

            # 7. Best-effort YARA observable attachment (never blocks triage)
            yara_attached = False
            if yara_rule:
                _is_valid = (
                    isinstance(yara_rule, str)
                    and len(yara_rule) <= 2000
                    and yara_rule.startswith("rule ")
                    and "strings:" in yara_rule
                    and "condition:" in yara_rule
                )
                if _is_valid:
                    try:
                        adapter.create_observable(
                            case_id=case_id,
                            data_type="yara",
                            data=yara_rule,
                        )
                        yara_attached = True
                        record_writeback("thehive_observable", True)
                    except Exception as exc:  # noqa: BLE001
                        record_writeback("thehive_observable", False)
                        logger.warning(
                            "Failed to attach YARA observable to case %s: %s",
                            case_id,
                            exc,
                            exc_info=True,
                        )
                else:
                    logger.warning(
                        "Invalid YARA rule skipped for case %s: must start with "
                        "'rule ', contain 'strings:' and 'condition:', and be "
                        "max 2000 chars",
                        case_id,
                    )

            # 8. Best-effort Wazuh rule observable attachment (never blocks triage)
            wazuh_attached = False
            wazuh_rule = triage.get("wazuh_rule")
            if wazuh_rule:
                _is_wazuh_valid = (
                    isinstance(wazuh_rule, str)
                    and wazuh_rule.startswith("<rule")
                    and "</rule>" in wazuh_rule
                    and "<level>" in wazuh_rule
                )
                if _is_wazuh_valid:
                    try:
                        adapter.create_observable(
                            case_id=case_id,
                            data_type="wazuh-rule",
                            data=wazuh_rule,
                        )
                        wazuh_attached = True
                        record_writeback("thehive_observable", True)
                    except Exception as exc:  # noqa: BLE001
                        record_writeback("thehive_observable", False)
                        logger.warning(
                            "Failed to attach Wazuh rule observable to case %s: %s",
                            case_id,
                            exc,
                            exc_info=True,
                        )
                else:
                    logger.warning(
                        "Invalid Wazuh rule skipped for case %s: must start with "
                        "'<rule', contain '</rule>', and contain '<level>' tag",
                        case_id,
                    )

            # Log structured result for observability
            logger.info(
                "triage_completed",
                extra={
                    "correlation_id": correlation_id,
                    "case_id": case_id,
                    "yara_attached": yara_attached,
                    "wazuh_attached": wazuh_attached,
                },
            )

            # 9. Return case ID
            return case_id
        finally:
            adapter.close()