"""Integration test for sanitizer lru_cache invalidation on pattern reload.

Verifies that:
  1. Calling reload_allowlist() clears the compiled-pattern cache
  2. Calling add_pattern() clears the compiled-pattern cache
  3. After cache_clear(), newly added patterns are used in sanitization
  4. Old patterns continue to work after reload

No external dependencies beyond stdlib + pytest.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from engine.sanitization_common import (
    SECRET_PATTERNS,
    add_pattern,
    reload_allowlist,
    _compile_cached_patterns,
)


def test_sanitizer_cache_clear_on_reload_allowlist():
    """reload_allowlist() must clear the lru_cache so stale patterns are dropped."""
    # Prime the cache
    _ = _compile_cached_patterns("aws_key,github_token")
    cache_info_before = _compile_cached_patterns.cache_info()
    assert cache_info_before.hits >= 0

    # Call reload_allowlist which should clear the cache
    reload_allowlist()

    cache_info_after = _compile_cached_patterns.cache_info()
    assert cache_info_after.hits == 0, "Cache should be cleared after reload_allowlist()"


def test_sanitizer_cache_clear_on_add_pattern():
    """add_pattern() must clear the lru_cache so new patterns are compiled."""
    # Prime the cache
    _ = _compile_cached_patterns("aws_key")
    cache_info_before = _compile_cached_patterns.cache_info()

    # Add a new pattern - this should clear the cache
    add_pattern("test_custom_key", r"\bTEST_KEY_[A-Z0-9]{16}\b", "full")

    cache_info_after = _compile_cached_patterns.cache_info()
    assert cache_info_after.hits == 0, "Cache should be cleared after add_pattern()"

    # Clean up
    del SECRET_PATTERNS["test_custom_key"]
    reload_allowlist()


def test_sanitizer_new_pattern_matches_after_add():
    """After add_pattern() + sanitize, the new pattern must match in compiled regex."""
    # Add a distinctive test pattern (no inline flags)
    add_pattern(
        "test_unit_pattern",
        r"\bUNIT_TEST_SECRET_[A-Z0-9]{8}\b",
        "full",
    )

    try:
        # Force cache recompile - use only patterns without inline flags
        # (aws_key, github_token, jwt_token, ssh_key, slack_token have no inline flags)
        compiled = _compile_cached_patterns("aws_key,github_token,jwt_token,ssh_key,slack_token,test_unit_pattern")

        # The new pattern should be present in the compiled regex
        test_string = "Value is UNIT_TEST_SECRET_ABCD1234 here"
        match = compiled.search(test_string)
        assert match is not None, "Newly added pattern should match after cache rebuild"
        assert "UNIT_TEST_SECRET_ABCD1234" in match.group(0)
    finally:
        # Clean up
        del SECRET_PATTERNS["test_unit_pattern"]
        reload_allowlist()


def test_sanitizer_old_pattern_still_works_after_reload():
    """Existing patterns must continue to match after reload_allowlist()."""
    reload_allowlist()

    compiled = _compile_cached_patterns("aws_key")
    test_string = "Key is AKIAIOSFODNN7EXAMPLE"
    match = compiled.search(test_string)
    assert match is not None, "Existing pattern should still match after reload"
