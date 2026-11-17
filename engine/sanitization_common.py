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

import re
from functools import lru_cache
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

# Cached compiled pattern — keyed on the frozenset of pattern names so that
# adding/reloading patterns invalidates the cache via cache_clear().
@lru_cache(maxsize=1)
def _compile_cached_patterns(pattern_names_key: str) -> re.Pattern[str]:
    """Compile all SECRET_PATTERNS into a single combined regex (cached).

    The cache key is a comma-separated sorted string of pattern names.
    Call :func:`reload_allowlist` or :func:`add_pattern` to invalidate
    this cache when patterns change at runtime.

    Args:
        pattern_names_key: Comma-separated sorted pattern names (cache key only).

    Returns:
        A compiled regex matching any registered secret pattern.
    """
    patterns = [
        SECRET_PATTERNS[name]["pattern"]
        for name in sorted(SECRET_PATTERNS)
        if name in pattern_names_key.split(",")
    ]
    if not patterns:
        return re.compile(r"(?!x)x")  # never matches
    return re.compile("|".join(f"(?:{p})" for p in patterns))


def reload_allowlist() -> None:
    """Reload and recompile allowlist patterns from SECRET_PATTERNS.

    Call this after modifying SECRET_PATTERNS at runtime to invalidate
    the compiled-pattern cache so new patterns take effect immediately.
    """
    _compile_cached_patterns.cache_clear()


def add_pattern(key: str, pattern: str, redaction_type: str = "full") -> None:
    """Add a new secret pattern and invalidate the compiled cache.

    Args:
        key: Unique identifier for the pattern.
        pattern: Regex pattern string.
        redaction_type: Either "full" or "group" (default: "full").

    Raises:
        ValueError: If key already exists or redaction_type is invalid.
    """
    if key in SECRET_PATTERNS:
        raise ValueError(f"Pattern '{key}' already exists. Use update pattern instead.")
    if redaction_type not in ("full", "group"):
        raise ValueError("redaction_type must be 'full' or 'group'")
    SECRET_PATTERNS[key] = {"pattern": pattern, "redaction_type": redaction_type}
    REGEX_RULES[key] = pattern
    _compile_cached_patterns.cache_clear()


__all__ = ["SECRET_PATTERNS", "REGEX_RULES", "SecretPattern", "reload_allowlist", "add_pattern"]
