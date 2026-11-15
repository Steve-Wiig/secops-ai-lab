"""
engine/consensus_gate.py
------------------------
Requires unanimous approval from two distinct heavy LLMs to promote an idea.
"""
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from engine.errors import SocAutopilotError
from engine.observability import HealthStatus, get_correlation_id, logger as obs_logger

logger = logging.getLogger(__name__)

# Matches a minimal JSON voting object {"approve": true/false} —
# intentionally strict to avoid matching across nested braces or
# multiple JSON objects in model output. Fallback below handles
# more complex (but still single-object) JSON.
_APPROVE_JSON_PATTERN = re.compile(
    r'\{\s*"approve"\s*:\s*(true|false)\s*\}',
    re.IGNORECASE,
)

# ============================================================
# Gemini circuit breaker (mirrors Groq pattern in overnight/llm_client.py)
# ============================================================
_GEMINI_CIRCUIT_BREAKER_THRESHOLD = int(os.environ.get("GEMINI_CIRCUIT_BREAKER_THRESHOLD", "3"))
_GEMINI_COOLDOWN_SEC = int(os.environ.get("GEMINI_COOLDOWN_SEC", "300"))

_gemini_lock = threading.Lock()
_gemini_failure_count = 0
_gemini_cooldown_until = 0.0  # timestamp when cooldown expires


def _gemini_in_cooldown() -> bool:
    """Return True if the Gemini circuit breaker is currently in cooldown."""
    with _gemini_lock:
        return _gemini_cooldown_until > time.time()


def _gemini_remaining_cooldown() -> float:
    """Return seconds remaining in the Gemini cooldown period, or 0 if none."""
    with _gemini_lock:
        remaining = _gemini_cooldown_until - time.time()
        return max(0.0, remaining)


def _gemini_record_failure() -> None:
    """Record a Gemini failure; trip the circuit breaker if threshold is reached."""
    global _gemini_failure_count, _gemini_cooldown_until
    with _gemini_lock:
        _gemini_failure_count += 1
        if _gemini_failure_count >= _GEMINI_CIRCUIT_BREAKER_THRESHOLD:
            _gemini_cooldown_until = time.time() + _GEMINI_COOLDOWN_SEC
            logger.warning(
                "Gemini circuit breaker tripped after %d consecutive failures; "
                "cooldown for %.0fs",
                _gemini_failure_count, _GEMINI_COOLDOWN_SEC,
            )


def _gemini_record_success() -> None:
    """Record a Gemini success; reset the failure counter."""
    global _gemini_failure_count
    with _gemini_lock:
        if _gemini_failure_count > 0:
            _gemini_failure_count = 0
            logger.info("Gemini circuit breaker reset after successful call")


def extract_json(text: str) -> Dict[str, Any]:
    """Extract a JSON voting object from the given text.

    The function searches for a JSON object containing an "approve" key
    and returns it as a Python dictionary. If no valid JSON is found,
    a default dictionary indicating failure is returned.

    Args:
        text: Raw text returned by an LLM, which may contain leaked
            Chain-of-Thought reasoning or Markdown around the JSON payload.

    Returns:
        A dictionary with at least an "approve" key. On parse failure,
        the returned dictionary indicates non-approval with a reason.

    Raises:
        Exception: Re-raised if a JSON-like block is found but fails to
            parse, after logging the failure for telemetry purposes.
    """
    if not text:
        return {"approve": False, "reason": "Empty response"}

    # 1. Hunt specifically for the voting JSON, even if buried in CoT rambling.
    match = _APPROVE_JSON_PATTERN.search(text)
    if match:
        try:
            return json.loads(match.group(0))
        except Exception as exc:
            # HARDENED: Fail closed with telemetry.
            logger.error("CONTROL-PLANE FAILURE in consensus_gate.py: %s", exc)
            raise

    # 2. Fallback: find any top-level { ... } block.
    start = text.find('{')
    end = text.rfind('}')
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except Exception as exc:
            # HARDENED: Fail closed with telemetry.
            logger.error("CONTROL-PLANE FAILURE in consensus_gate.py: %s", exc)
            raise

    return {"approve": False, "reason": "Failed to parse JSON (Model leaked Chain of Thought)"}


_COT_MARKERS = frozenset({
    "thinking", "reasoning", "let me think", "step by step", "first,",
    "however,", "therefore,", "i think", "i believe", "in my opinion",
    "to summarize", "in conclusion",
})
_MARKDOWN_FENCE = "```"


def _enforce_no_cot_or_markdown(raw: str) -> None:
    """Enforce that LLM output contains no Chain-of-Thought or Markdown.

    The prompt explicitly instructs models to output only JSON with no
    CoT or Markdown. This function validates compliance and raises
    ValueError if violations are detected, causing the calling judge
    to be treated as an error (fail closed).

    Args:
        raw: Raw text output from the LLM judge.

    Raises:
        ValueError: If CoT markers or Markdown fences are detected.
    """
    stripped = raw.strip()
    if not stripped:
        return
    lower = stripped.lower()
    if "```" in stripped:
        raise ValueError("Model output contains Markdown code fences")
    for marker in _COT_MARKERS:
        if marker in lower:
            raise ValueError(f"Model output contains Chain-of-Thought marker: {marker!r}")


def health_gemini(timeout_sec: float = 10.0) -> Dict[str, Any]:
    """Check Gemini API reachability via a lightweight GET to the models endpoint.

    Mirrors the health_openrouter() pattern for the Gemini API.

    Args:
        timeout_sec: HTTP request timeout in seconds.

    Returns:
        A dict with status, latency_ms, and optional error details.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        return {
            "component": "gemini",
            "status": HealthStatus.UNHEALTHY,
            "latency_ms": 0,
            "error_type": "missing_api_key",
            "error_message": "GEMINI_API_KEY environment variable is not set",
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    start = time.monotonic()
    try:
        req = Request(
            url,
            headers={
                "User-Agent": "soc-autopilot-health",
                "X-goog-api-key": api_key,
            },
        )
        with urlopen(req, timeout=timeout_sec) as resp:
            _ = resp.read(1)  # just confirm connectivity
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        return {
            "component": "gemini",
            "status": HealthStatus.HEALTHY,
            "latency_ms": latency_ms,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    except (URLError, HTTPError, OSError) as exc:
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        logger.error("Gemini health check failed",
                     extra={"correlation_id": get_correlation_id(),
                            "exception_type": type(exc).__name__,
                            "exception_message": str(exc)})
        return {
            "component": "gemini",
            "status": HealthStatus.UNHEALTHY,
            "latency_ms": latency_ms,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def get_consensus(
    proposal: str,
    api_keys: Dict[str, str],
) -> Tuple[bool, Dict[str, Any], Dict[str, Any]]:
    """Return consensus approval status and votes from two LLM judges.

    Args:
        proposal: The proposal text to evaluate.
        api_keys: Mapping of model names to API keys.

    Returns:
        A tuple containing:
            - bool: overall approval status (True only if both judges approve).
            - dict: vote from judge 1 (OpenRouter heavy model).
            - dict: vote from judge 2 (Gemini, called directly).

    Raises:
        ValueError: If the proposal contains prohibited characters.
    """
    # Import inside function to avoid import-time side effects and allow monkeypatching
    from overnight.llm_client import generate, _call_gemini

    # Input sanitization: reject proposals containing potentially dangerous characters.
    # Blocklist covers shell metacharacters, SQL injection vectors, and prompt-injection
    # markers that could subvert the judge's instructions.
    _PROHIBITED = frozenset({
        ';', '--', '|', '&', '$(', '`', '/*', '*/', '${', '<%', '%>',
        '\x00', '\n', '\r',
    })
    if any(bad in proposal for bad in _PROHIBITED):
        raise ValueError("Proposal contains prohibited characters")

    # GAG the models: forbid Chain of Thought and Markdown.
    prompt = (
        "You are a strict Staff Architect API endpoint. You do not speak. You only output JSON.\n"
        f"PROPOSAL:\n{proposal}\n\n"
        "Evaluate if this is safe and beneficial. "
        "CRITICAL: NO CHAIN OF THOUGHT. NO MARKDOWN. NO PROSE. "
        "Your very first character must be '{' and your last must be '}'.\n"
        "Format: {\"approve\": true, \"reason\": \"short explanation\"}"
    )

    # JUDGE 1: OpenRouter (heavy model).
    try:
        raw1 = generate(prompt, api_keys, temperature=0.1, max_tokens=200)
        _enforce_no_cot_or_markdown(raw1)
        vote1 = extract_json(raw1)
    except Exception as exc:
        vote1 = {"approve": False, "reason": f"Judge 1 Error: {exc}"}

    # JUDGE 2: Gemini (direct).
    # Validate Gemini API key exists before calling _call_gemini().
    gemini_key = api_keys.get("gemini") or os.environ.get("GEMINI_API_KEY", "")
    if not gemini_key:
        logger.warning("GEMINI_API_KEY is missing; Gemini judge will be skipped (fail closed)")
        vote2 = {"approve": False, "reason": "Gemini API key not configured"}
    elif _gemini_in_cooldown():
        remaining = _gemini_remaining_cooldown()
        logger.warning(
            "Gemini circuit breaker in cooldown (%.0fs remaining); skipping Gemini judge",
            remaining,
        )
        vote2 = {"approve": False, "reason": f"Gemini circuit breaker cooldown ({remaining:.0f}s remaining)"}
    else:
        try:
            raw2 = _call_gemini(prompt, gemini_key, max_tokens=200, temperature=0.1)
            _enforce_no_cot_or_markdown(raw2)
            vote2 = extract_json(raw2 or "")
            _gemini_record_success()
        except Exception as exc:
            _gemini_record_failure()
            remaining = _gemini_remaining_cooldown()
            if remaining > 0:
                vote2 = {"approve": False, "reason": f"Judge 2 Error: {exc} (circuit breaker cooldown {remaining:.0f}s)"}
            else:
                vote2 = {"approve": False, "reason": f"Judge 2 Error: {exc}"}

    approved = vote1.get("approve") is True and vote2.get("approve") is True

    # Append-only audit trail: capture proposal, votes, and decision outcome.
    audit_log = (
        f"PROPOSAL: {proposal}\n"
        f"VOTE1: {json.dumps(vote1, ensure_ascii=False)}\n"
        f"VOTE2: {json.dumps(vote2, ensure_ascii=False)}\n"
        f"DECISION: {'APPROVED' if approved else 'REJECTED'}\n"
    )
    logger.info(audit_log)

    return approved, vote1, vote2
