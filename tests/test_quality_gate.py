"""Tests for tools/quality_gate.py — P1 path separator fix.

Covers P1-1: is_async_context must normalize path separators so that
overnight/ prefixed paths are correctly excluded from async context
on both Windows (backslashes) and POSIX (forward slashes).
"""

import os
import sys
from pathlib import Path

import pytest

# Make tools importable
sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))

from quality_gate import is_async_context, NON_ASYNC_PREFIXES


def test_is_async_context_excludes_overnight_forward_slash():
    """POSIX-style overnight/ paths must not be async context."""
    # Simulate a POSIX path under overnight/
    filepath = os.path.join(".", "overnight", "some_script.py")
    assert not is_async_context(filepath)


def test_is_async_context_excludes_overnight_backslash():
    """Windows-style overnight\\ paths must not be async context (P1-1 fix)."""
    # Simulate a Windows path under overnight\
    filepath = os.path.join(".", "overnight", "some_script.py")
    # On Windows, os.path.join uses backslashes; force backslash to simulate
    windows_path = filepath.replace("/", "\\")
    assert not is_async_context(windows_path)


def test_is_async_context_excludes_overnight_mixed_separators():
    """Mixed separator overnight paths must not be async context."""
    mixed_path = ".\\overnight/mixed_script.py"
    assert not is_async_context(mixed_path)


def test_is_async_context_excludes_autonomous_aider_loop():
    """autonomous_aider_loop.py is a synchronous worker; not async context."""
    filepath = os.path.join(".", "engine", "autonomous_aider_loop.py")
    assert not is_async_context(filepath)


def test_is_async_context_excludes_block_worker():
    """block_worker.py is a synchronous Redis worker; not async context."""
    filepath = os.path.join(".", "engine", "block_worker.py")
    assert not is_async_context(filepath)


def test_is_async_context_includes_other_engine_files():
    """Other engine/ files (not in NON_ASYNC_FILES) remain async context."""
    filepath = os.path.join(".", "engine", "correlation_engine.py")
    assert is_async_context(filepath)


def test_is_async_context_excludes_tests_dir():
    """tests/ directory is never async context."""
    filepath = os.path.join(".", "tests", "test_quality_gate.py")
    assert not is_async_context(filepath)


def test_is_async_context_excludes_scripts_dir():
    """scripts/ directory is never async context."""
    filepath = os.path.join(".", "scripts", "some_script.py")
    assert not is_async_context(filepath)


def test_non_async_prefixes_uses_forward_slash():
    """NON_ASYNC_PREFIXES must use forward slashes for cross-platform matching."""
    for pfx in NON_ASYNC_PREFIXES:
        assert pfx.startswith("overnight/"), f"Prefix {pfx!r} must use forward slash"
