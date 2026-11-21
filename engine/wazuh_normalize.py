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

from typing import Any

from engine.soc_triage_pipeline import REQUIRED_ALERT_FIELDS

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
