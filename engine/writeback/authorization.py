"""
soc.engine.writeback.authorization.v1
Cryptographically bound authorization for bounded actions.
An authorization is strictly tied to a specific decision, incident, action, and target.
"""
from __future__ import annotations
import logging
import hashlib
import json
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional, Union
from pydantic import BaseModel, ConfigDict, Field
from uuid import uuid4

logger = logging.getLogger(__name__)

class Authorization(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    
    authorization_id: str = Field(default_factory=lambda: str(uuid4()))
    decision_id: str
    incident_id: str
    action: str  # NO_ACTION, ENRICH, ESCALATE, REVIEW_REQUIRED
    target: str  # e.g., "so_cases", "thehive"
    parameters_hash: str  # SHA256 hash of the action parameters
    expiration: str
    signer: str = "deterministic_policy_engine_v1"
    human_verified: bool = False

    def is_expired(self) -> bool:
        try:
            exp = datetime.fromisoformat(self.expiration.replace("Z", "+00:00"))
        except ValueError:
            # Unparseable expiration: fail closed — treat as expired/invalid.
            return True
        # Timezone-naive expiration cannot be safely compared against an
        # aware UTC now(). Fail closed — treat as expired.
        if exp.tzinfo is None:
            return True
        return datetime.now(timezone.utc) > exp

    def verify_parameters(self, parameters: Dict[str, Any]) -> bool:
        """Verify that the provided parameters match the authorized hash."""
        param_str = json.dumps(parameters, sort_keys=True, separators=(',', ':'))
        computed_hash = hashlib.sha256(param_str.encode('utf-8')).hexdigest()
        return computed_hash == self.parameters_hash

def create_authorization(
    decision_id: str,
    incident_id: str,
    action: str,
    target: str,
    parameters: Dict[str, Any],
    ttl_minutes: int = 5,
    human_verified: bool = False,
) -> Authorization:
    """Create a time-bound, parameter-bound authorization."""
    param_str = json.dumps(parameters, sort_keys=True, separators=(',', ':'))
    param_hash = hashlib.sha256(param_str.encode('utf-8')).hexdigest()
    
    expiration = (datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)).isoformat()
    
    return Authorization(
        decision_id=decision_id,
        incident_id=incident_id,
        action=action,
        target=target,
        parameters_hash=param_hash,
        expiration=expiration,
        human_verified=human_verified,
    )


# Backward compatibility alias for existing test suite

def parse_writeback_authorization(data: Union[str, dict], expected_target: Optional[str] = None) -> Authorization:
    """Parse and validate writeback authorization from dict or JSON string.

    Args:
        data: Authorization data as a dict or JSON string.
        expected_target: If set, the authorization target must match this value.

    Returns:
        A valid Authorization instance.

    Raises:
        RuntimeError: If the token is malformed, expired, wrong target, or invalid action.
    """
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            raise RuntimeError("Malformed authorization token: not valid JSON")

    try:
        auth = Authorization(**data)
    except Exception as e:
        raise RuntimeError(f"Malformed authorization token: {e}")

    if expected_target is not None and auth.target != expected_target:
        raise RuntimeError(
            f"Authorization target '{auth.target}' does not match expected '{expected_target}'"
        )

    if auth.is_expired():
        raise RuntimeError("Authorization token has expired")

    valid_actions = {"ENRICH", "ESCALATE", "REVIEW_REQUIRED"}
    if auth.action not in valid_actions:
        raise RuntimeError(f"Invalid authorization action: '{auth.action}'")

    return auth



# Backward compatibility alias for thehive module
WritebackAuthorization = Authorization
