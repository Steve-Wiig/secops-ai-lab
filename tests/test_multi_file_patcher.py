"""Tests for engine.multi_file_patcher — multi-file SEARCH/REPLACE patching.

Covers P0-2: exact-match-only behavior in _find_patch_location_strict,
including fail-closed rejection of non-exact SEARCH blocks.
"""

from pathlib import Path

import pytest

from engine.multi_file_patcher import (
    FilePatch,
    parse_multi_file_diff,
    apply_multi_file_patches,
    validate_mutation_target,
)


def test_parse_multi_file_diff_single_file():
    """A simple single-file diff parses into one FilePatch."""
    diff = """<<<<<<< tests/fixture.txt
old line
=======
new line
>>>>>>> REPLACE"""
    patches = parse_multi_file_diff(diff, root_dir=Path("."))
    assert len(patches) == 1
    assert patches[0].file_path.name == "fixture.txt"
    assert patches[0].search == "old line"
    assert patches[0].replace == "new line"


def test_parse_multi_file_diff_multiple_files():
    """A diff with multiple file headers parses into multiple patches."""
    diff = """<<<<<<< file_a.txt
a
=======
b
>>>>>>> REPLACE

<<<<<<< file_b.txt
c
=======
d
>>>>>>> REPLACE"""
    patches = parse_multi_file_diff(diff, root_dir=Path("."))
    assert len(patches) == 2
    assert patches[0].file_path.name == "file_a.txt"
    assert patches[1].file_path.name == "file_b.txt"


def test_apply_multi_file_patches_exact_match_success(tmp_path):
    """Applying a patch with an exact SEARCH match returns modified contents."""
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "example.txt"
    target.write_text("keep this line\nold line\nkeep this too\n")

    patch = FilePatch(
        file_path=target,
        search="old line\n",
        replace="new line\n",
    )
    result = apply_multi_file_patches(
        [patch], repo_root=repo, authorized_files={target}
    )
    assert result[target] == "keep this line\nnew line\nkeep this too\n"


def test_apply_multi_file_patches_mismatch_fail_closed(tmp_path):
    """A SEARCH block that doesn't match exactly must raise and write nothing."""
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "example.txt"
    original = "keep this line\nold line\nkeep this too\n"
    target.write_text(original)

    # Wrong indentation — not an exact match
    patch = FilePatch(
        file_path=target,
        search="  old line\n",  # extra leading spaces
        replace="new line\n",
    )
    with pytest.raises(ValueError, match="Exact patch match required"):
        apply_multi_file_patches(
            [patch], repo_root=repo, authorized_files={target}
        )

    # File must be unchanged — nothing written to disk
    assert target.read_text() == original


def test_apply_multi_file_patches_no_match_fail_closed(tmp_path):
    """A SEARCH block with no match at all must raise and write nothing."""
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "example.txt"
    original = "nothing to see here\n"
    target.write_text(original)

    patch = FilePatch(
        file_path=target,
        search="completely absent text\n",
        replace="new text\n",
    )
    with pytest.raises(ValueError, match="Exact patch match required"):
        apply_multi_file_patches(
            [patch], repo_root=repo, authorized_files={target}
        )

    assert target.read_text() == original


def test_validate_mutation_target_blocks_path_traversal(tmp_path):
    """validate_mutation_target must reject path traversal attempts."""
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(ValueError, match="escapes repository"):
        validate_mutation_target(repo, set(), Path("../outside.py"))


def test_validate_mutation_target_allows_authorized_file(tmp_path):
    """validate_mutation_target must allow files within the repository."""
    repo = tmp_path / "repo"
    repo.mkdir()
    # Use relative path — validate_mutation_target rejects absolute paths
    validate_mutation_target(repo, {"inside.py"}, Path("inside.py"))
