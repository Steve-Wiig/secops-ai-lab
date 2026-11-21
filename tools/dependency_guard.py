#!/usr/bin/env python3
"""
Dependency guard: blocks commits that add unapproved packages to requirements.txt.

Pure, testable functions (stdlib only) plus a thin git wrapper.
Human approval = adding the normalized package name to tools/dependency_allowlist.txt
(that file is committed and reviewable).

Exit codes:
    0 - clean (no unapproved new dependencies)
    1 - one or more unapproved new dependencies (commit should be blocked)
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Optional

# Version specifiers checked longest-first so "~=" / ">=" / "<=" are not
# mismatched by their single-character prefixes.
_VERSION_OPERATORS = ("~=", "==", ">=", "<=", ">", "<")


def normalize_requirement(line: str) -> Optional[str]:
    """Return the normalized package name for a requirement line, or None.

    Strips inline comments and surrounding whitespace, lowercases, removes
    extras (``package[extra]``) and version specifiers (``==``, ``>=``, ...).
    Blank or comment-only lines yield None.
    """
    # Strip inline comment.
    if "#" in line:
        line = line.split("#", 1)[0]
    line = line.strip()
    if not line:
        return None

    # Remove extras: package[extra1,extra2] -> package
    if "[" in line:
        line = line.split("[", 1)[0]

    # Strip version specifiers.
    for op in _VERSION_OPERATORS:
        if op in line:
            line = line.split(op, 1)[0]

    name = line.strip().lower()
    return name or None


def parse_requirements_text(text: str) -> set[str]:
    """Parse requirements text into a set of normalized package names.

    Pure function: no I/O, trivially unit-testable.
    """
    packages: set[str] = set()
    for line in text.splitlines():
        name = normalize_requirement(line)
        if name:
            packages.add(name)
    return packages


def parse_requirements_file(path: Path) -> set[str]:
    """Parse a requirements file into a set of normalized package names."""
    return parse_requirements_text(Path(path).read_text(encoding="utf-8"))


def find_new_dependencies(current: set[str], baseline: set[str]) -> set[str]:
    """Return additions only: packages present in ``current`` but not ``baseline``.

    Removals and unchanged packages are ignored.
    """
    return current - baseline


def load_allowlist(path: Optional[Path]) -> set[str]:
    """Load the allowlist file using the same normalization rules.

    Returns an empty set when ``path`` is None or the file is missing.
    Comment/blank lines are ignored (see normalize_requirement).
    """
    if path is None:
        return set()
    p = Path(path)
    if not p.is_file():
        return set()
    return parse_requirements_file(p)


def check(
    current_file: Path,
    baseline_text: str,
    allowlist_path: Optional[Path],
) -> list[str]:
    """Return sorted P0 strings for new, unapproved dependencies.

    An empty list means clean.
    """
    current = parse_requirements_file(current_file)
    baseline = parse_requirements_text(baseline_text)
    new_deps = find_new_dependencies(current, baseline)
    allowlist = load_allowlist(allowlist_path)
    unapproved = sorted(new_deps - allowlist)
    return [
        f"🚨 P0: Unapproved new dependency: {name} "
        f"(add to tools/dependency_allowlist.txt to approve)"
        for name in unapproved
    ]


def git_added_requirement_lines(baseline_ref: str = "origin/master") -> str:
    """Return the added requirement lines from ``git diff baseline_ref..HEAD``.

    Only lines prefixed with ``+`` (excluding the ``+++`` header) are returned.
    If git is unavailable or the baseline is missing, falls back to full-file
    comparison by returning an empty string (fail-closed: every current
    dependency is then treated as new) and logs a warning to stderr.
    """
    try:
        result = subprocess.run(
            ["git", "diff", f"{baseline_ref}..HEAD", "--", "requirements.txt"],
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - environment
        print(
            f"⚠️ dependency_guard: git unavailable ({exc}); falling back to full-file comparison",
            file=sys.stderr,
        )
        return ""

    if result.returncode != 0 or not result.stdout.strip():
        print(
            "⚠️ dependency_guard: baseline ref missing or empty diff; "
            "falling back to full-file comparison (fail-closed)",
            file=sys.stderr,
        )
        return ""

    added_lines: list[str] = []
    for line in result.stdout.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added_lines.append(line[1:])
    return "\n".join(added_lines)


def get_baseline_text(baseline_ref: str = "origin/master") -> str:
    """Return the full baseline requirements.txt text via ``git show``.

    Returns an empty string (fail-closed) when git is unavailable or the
    baseline ref cannot be read, so every current dependency is treated as new.
    """
    try:
        result = subprocess.run(
            ["git", "show", f"{baseline_ref}:requirements.txt"],
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - environment
        print(
            f"⚠️ dependency_guard: git unavailable ({exc}); treating all deps as new",
            file=sys.stderr,
        )
        return ""

    if result.returncode != 0:
        print(
            f"⚠️ dependency_guard: baseline '{baseline_ref}' not available; "
            "treating all current deps as new (fail-closed)",
            file=sys.stderr,
        )
        return ""
    return result.stdout


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Block pre-push commits adding unapproved packages to requirements.txt."
    )
    parser.add_argument(
        "--current",
        default="requirements.txt",
        help="Path to the current requirements.txt (default: requirements.txt)",
    )
    parser.add_argument(
        "--baseline-ref",
        default="origin/master",
        help="Git baseline ref used to determine already-approved packages",
    )
    parser.add_argument(
        "--allowlist",
        default="tools/dependency_allowlist.txt",
        help="Path to the human-approved dependency allowlist",
    )
    args = parser.parse_args(argv)

    current_file = Path(args.current)
    baseline_text = get_baseline_text(args.baseline_ref)
    allowlist_path = Path(args.allowlist)

    issues = check(current_file, baseline_text, allowlist_path)
    for issue in issues:
        print(issue)

    if issues:
        print(f"\n❌ COMMIT BLOCKED: {len(issues)} unapproved new dependency(ies).")
        return 1
    print("\n✅ Dependencies clean: no unapproved new packages.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
