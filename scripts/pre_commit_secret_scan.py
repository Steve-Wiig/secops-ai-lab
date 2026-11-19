#!/usr/bin/env python3
"""
Pre-commit secret scanning hook for staged Python files.

Scans staged Python files for hardcoded secrets using patterns from
engine.sanitization_common.SECRET_PATTERNS plus additional hardcoded API key
patterns (sk-, ghp_, AKIA, xox[baprs]-, Bearer tokens). Excludes test files
(tests/*) and known safe fixtures.

Usage:
    # Scan staged files (called by pre-commit framework)
    python scripts/pre_commit_secret_scan.py

    # Scan with auto-fix (replaces detected secrets with [REDACTED])
    python scripts/pre_commit_secret_scan.py --fix

Exit codes:
    0 - No secrets found
    1 - Secrets found (pre-commit should block commit)
    2 - Error

To install as a pre-commit hook, copy this script to .git/hooks/pre-commit
and make it executable: chmod +x scripts/pre_commit_secret_scan.py
"""

from __future__ import annotations

import os
import re
import logging
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Ensure the repo root is on sys.path so engine.sanitization_common is importable
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from engine.sanitization_common import SECRET_PATTERNS  # noqa: E402

# Additional hardcoded API key patterns not in SECRET_PATTERNS
EXTRA_SECRET_PATTERNS: Dict[str, str] = {
    "sk_openai": r"\bsk-[A-Za-z0-9]{24,}\b",
    "sk_anthropic": r"\bsk-ant-[A-Za-z0-9]{24,}\b",
    "github_token_extended": r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
    "aws_access_key_extended": r"\bAKIA[A-Z0-9]{16}\b",
    "slack_token_extended": r"\bxox[baprs]-[0-9a-zA-Z]{10,48}\b",
    "bearer_token": r"(?i)\bBearer\s+[A-Za-z0-9\._\-\+/=]{20,}\b",
}

# Files/directories to exclude from scanning
EXCLUDE_PATTERNS: List[str] = [
    "tests/",
    "test_",
    "_test.py",
    "conftest.py",
    "__pycache__",
    ".pyc",
    ".bak",
]

# Known safe fixture patterns that should not trigger matches
SAFE_FIXTURE_PATTERNS: List[str] = [
    "AKIAIOSFODNN7EXAMPLE",  # AWS example key
    "ghp_1234567890abcdef1234567890abcdef1234",  # GitHub example token
    "sk-ant-",  # Anthropic example prefix in tests
]


def _should_exclude(filepath: str) -> bool:
    """Return True if the file should be excluded from scanning."""
    for pattern in EXCLUDE_PATTERNS:
        if pattern in filepath:
            return True
    return False


def _is_safe_fixture(match_text: str) -> bool:
    """Return True if the matched text is a known safe fixture/example value."""
    for safe in SAFE_FIXTURE_PATTERNS:
        if safe in match_text:
            return True
    return False


def _get_staged_files() -> List[str]:
    """Return list of staged Python files from git."""
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return []
        files = [
            f for f in result.stdout.splitlines()
            if f.endswith(".py") and not _should_exclude(f)
        ]
        return files
    except (subprocess.TimeoutExpired, OSError):
        return []


def _compile_patterns() -> List[Tuple[str, re.Pattern[str]]]:
    """Compile all secret patterns into (name, regex) tuples."""
    compiled: List[Tuple[str, re.Pattern[str]]] = []

    for name, info in SECRET_PATTERNS.items():
        pattern_str = info["pattern"]
        try:
            compiled.append((name, re.compile(pattern_str)))
        except re.error as e:
            logger.warning("suppressed exception: %s", e)  # Skip invalid patterns

    for name, pattern_str in EXTRA_SECRET_PATTERNS.items():
        try:
            compiled.append((name, re.compile(pattern_str)))
        except re.error as e:
            logger.warning("suppressed exception: %s", e)

    return compiled


def _scan_file(filepath: str, patterns: List[Tuple[str, re.Pattern[str]]],
               fix: bool = False) -> List[Tuple[int, str, str]]:
    """Scan a single file for secrets.

    Returns a list of (line_number, pattern_name, matched_text) tuples.
    If fix=True, replaces matched secrets with [REDACTED] in place.
    """
    findings: List[Tuple[int, str, str]] = []

    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return findings

    modified = False
    new_lines: List[str] = []

    for line_num, line in enumerate(lines, start=1):
        line_has_secret = False
        new_line = line

        for pattern_name, pattern in patterns:
            for match in pattern.finditer(line):
                match_text = match.group(0)
                if _is_safe_fixture(match_text):
                    continue
                findings.append((line_num, pattern_name, match_text))
                line_has_secret = True
                if fix:
                    # Replace the matched secret with [REDACTED]
                    start, end = match.span()
                    new_line = new_line[:start] + "[REDACTED]" + new_line[end:]

        if fix and line_has_secret:
            modified = True
        new_lines.append(new_line)

    if fix and modified:
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.writelines(new_lines)
        except OSError as e:
            logger.warning("suppressed exception: %s", e)

    return findings


def main() -> int:
    """Main entry point for the pre-commit secret scan hook.

    Returns:
        0 if no secrets found, 1 if secrets found, 2 on error.
    """
    fix = "--fix" in sys.argv

    patterns = _compile_patterns()
    if not patterns:
        print("ERROR: No secret patterns could be compiled", file=sys.stderr)
        return 2

    staged_files = _get_staged_files()
    if not staged_files:
        print("No staged Python files to scan")
        return 0

    total_findings = 0
    for filepath in staged_files:
        if not os.path.isfile(filepath):
            continue
        findings = _scan_file(filepath, patterns, fix=fix)
        for line_num, pattern_name, match_text in findings:
            # Truncate long matches for readability
            display = match_text[:80] + ("..." if len(match_text) > 80 else "")
            print(f"{filepath}:{line_num}:{pattern_name}: {display}")
            total_findings += 1

    if total_findings > 0:
        action = "would be redacted" if fix else "found"
        print(f"\n{total_findings} secret(s) {action} across {len(staged_files)} file(s)")
        if not fix:
            print("Run with --fix to replace secrets with [REDACTED]")
        return 1

    print(f"No secrets found in {len(staged_files)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
