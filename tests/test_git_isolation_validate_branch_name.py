"""Unit tests for _validate_branch_name() in engine/git_isolation.py."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.git_isolation import _validate_branch_name


class TestValidateBranchNameHappyPath:
    """Happy path: valid branch names are accepted."""

    def test_valid_simple_branch_name(self):
        _validate_branch_name("feature/add-new-rule")

    def test_valid_branch_with_dots(self):
        _validate_branch_name("release/v1.0.0")

    def test_valid_branch_with_numbers(self):
        _validate_branch_name("isolated/aider-abc123def456")


class TestValidateBranchNameEdgeCases:
    """Edge cases: unusual but valid branch names."""

    def test_single_segment_name(self):
        _validate_branch_name("main")

    def test_name_with_underscores_and_hyphens(self):
        _validate_branch_name("fix_bug-42")

    def test_deeply_nested_valid_name(self):
        _validate_branch_name("a/b/c/d/e")


class TestValidateBranchNameErrorCases:
    """Error cases: branch names that must be rejected."""

    def test_empty_branch_name(self):
        try:
            _validate_branch_name("")
        except ValueError:
            return
        raise AssertionError("Expected ValueError for empty branch name")

    def test_absolute_path(self):
        try:
            _validate_branch_name("/etc/passwd")
        except ValueError:
            return
        raise AssertionError("Expected ValueError for absolute path")

    def test_path_traversal_double_dot(self):
        try:
            _validate_branch_name("../escape")
        except ValueError:
            return
        raise AssertionError("Expected ValueError for '..' traversal")

    def test_path_traversal_in_segment(self):
        try:
            _validate_branch_name("foo/../../bar")
        except ValueError:
            return
        raise AssertionError("Expected ValueError for '..' in segment")

    def test_null_byte(self):
        try:
            _validate_branch_name("feature\x00/evil")
        except ValueError:
            return
        raise AssertionError("Expected ValueError for null byte")

    def test_backslash_separator(self):
        try:
            _validate_branch_name("foo\\..\\bar")
        except ValueError:
            return
        raise AssertionError("Expected ValueError for backslash traversal")

    def test_windows_drive_letter(self):
        try:
            _validate_branch_name("C:/Windows/System32")
        except ValueError:
            return
        raise AssertionError("Expected ValueError for Windows drive letter")
