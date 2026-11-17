#!/usr/bin/env python3
"""
OpenRouter quota tracker for the 50 RPD free-tier hard limit.

- Tracks provider usage state and cooldowns
- Locks OpenRouter for configured cooldown period once exhausted
- Auto-resets on calendar day rollover
- Persists to disk so it survives restarts
"""
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

from engine.observability import record_quota_consumption

logger = logging.getLogger(__name__)

QUOTA_FILE = Path(__file__).resolve().parent / "openrouter_quota.json"
DAILY_LIMIT = 1000  # Funded tier (was 50 for free tier)
LOCK_HOURS = 1  # Funded tier: 1h lock on 429 (was 24h for free tier)


def _load() -> Dict[str, Any]:
    if QUOTA_FILE.exists():
        try:
            return json.loads(QUOTA_FILE.read_text())
        except Exception as e:
            # HARDENED: Fail closed with telemetry
            import logging
            logging.error(f'CONTROL-PLANE FAILURE in openrouter_quota.py: {e}')
            raise
    return {"used_today": 0, "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "locked_until": None}


def _save(data: Dict[str, Any]) -> None:
    QUOTA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = QUOTA_FILE.parent / (QUOTA_FILE.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, QUOTA_FILE)  # atomic swap


def _refresh(data: Dict[str, Any]) -> Dict[str, Any]:
    """Reset counter on new day; clear expired lock."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if data.get("day") != today:
        data = {"used_today": 0, "day": today, "locked_until": None}
    if data.get("locked_until"):
        try:
            lock_dt = datetime.fromisoformat(data["locked_until"])
            if lock_dt.tzinfo is None:
                lock_dt = lock_dt.replace(tzinfo=timezone.utc)  # legacy naive stamps
            if lock_dt <= datetime.now(timezone.utc):
                data["locked_until"] = None
        except Exception:
            data["locked_until"] = None
    return data


def _remaining() -> int:
    return max(0, DAILY_LIMIT - _refresh(_load()).get("used_today", 0))


def is_available() -> bool:
    """Check if OpenRouter is currently available (not locked, has remaining quota)."""
    data = _refresh(_load())
    if data.get("locked_until"):
        try:
            lock_dt = datetime.fromisoformat(data["locked_until"])
            if lock_dt.tzinfo is None:
                lock_dt = lock_dt.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError) as exc:
            logger.error(
                "openrouter_quota.is_available: locked_until %r unparseable (%s); failing closed",
                data["locked_until"], exc,
            )
            return False
        if lock_dt > datetime.now(timezone.utc):
            return False
    return _remaining() > 0


def check_quota_or_raise(estimated_tokens: int = 1) -> None:
    """Check quota and raise if insufficient. Consumes quota tokens."""
    if estimated_tokens < 0:
        raise ValueError("estimated_tokens cannot be negative")
    data = _refresh(_load())
    if data.get("locked_until"):
        try:
            lock_dt = datetime.fromisoformat(data["locked_until"])
            if lock_dt.tzinfo is None:
                lock_dt = lock_dt.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError) as exc:
            logger.error(
                "openrouter_quota.check_quota_or_raise: locked_until %r unparseable (%s); failing closed",
                data["locked_until"], exc,
            )
            raise RuntimeError(
                f"OpenRouter lock state corrupt: {data['locked_until']!r}"
            ) from exc
        if lock_dt > datetime.now(timezone.utc):
            raise RuntimeError(f"OpenRouter locked until {data['locked_until']}")
    remaining = _remaining()
    if remaining < estimated_tokens:
        raise RuntimeError(
            f"OpenRouter quota exhausted: {remaining} remaining, {estimated_tokens} requested"
        )
    data["used_today"] = data.get("used_today", 0) + estimated_tokens
    _save(data)
    record_quota_consumption(estimated_tokens, "openrouter", remaining - estimated_tokens)


def record_attempt(success: bool = True, tokens_used: int = 0) -> None:
    """Record an API attempt and update quota state."""
    if tokens_used > 0:
        check_quota_or_raise(tokens_used)
    if not success:
        data = _refresh(_load())
        lock_until = datetime.now(timezone.utc) + timedelta(hours=LOCK_HOURS)
        data["locked_until"] = lock_until.isoformat()
        _save(data)
        record_quota_consumption(0, "openrouter", _remaining())


def force_lock(reason: str = "") -> None:
    """Immediately lock OpenRouter quota."""
    data = _refresh(_load())
    lock_until = datetime.now(timezone.utc) + timedelta(hours=LOCK_HOURS)
    data["locked_until"] = lock_until.isoformat()
    _save(data)
    record_quota_consumption(0, "openrouter", _remaining())


def lock() -> None:
    """Lock OpenRouter quota for the standard cooldown period."""
    force_lock()


def remaining() -> int:
    """Return remaining quota tokens for today."""
    return _remaining()


def status() -> str:
    """Return human-readable quota status."""
    data = _refresh(_load())
    if data.get("locked_until"):
        try:
            lock_dt = datetime.fromisoformat(data["locked_until"])
            if lock_dt.tzinfo is None:
                lock_dt = lock_dt.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError) as exc:
            logger.error(
                "openrouter_quota.status: locked_until %r unparseable (%s); failing closed",
                data["locked_until"], exc,
            )
            return f"LOCKED (corrupt timestamp: {data['locked_until']!r})"
        if lock_dt > datetime.now(timezone.utc):
            return f"LOCKED until {data['locked_until']}"
    rem = _remaining()
    if rem == 0:
        return "EXHAUSTED"
    return f"READY ({rem}/{DAILY_LIMIT})"
