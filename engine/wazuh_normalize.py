"""Nested-aware Wazuh alert normalizer (pure, no I/O).

Transforms a raw Wazuh alert into a single canonical nested payload that
satisfies engine.soc_triage_pipeline.REQUIRED_ALERT_FIELDS.

Two input shapes are accepted and produce IDENTICAL canonical output:
  * Nested webhook shape (rule.id, agent.name, data.srcip, ... at nested paths)
  * Legacy flat CLI shape (rule_id, description, agent=str, src_ip, dst_ip)

Sanitization defense is preserved: ONLY paths on CANONICAL_ALERT_SCHEMA are
retained; everything else is dropped.

Fail-closed: if the canonical result does not satisfy REQUIRED_ALERT_FIELDS
the function returns (None, reason). The original event timestamp and the
original alert id are never fabricated or overwritten by intake receive time
or generated UUIDs.
"""

from __future__ import annotations

import logging
from typing import Any

from engine.soc_triage_pipeline import REQUIRED_ALERT_FIELDS

logger = logging.getLogger(__name__)

# Canonical alert schema: every permitted nested path, expressed as a tuple of
# keys. A source field survives normalization only if it resolves to one of
# these paths. This is an allowlist, not a passthrough.
CANONICAL_ALERT_SCHEMA: frozenset[tuple[str, ...]] = frozenset({
    # Rule identity / classification
    ("rule", "id"),
    ("rule", "description"),
    ("rule", "level"),
    ("rule", "groups"),
    # Agent identity
    ("agent", "name"),
    ("agent", "id"),
    ("agent", "ip"),
    # Event identity / timing
    ("timestamp",),
    ("id",),
    # Network / endpoint data
    ("data", "srcip"),
    ("data", "dstip"),
    ("data", "srcport"),
    ("data", "dstuser"),
    # Misc alert context
    ("location",),
    ("decoder", "name"),
    ("manager", "name"),
    # FIM / syscheck
    ("syscheck", "path"),
    ("syscheck", "event"),
    ("syscheck", "sha256_after"),
    # VirusTotal
    ("data", "virustotal", "positives"),
    ("data", "virustotal", "source", "file"),
})

# Legacy flat top-level keys -> canonical nested path. Flat values only fill
# gaps; an equivalent nested source field always wins.
FLAT_TO_CANONICAL: dict[str, tuple[str, ...]] = {
    "rule_id": ("rule", "id"),
    "description": ("rule", "description"),
    "agent": ("agent", "name"),
    "src_ip": ("data", "srcip"),
    "dst_ip": ("data", "dstip"),
}

_FLAT_AGENT_KEY = "agent"

# Wazuh rule.level (0-15) -> internal severity (1-5) banding.
#
# Approved banding table:
#   rule.level 0-3   -> severity 1 (low)
#   rule.level 4-6   -> severity 2 (low)
#   rule.level 7-9   -> severity 3 (medium)
#   rule.level 10-11 -> severity 4 (high)
#   rule.level 12-15 -> severity 5 (critical)
#
# Each entry is (inclusive_upper_bound, severity). A level is banded by the
# first entry whose upper bound is >= the (clamped) level. Output is always
# in 1..5; there is no severity 0 on the internal scale.
WAZUH_LEVEL_BANDING: tuple[tuple[int, int], ...] = (
    (3, 1),   # 0-3  -> low
    (6, 2),   # 4-6  -> low
    (9, 3),   # 7-9  -> medium
    (11, 4),  # 10-11 -> high
    (15, 5),  # 12-15 -> critical
)

WAZUH_LEVEL_MIN = 0
WAZUH_LEVEL_MAX = 15

# Default severity when rule.level is missing or unparseable (medium).
WAZUH_LEVEL_DEFAULT_SEVERITY = 3


def wazuh_level_to_severity(rule_level: Any) -> int:
    """Map a Wazuh rule.level to an internal severity (1-5).

    Wazuh rule.level runs 0-15. The legacy implementation clamped it to
    0-5, which collapsed nearly every detection into severity 5
    (critical). This function bands levels per WAZUH_LEVEL_BANDING so that
    alert routing, MAXLEN distribution, and block-proposal gating are
    meaningful.

    Args:
        rule_level: A Wazuh rule.level as int or numeric string
            (Wazuh sometimes emits "10"). None, missing, or unparseable
            values fall back to the documented medium default (3).

    Returns:
        Internal severity in 1..5 (5=critical, 4=high, 3=medium, <=2=low).
        Never raises.
    """
    # Missing -> documented medium default.
    if rule_level is None:
        logger.warning(
            "wazuh_level_to_severity: missing rule.level; defaulting to "
            "severity %d (medium)",
            WAZUH_LEVEL_DEFAULT_SEVERITY,
        )
        return WAZUH_LEVEL_DEFAULT_SEVERITY

    # Parse int or numeric string.
    try:
        level = int(rule_level)
    except (TypeError, ValueError):
        logger.warning(
            "wazuh_level_to_severity: unparseable rule.level %r; defaulting "
            "to severity %d (medium)",
            rule_level,
            WAZUH_LEVEL_DEFAULT_SEVERITY,
        )
        return WAZUH_LEVEL_DEFAULT_SEVERITY

    # Clamp to the valid Wazuh range FIRST, then band (99 -> 5, -1 -> 1).
    level = max(WAZUH_LEVEL_MIN, min(WAZUH_LEVEL_MAX, level))

    for upper_bound, severity in WAZUH_LEVEL_BANDING:
        if level <= upper_bound:
            return severity

    # Unreachable: banding covers 0..15, but keep a safe fallthrough.
    return 5  # critical (top of internal scale)


def _get_path(src: dict[str, Any], keys: tuple[str, ...]) -> Any:
    """Walk a nested dict using a tuple of keys; None if any hop is absent."""
    val: Any = src
    for key in keys:
        if not isinstance(val, dict) or key not in val:
            return None
        val = val[key]
    return val


def _set_path(dst: dict[str, Any], keys: tuple[str, ...], value: Any) -> None:
    """Create intermediate dicts as needed and set dst[keys] = value."""
    node = dst
    for key in keys[:-1]:
        node = node.setdefault(key, {})
    node[keys[-1]] = value


def _is_flat_shape(raw: dict[str, Any]) -> bool:
    """True if raw looks like the legacy flat CLI intake shape."""
    if any(key in raw for key in FLAT_TO_CANONICAL):
        return True
    agent = raw.get(_FLAT_AGENT_KEY)
    return isinstance(agent, str)


def normalize_wazuh_alert(raw: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Normalize a raw Wazuh alert into the canonical nested payload.

    Returns:
        (canonical_payload, None) on success, or (None, reason) on rejection.
        Never raises on malformed input.
    """
    if not isinstance(raw, dict):
        return None, "payload_not_a_dict"

    canonical: dict[str, Any] = {}

    # 1. Nested source fields: copy allowlisted paths verbatim.
    for keys in CANONICAL_ALERT_SCHEMA:
        value = _get_path(raw, keys)
        if value is not None:
            _set_path(canonical, keys, value)

    # 2. Legacy flat upconversion (fills gaps only; nested source wins).
    if _is_flat_shape(raw):
        for flat_key, path in FLAT_TO_CANONICAL.items():
            if flat_key not in raw:
                continue
            if _get_path(canonical, path) is not None:
                continue
            if flat_key == _FLAT_AGENT_KEY:
                value = raw[flat_key]
                if isinstance(value, str):
                    _set_path(canonical, path, value)
            else:
                _set_path(canonical, path, raw[flat_key])

    # 3. Fail-closed: the canonical result must satisfy the triage pipeline's
    #    required field set. timestamp is required for both shapes and is
    #    never fabricated.
    for keys in REQUIRED_ALERT_FIELDS:
        if _get_path(canonical, keys) is None:
            field_path = ".".join(keys)
            return None, f"missing_required_field:{field_path}"

    return canonical, None
