"""Base error class for SOC Autopilot with consistent serialization.

All custom exceptions in the codebase should inherit from SocAutopilotError
to provide a uniform error interface with to_dict() serialization for
structured logging and API error responses.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


class SocAutopilotError(Exception):
    """Base exception for all SOC Autopilot errors.

    Provides consistent serialization via to_dict() for use in structured
    logging, API error responses, and observability tooling.

    Attributes:
        message: Human-readable error message.
        error_code: Optional machine-readable error code.
        details: Optional additional structured context.
    """

    def __init__(
        self,
        message: str,
        error_code: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.error_code = error_code or self.__class__.__name__
        self.details = details or {}

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the exception to a dict for structured logging/API responses."""
        return {
            "error_type": self.__class__.__name__,
            "error_code": self.error_code,
            "message": self.message,
            "details": self.details,
        }

    def __str__(self) -> str:
        if self.error_code:
            return f"[{self.error_code}] {self.message}"
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(message={self.message!r}, error_code={self.error_code!r})"
