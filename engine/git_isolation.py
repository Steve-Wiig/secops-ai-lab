"""
P0 Isolation: Git Worktree Primitives.
Provides a context manager to run operations in an isolated worktree,
ensuring the operator's canonical working tree is never mutated.
"""
import logging
import os
import subprocess
from pathlib import Path
from contextlib import contextmanager
from typing import Iterator

logger = logging.getLogger(__name__)

# Characters/patterns that are dangerous in a branch name used as a path component.
_BRANCH_NAME_FORBIDDEN = frozenset({"..", "/", "\\", "\x00"})


def _validate_branch_name(branch_name: str) -> None:
    """Reject branch names that could escape the worktree directory via path traversal."""
    if not branch_name:
        raise ValueError("branch_name must not be empty")
    # Reject null bytes anywhere in the name (not just standalone "\x00" segment)
    if "\x00" in branch_name:
        raise ValueError(f"branch_name must not contain null bytes: {branch_name!r}")
    # Reject absolute paths: POSIX leading slash, UNC leading backslash,
    # Windows drive-letter prefix (e.g. "C:/", "C:\\").
    if branch_name.startswith("/") or branch_name.startswith("\\"):
        raise ValueError(f"branch_name must not be absolute: {branch_name!r}")
    if (len(branch_name) >= 3 and branch_name[1] == ":"
            and branch_name[0].isalpha() and branch_name[2] in "/\\"):
        raise ValueError(f"branch_name must not be a Windows drive path: {branch_name!r}")
    # Reject any path segment that could traverse directories
    for segment in branch_name.replace("\\", "/").split("/"):
        if segment in _BRANCH_NAME_FORBIDDEN or ".." in segment:
            raise ValueError(
                f"branch_name contains forbidden path segment: {segment!r} in {branch_name!r}"
            )


@contextmanager
def run_in_worktree(repo_root: Path, branch_name: str, base_ref: str = "HEAD") -> Iterator[Path]:
    """
    Creates a temporary git worktree, yields its path, and cleans it up on exit.

    This ensures that any operations performed within the `with` block run
    against an isolated checkout, leaving the operator's canonical working
    tree untouched.

    Args:
        repo_root: Path to the root of the canonical git repository.
        branch_name: Name of the new branch to create for this worktree.
        base_ref: The git ref (branch, tag, or commit) to base the new
            worktree/branch on. Defaults to "HEAD".

    Yields:
        Path: The filesystem path to the newly created worktree directory.

    Note:
        Cleanup (worktree removal and branch deletion) is best-effort:
        failures during cleanup are intentionally suppressed so that they
        do not mask exceptions raised by the caller's code inside the
        `with` block.
    """
    _validate_branch_name(branch_name)
    worktree_dir = repo_root / ".worktrees" / branch_name
    worktree_dir.parent.mkdir(parents=True, exist_ok=True)

    try:
        # Create the isolated worktree on a new branch based on `base_ref`.
        # capture_output=True keeps git's stdout/stderr out of the caller's
        # console; check=True ensures failures raise CalledProcessError.
        subprocess.run(
            ["git", "worktree", "add", str(worktree_dir), "-b", branch_name, base_ref],
            cwd=repo_root, check=True, capture_output=True
        )
        yield worktree_dir
    finally:
        # Best-effort cleanup: remove the worktree and delete its branch.
        # Errors here are logged but not raised (no check=True) to avoid
        # masking exceptions from the `with` block or failing on partial state.
        remove_result = subprocess.run(
            ["git", "worktree", "remove", str(worktree_dir), "--force"],
            cwd=repo_root, capture_output=True
        )
        if remove_result.returncode != 0:
            logger.warning(
                "git worktree remove failed (rc=%d): %s",
                remove_result.returncode,
                remove_result.stderr.decode(errors="replace").strip()[:200],
            )
        branch_result = subprocess.run(
            ["git", "branch", "-D", branch_name], cwd=repo_root, capture_output=True
        )
        if branch_result.returncode != 0:
            logger.warning(
                "git branch -D failed (rc=%d): %s",
                branch_result.returncode,
                branch_result.stderr.decode(errors="replace").strip()[:200],
            )
