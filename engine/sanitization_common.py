"""Shared secret-detection patterns — single source of truth for sanitization.

This module consolidates the duplicate pattern definitions that previously
existed in engine/sanitization_pipeline.py and tools/sanitization_redaction_check.py.
Both modules import from here to ensure consistent secret detection across the
codebase.

Pattern format: dict with keys "pattern" (regex string) and "redaction_type"
("full" = replace entire match, "group" = preserve capture group 1, replace rest).

No new dependencies beyond stdlib.
"""

from __future__ import annotations

from typing import Dict, TypedDict


class SecretPattern(TypedDict):
    """Configuration for a single secret-detection pattern."""

    pattern: str
    redaction_type: str  # "full" or "group"


# Unified secret patterns — canonical definitions used by all sanitization code.
SECRET_PATTERNS: Dict[str, SecretPattern] = {
    "aws_key": {
        "pattern": r"\b(AKIA[0-9A-Z]{16})\b",
        "redaction_type": "full",
    },
    "github_token": {
        "pattern": r"\b(ghp_[a-zA-Z0-9]{36})\b",
        "redaction_type": "full",
    },
    "jwt_token": {
        "pattern": r"\b(eyJ[a-zA-Z0-9_-]{16,}\.[a-zA-Z0-9_-]{16,}\.[a-zA-Z0-9_-]{16,})\b",
        "redaction_type": "full",
    },
    "ssh_key": {
        "pattern": r"(-----BEGIN[ A-Z0-9]+PRIVATE KEY-----)",
        "redaction_type": "full",
    },
    "slack_token": {
        "pattern": r"\b(xox[baprs]-[0-9a-zA-Z]{10,48})\b",
        "redaction_type": "full",
    },
    "auth_header": {
        "pattern": r"(?i)(Authorization:\s+(?:Bearer|Basic|Token)\s+)([a-zA-Z0-9\._\-\+/=]+)",
        "redaction_type": "group",
    },
    "api_key_query": {
        "pattern": r"(?i)(api_key=)([a-zA-Z0-9]{20,})",
        "redaction_type": "group",
    },
    "password_query": {
        "pattern": r"(?i)(password=)([^&\s]{8,})",
        "redaction_type": "group",
    },
}

# Legacy flat regex dict for engine/sanitization_pipeline.py compatibility.
# Maps name -> regex string (inline flags applied for standalone use).
REGEX_RULES: Dict[str, str] = {
    name: (f"(?i:{info['pattern']})" if "(?i)" not in info["pattern"] else info["pattern"])
    for name, info in SECRET_PATTERNS.items()
}

__all__ = ["SECRET_PATTERNS", "REGEX_RULES", "SecretPattern"]
