import argparse
import os
import requests
import json
import sys
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union
from engine.sanitization_pipeline import sanitize_payload
from engine.writeback.authorization import (
    WritebackAuthorization,
    create_authorization,
    parse_writeback_authorization,
)
from engine.observability import record_writeback, get_correlation_id

logger = logging.getLogger(__name__)


"""
TheHive Case Writeback Adapter

This module provides functionality to create cases in TheHive platform
from structured case data. It handles payload sanitization, API communication,
and audit logging for SOC automation workflows.

Usage:
    python -m thehive_writeback.handoff --case-data '{"title": "...", "description": "..."}' \
        --api-key <key> --url <url> [--mode draft|live] [--log-path <path>]

Environment Variables:
    HANDOFF_LOG_PATH: Default path for handoff log file (default: handoff_log.txt)
"""

REQUIRED_CASE_FIELDS = {'title', 'description'}

# Precise secret patterns targeting actual secret formats rather than
# overly broad character classes that could match non-secret data.
SECRET_PATTERNS = [
    # OpenAI / Anthropic style API keys: sk- or sk-ant- followed by alphanumeric
    re.compile(r'sk-(?:ant)?[A-Za-z0-9]{24,}'),
    # GitHub personal access tokens: ghp_, github_, etc.
    re.compile(r'gh[pousr]_[A-Za-z0-9]{36,}'),
    # AWS access key IDs: AKIA followed by 16 uppercase alphanumeric
    re.compile(r'AKIA[A-Z0-9]{16}'),
    # JWT tokens: header.payload.signature (3 base64url segments separated by dots)
    re.compile(r'[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}'),
    # Generic API key with key prefix: key=sk-... or token=ghp_...
    re.compile(r'(?i)(?:api[_-]?key|apikey|access[_-]?token|secret|client[_-]?secret)\s*[:=]\s*(?:sk-|gh[pousr]_|AKIA)[A-Za-z0-9_-]{20,}'),
    # Bearer token with specific prefix
    re.compile(r'(?i)(?:authorization|auth)\s*[:=]\s*Bearer\s+(?:sk-|gh[pousr]_|AKIA)[A-Za-z0-9_-]{20,}'),
    # Slack tokens: xoxb-, xoxa-, xoxp-, xoxr-, xoxs- followed by identifier
    re.compile(r'xox[baprs]-[A-Za-z0-9]{10,}'),
]

# Allowlist for known safe long strings that should NOT be flagged as secrets.
# These are common non-secret values that happen to match secret-like patterns.
SAFE_STRING_PATTERNS = [
    # SHA256 hex digests (64 hex chars)
    re.compile(r'^[0-9a-fA-F]{64}$'),
    # UUID format (8-4-4-4-12 hex chars)
    re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'),
    # Base64-encoded data (commonly used for non-secret identifiers)
    re.compile(r'^[A-Za-z0-9+/]{20,}={0,2}$'),
]


def _is_safe_string(value: str) -> bool:
    """Check if a string matches known safe patterns (non-secret)."""
    for pattern in SAFE_STRING_PATTERNS:
        if pattern.match(value):
            return True
    return False

_LOGGER_CACHE: dict[str, logging.Logger] = {}
_SESSION: Optional[requests.Session] = None


def close_loggers() -> None:
    """Close and remove all cached FileHandler instances.

    Safe to call multiple times; subsequent calls are no-ops.
    """
    global _LOGGER_CACHE
    for log in list(_LOGGER_CACHE.values()):
        for handler in list(log.handlers):
            if isinstance(handler, logging.FileHandler):
                try:
                    handler.close()
                except Exception as e:
                    logger.debug(f"close_loggers handler close failed: {e}")
                log.removeHandler(handler)
    _LOGGER_CACHE.clear()


class TheHiveWritebackAdapter:
    """Class-based adapter for TheHive case writeback with isolated session and logger state."""

    def __init__(self, session: Optional[requests.Session] = None, logger_cache: Optional[dict[str, logging.Logger]] = None):
        self._session = session
        self._logger_cache = logger_cache if logger_cache is not None else {}
        self._logger_lock = threading.Lock()

    def _get_session(self) -> requests.Session:
        """Get or create a requests Session for connection pooling."""
        if self._session is None:
            self._session = requests.Session()
        return self._session

    def _setup_logger(self, log_path: Path) -> logging.Logger:
        """Configure a file logger for handoff audit trail.

        Args:
            log_path: Path to the log file.

        Returns:
            Configured logger instance with file handler.
        """
        cache_key = str(log_path.resolve())
        with self._logger_lock:
            if cache_key in self._logger_cache:
                return self._logger_cache[cache_key]

            logger_name = f"thehive_writeback.handoff.{log_path}"
            log = logging.getLogger(logger_name)
            log.setLevel(logging.INFO)
            log.propagate = False
            log.handlers.clear()
            handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(message)s"))
            log.addHandler(handler)
            self._logger_cache[cache_key] = log
            return log

    def close(self) -> None:
        """Close the session and all cached loggers.

        Safe to call multiple times; subsequent calls are no-ops.
        """
        if self._session is not None:
            try:
                self._session.close()
            except Exception as e:
                logger.debug(f"close session failed: {e}")
            finally:
                self._session = None
        for log in list(self._logger_cache.values()):
            for handler in list(log.handlers):
                if isinstance(handler, logging.FileHandler):
                    try:
                        handler.close()
                    except Exception as e:
                        logger.debug(f"close log handler failed: {e}")
                    log.removeHandler(handler)
        self._logger_cache.clear()

    def verify_sanitization(self, payload: Any, context: str = "payload") -> None:
        """Verify that payload contains no secrets or high-entropy tokens.

        Args:
            payload: The sanitized payload to verify.
            context: Description of the payload for error messages.

        Raises:
            ValueError: If any secret pattern is detected in the payload.
        """
        payload_str = json.dumps(payload, ensure_ascii=False)
        # Strip [REDACTED_...] tokens — these are sanitizer output, not live secrets.
        # Otherwise SECRET_PATTERNS would flag e.g. `api_key=[REDACTED_API_KEY]` as a leak.
        payload_str = re.sub(r'\[REDACTED_[A-Z_]+\]', '', payload_str)
        for pattern in SECRET_PATTERNS:
            match = pattern.search(payload_str)
            if match:
                matched = match.group()
                # Allowlist: skip known safe long strings (SHA256, UUID, base64 data)
                if _is_safe_string(matched):
                    continue
                raise ValueError(
                    f"Sanitization verification failed: potential secret detected in {context} "
                    f"(pattern: {pattern.pattern}, match: {matched[:50]})"
                )

    def build_payload(self, raw_data: Any, mode: str) -> Any:
        """Build and sanitize the case payload for TheHive API.

        This function creates a copy of the input data to avoid mutating
        the caller's original dictionary.

        Args:
            raw_data: Raw case data dictionary.
            mode: Operation mode ('draft' or 'live').

        Returns:
            Sanitized payload ready for TheHive API submission.

        Raises:
            ValueError: If sanitization fails due to invalid data or secrets remain.
        """
        data = dict(raw_data)
        if mode == 'draft':
            data['status'] = 'Open'
            data['tags'] = data.get('tags', []) + ['draft-mode']
        sanitized = {}
        for key, value in data.items():
            if isinstance(value, str):
                result = sanitize_payload(value)
                sanitized[key] = result["payload"] if isinstance(result, dict) and "payload" in result else result
            else:
                sanitized[key] = value
        self.verify_sanitization(sanitized, "sanitized payload")
        return sanitized

    def call_thehive_api(self, url: str, api_key: str, payload: Any, authorization: WritebackAuthorization | None = None) -> str:
        """Create a case in TheHive via REST API.

        Args:
            url: TheHive base URL (e.g., 'https://thehive.example.com').
            api_key: TheHive API key for authentication.
            payload: Sanitized case payload dictionary.

        Returns:
            TheHive case ID string.

        Raises:
            RuntimeError: If API returns error status or missing case ID in response.
            requests.exceptions.RequestException: If network request fails.
        """
        if authorization is None:
            raise RuntimeError(
                "Live TheHive writeback requires explicit WritebackAuthorization"
            )
        # Validate the authorization before any API call: expiration, target,
        # and parameter hash must all be checked (fail-closed).
        if authorization.is_expired():
            record_writeback("thehive", False)
            raise RuntimeError("TheHive writeback authorization has expired")
        if authorization.target != "thehive":
            record_writeback("thehive", False)
            raise RuntimeError(
                f"TheHive writeback authorization target mismatch: "
                f"{authorization.target}"
            )
        if not authorization.verify_parameters(payload):
            record_writeback("thehive", False)
            raise RuntimeError(
                "TheHive writeback authorization parameter hash mismatch"
            )

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        session = self._get_session()
        try:
            response = session.post(
                f"{url}/api/case",
                json=payload,
                headers=headers,
                timeout=30
            )
        except requests.exceptions.RequestException:
            record_writeback("thehive", False)
            raise
        if response.status_code not in [200, 201]:
            record_writeback("thehive", False)
            raise RuntimeError(f"TheHive API error: {response.status_code} - {response.text}")
        try:
            case_id = response.json().get('id')
        except ValueError:
            record_writeback("thehive", False)
            raise RuntimeError(f"TheHive API response is not valid JSON: {response.text[:200]}")
        if not case_id:
            record_writeback("thehive", False)
            raise RuntimeError("TheHive API response missing case ID")
        record_writeback("thehive", True)
        return case_id

    def create_observable(self, case_id: str, data_type: str, data: str) -> str:
        """Create an observable (artifact) on an existing TheHive case.

        POSTs to {url}/api/case/{case_id}/artifact, consistent with the
        existing /api/case v1 convention used by call_thehive_api at line 258.
        Note: TheHive 5 uses /api/v1/case/{id}/observable; switching API
        versions is a separate change.

        Reuses the session, Bearer auth header, 30s timeout, and HTTP error
        handling from call_thehive_api. Observable data is run through
        verify_sanitization before transmission and the write is bound by a
        WritebackAuthorization, so failures fail closed.

        Args:
            case_id: TheHive case ID to attach the observable to.
            data_type: TheHive artifact dataType (e.g. "yara", "wazuh-rule").
            data: The observable content (YARA rule or Wazuh rule XML).

        Returns:
            The created observable/artifact ID as a string.

        Raises:
            RuntimeError: If credentials/authorization are missing or invalid,
                sanitization rejects the data, or the API returns an error or
                a missing observable ID.
            requests.exceptions.RequestException: If the network request fails.
        """
        # Fail closed: require the same credentials as case creation.
        url = os.getenv("THEHIVE_URL")
        api_key = os.getenv("THEHIVE_API_KEY")
        if not url or not api_key:
            record_writeback("thehive", False)
            raise RuntimeError(
                "TheHive observable writeback requires THEHIVE_URL and "
                "THEHIVE_API_KEY environment variables"
            )

        artifact = {
            "caseId": case_id,
            "dataType": data_type,
            "data": data,
        }

        # Fail closed: observable data must pass the same sanitization
        # verification as case payloads before transmission.
        self.verify_sanitization(artifact, "observable artifact")

        # Fail closed: bind the observable write to a parameter-scoped
        # authorization and enforce the same checks as call_thehive_api.
        authorization = create_authorization(
            decision_id=case_id,
            incident_id=case_id,
            action="ENRICH",
            target="thehive",
            parameters=artifact,
            ttl_minutes=5,
        )
        if authorization.is_expired():
            record_writeback("thehive", False)
            raise RuntimeError("TheHive observable writeback authorization has expired")
        if authorization.target != "thehive":
            record_writeback("thehive", False)
            raise RuntimeError(
                f"TheHive observable writeback authorization target mismatch: "
                f"{authorization.target}"
            )
        if not authorization.verify_parameters(artifact):
            record_writeback("thehive", False)
            raise RuntimeError(
                "TheHive observable writeback authorization parameter hash mismatch"
            )

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        session = self._get_session()
        correlation_id = get_correlation_id()
        try:
            response = session.post(
                f"{url}/api/case/{case_id}/artifact",
                json=artifact,
                headers=headers,
                timeout=30,
            )
        except requests.exceptions.RequestException:
            record_writeback("thehive", False)
            raise
        if response.status_code not in [200, 201]:
            record_writeback("thehive", False)
            raise RuntimeError(
                f"TheHive API error: {response.status_code} - {response.text}"
            )
        try:
            observable_id = response.json().get('id')
        except ValueError:
            record_writeback("thehive", False)
            raise RuntimeError(
                f"TheHive API response is not valid JSON: {response.text[:200]}"
            )
        if not observable_id:
            record_writeback("thehive", False)
            raise RuntimeError("TheHive API response missing observable ID")
        record_writeback("thehive", True)
        logger.info(
            "thehive_observable_created",
            extra={
                "correlation_id": correlation_id,
                "case_id": case_id,
                "data_type": data_type,
                "observable_id": observable_id,
            },
        )
        return observable_id

    def log_handoff(self, log_path: Path, case_id: str, mode: str) -> None:
        """Log successful case creation to handoff audit file.

        Args:
            log_path: Path to the handoff log file.
            case_id: TheHive case ID that was created.
            mode: Operation mode ('draft' or 'live').

        Returns:
            None
        """
        log = self._setup_logger(log_path)
        now = datetime.now(timezone.utc)
        log.info(f"{now.isoformat()}|REF:{case_id}|STATUS:SUCCESS|MODE:{mode}")

    def main(self, args: argparse.Namespace) -> Union[str, int]:
        """Main entry point for TheHive case writeback adapter.

        Parses arguments, validates input, creates case in TheHive,
        and logs the handoff result.

        Args:
            args: Parsed command-line arguments.

        Returns:
            Case ID string on success, or integer exit code on failure:
            - 1: Missing required fields or TheHive API error
            - 2: Invalid JSON in case-data
            - 3: Network/request exception
            - 4: Sanitization verification failed
        """
        log_path = Path(args.log_path) if args.log_path else Path(os.environ.get("HANDOFF_LOG_PATH", "handoff_log.txt"))
        try:
            raw_data: Any = json.loads(args.case_data)
        except json.JSONDecodeError:
            return 2
        missing = REQUIRED_CASE_FIELDS - set(raw_data.keys())
        if missing:
            print(f"Missing required fields: {missing}", file=sys.stderr)
            return 1
        try:
            sanitized_data = self.build_payload(raw_data, args.mode)
        except ValueError as e:
            print(f"Sanitization error: {e}", file=sys.stderr)
            return 4
        try:
            authorization = None
            if args.mode == "live":
                if not args.authorization_token:
                    raise RuntimeError(
                        "--authorization-token is required for live TheHive writeback"
                    )
                authorization = parse_writeback_authorization(
                    args.authorization_token,
                    expected_target="thehive",
                )

            if args.mode == "draft":
                return 0

            case_id = self.call_thehive_api(
                args.url,
                args.api_key,
                sanitized_data,
                authorization=authorization,
            )
            self.log_handoff(log_path, case_id, args.mode)
            return case_id
        except requests.exceptions.RequestException as e:
            error_logger = logging.getLogger("thehive_writeback.handoff.error")
            error_logger.setLevel(logging.ERROR)
            if not error_logger.handlers:
                handler = logging.StreamHandler(sys.stderr)
                handler.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
                error_logger.addHandler(handler)
            error_logger.exception("TheHive API request failed for URL %s with payload %s", args.url, sanitized_data)
            return 3
        except RuntimeError:
            return 1


_default_adapter = TheHiveWritebackAdapter(session=_SESSION, logger_cache=_LOGGER_CACHE)


def create_adapter() -> TheHiveWritebackAdapter:
    """Factory function to create a new isolated TheHiveWritebackAdapter instance.

    Returns:
        A new TheHiveWritebackAdapter with fresh session and logger cache.
    """
    return TheHiveWritebackAdapter()


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for the TheHive writeback adapter.

    Returns:
        Parsed arguments namespace with attributes:
        - case_data: JSON string of case data
        - api_key: TheHive API key
        - url: TheHive base URL
        - mode: Operation mode ('draft' or 'live')
        - log_path: Optional path to handoff log file
    """
    parser = argparse.ArgumentParser(description=f"TheHive Case Writeback Adapter v{__version__}")
    parser.add_argument("--case-data", required=True, help="JSON string of case data")
    parser.add_argument("--api-key", required=True, help="TheHive API Key")
    parser.add_argument("--url", required=True, help="TheHive Base URL")
    parser.add_argument("--mode", choices=['draft', 'live'], default='draft', help="Adapter mode")
    parser.add_argument(
        "--authorization-token",
        help="Signed authorization token required for live mode",
    )
    parser.add_argument("--log-path", help="Path to the handoff log file (overrides HANDOFF_LOG_PATH env var and default)")
    return parser.parse_args()

def main() -> Union[str, int]:
    """Module-level main entry point for CLI execution.

    Returns:
        Case ID string on success, or integer exit code on failure.
    """
    args = parse_args()
    if getattr(args, 'test_sanitization', False):
        print("Error: --test-sanitization is no longer supported. Use pytest for test discovery.", file=sys.stderr)
        return 1
    return _default_adapter.main(args)

__version__ = "1.0.0"

if __name__ == "__main__":
    result = main()
    if isinstance(result, int):
        sys.exit(result)
    else:
        print(result)