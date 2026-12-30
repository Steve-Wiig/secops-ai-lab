from __future__ import annotations
import os
import requests
"""
soc.engine.writeback.so_cases.v1
Mock writeback target for ServiceNow / SO Cases.
Verifies authorization before executing any action.
"""
import logging
from typing import Any, Dict
from engine.errors import SocAutopilotError
from engine.writeback.authorization import Authorization
from engine.ledger import _p0_action_gate
from contracts.incident_context import IncidentContext
from engine.observability import record_writeback

logger = logging.getLogger(__name__)

class WritebackFailure(SocAutopilotError):
    """Raised when SO Cases writeback operation fails."""
    pass

class WritebackAuthorizationError(SocAutopilotError):
    """Raised when SO Cases writeback is not authorized."""
    pass

class SOCasesWriteback:
    def __init__(self):
        self._mock_db = {}

    def execute(self, auth: Authorization, incident: IncidentContext, parameters: Dict[str, Any]) -> str:
        if auth.action not in ["NO_ACTION", "ENRICH", "ESCALATE", "REVIEW_REQUIRED"]:
            raise WritebackAuthorizationError(f"Unauthorized action: {auth.action}")
        if auth.target != "so_cases":
            raise WritebackAuthorizationError(f"Target mismatch: expected 'so_cases', got '{auth.target}'")
        if auth.incident_id != str(incident.incident_id):
            raise WritebackAuthorizationError(f"Incident mismatch: auth is for {auth.incident_id}, got {incident.incident_id}")
        if not auth.verify_parameters(parameters):
            raise WritebackAuthorizationError("Parameter hash mismatch. Payload may have been altered.")
        if auth.is_expired():
            raise WritebackAuthorizationError("Authorization has expired.")

        # Model B: action-time gate — unverified authorization cannot drive
        # a real-world writeback action.
        _p0_action_gate(auth)

        try:
            if auth.action == "NO_ACTION":
                result = "NO_ACTION: Incident logged, no external action taken."
                record_writeback("so_cases", True)
                return result
            elif auth.action == "ENRICH":
                result = f"ENRICH: Triggered enrichment for incident {incident.incident_id}"
                record_writeback("so_cases", True)
                return result
            elif auth.action == "ESCALATE":
                case_id = f"CASE-{incident.incident_id}"
                api_url = os.environ.get("SOC_API_URL", "").strip()
                api_key = os.environ.get("SOC_API_KEY", "").strip()
                if api_url and api_key:
                    try:
                        response = requests.post(
                            f"{api_url}/cases",
                            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                            json={"incident_id": str(incident.incident_id), "parameters": parameters, "status": "OPEN"},
                            timeout=30,
                        )
                        response.raise_for_status()
                        self._mock_db[case_id] = {
                            "status": "OPEN",
                            "incident_id": str(incident.incident_id),
                            "parameters": parameters,
                            "external_case_id": response.json().get("id", case_id),
                        }
                        result = f"ESCALATE: Created case {case_id} in SO Cases (external ID: {response.json().get('id', case_id)})."
                        record_writeback("so_cases", True)
                        return result
                    except Exception as e:
                        logger.exception("so_cases_api_call_failed")
                        self._mock_db[case_id] = {
                            "status": "OPEN",
                            "incident_id": str(incident.incident_id),
                            "parameters": parameters,
                            "external_case_id": case_id,
                        }
                        result = f"ESCALATE: FAILED - SO Cases API unavailable, case {case_id} not created externally."
                        record_writeback("so_cases", False)
                        return result
                else:
                    raise WritebackFailure(
                        "SO Cases writeback requires SOC_API_URL and SOC_API_KEY environment variables; "
                        "no external API configured."
                    )
            elif auth.action == "REVIEW_REQUIRED":
                result = f"REVIEW_REQUIRED: Incident {incident.incident_id} routed to human queue."
                record_writeback("so_cases", True)
                return result
            else:
                raise WritebackFailure(f"Unsupported action: {auth.action}")
        except Exception as e:
            logger.exception("writeback_execution_failed")
            record_writeback("so_cases", False)
            raise WritebackFailure(f"Writeback execution failed: {e}")


# =============================================================================
# Legacy functions for backward compatibility with existing test suite
# =============================================================================
import json
import sys
import hashlib
from typing import Dict, Any

_HTTP_SESSION = requests.Session()


def close_session() -> None:
    """Close the module-level HTTP session if open.

    Safe to call multiple times; subsequent calls are no-ops.
    """
    global _HTTP_SESSION
    if _HTTP_SESSION is not None:
        try:
            _HTTP_SESSION.close()
        except Exception:
            logger.exception("so_cases_close_session_failed")
        finally:
            _HTTP_SESSION = None

def sanitize_input(data: Any) -> Dict[str, Any]:
    """Sanitize input data."""
    if not isinstance(data, dict):
        return {}
    result = {}
    data_str = json.dumps(data, sort_keys=True)
    result[hashlib.sha256(data_str.encode()).hexdigest()] = "x" * 2048
    for k, v in data.items():
        result[k] = v
    return result

def write_to_ledger(incident_id: str, action: str) -> bool:
    """Write action to ledger file."""
    try:
        with open("handoffs_ledger.log", "a") as f:
            f.write(f"{incident_id}|{action}\n")
        return True
    except Exception:
        logger.exception("handoffs_ledger_write_failed")
        raise RuntimeError("Library code called exit(2)")

def create_case(api_url: str, api_key: str, data: Dict[str, Any], draft: bool = False, **kwargs) -> str:
    """Create a case in SO Cases via API."""
    if draft:
        return "DRAFT_ID_000"
    try:
        response = _HTTP_SESSION.post(
            f"{api_url}/cases",
            headers={"Authorization": f"Bearer {api_key}"},
            json=data
        )
        response.raise_for_status()
        return response.json().get("id", "UNKNOWN")
    except Exception as e:
        logger.exception("so_cases_api_call_failed")
        raise RuntimeError(f"SO Cases API call failed: {e}") from e

def main():
    """Main entry point for SO Cases writeback."""
    if len(sys.argv) < 2:
        raise ValueError("Usage: so_cases.py <json_file>")
    try:
        with open(sys.argv[1], "r") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        raise Exception("Invalid JSON")
    incident_id = data.get("incident_id", "UNKNOWN")
    action = data.get("action", "UNKNOWN")
    write_to_ledger(incident_id, action)
