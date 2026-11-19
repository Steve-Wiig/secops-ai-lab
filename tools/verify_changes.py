#!/usr/bin/env python3
"""
tools/verify_changes.py - Deterministic verification gate.

Validates agent-claimed work against ground truth using three checks:

1. AST swallow scan (--ast-scan): walks source trees, parses with ast.parse,
   finds every except handler whose body is solely `pass`, classifies each as
   UNJUSTIFIED vs JUSTIFIED-CANDIDATE, reports totals and per-file counts.

2. Phantom-write detection (--check-claims): reads a remediation log,
   extracts claimed file paths from FILES_CHANGED / "created" / "Wrote:" lines,
   asserts each exists on disk; reports MISSING vs PRESENT.

3. Claim-vs-diff cross-check: reads a remediation log, finds files described
   as "already present" / "already implemented" / "no changes needed" /
   "no source edits", runs git diff --stat + git log to detect FALSE-NO-OP.

Exit codes: 0 = clean, 1 = findings, 2 = usage error.

Stdlib only: ast, argparse, pathlib, re, subprocess, json, sys.
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration for Check 1 - AST swallow scan
# ---------------------------------------------------------------------------

SCAN_DIRS = [
    "engine",
    "overnight",
    "tools",
    "orchestrator",
    "contracts",
    "edge",
    "memory",
    "scripts",
]

EXCLUDE_DIRS = {"tests", "__pycache__", ".git", ".aider-desk"}
EXCLUDE_SUFFIXES = (".bak",)


def should_scan(path: Path) -> bool:
    """Return True if `path` is a .py file under one of SCAN_DIRS and not excluded."""
    if path.suffix != ".py":
        return False
    parts = path.parts
    # Check if any part of the path matches a scan dir and is not excluded
    found_scan_dir = False
    for part in parts:
        if part in SCAN_DIRS:
            found_scan_dir = True
            break
    if not found_scan_dir:
        return False
    # Exclude directories
    if any(part in EXCLUDE_DIRS for part in parts):
        return False
    # Exclude backup files
    if path.name.endswith(EXCLUDE_SUFFIXES):
        return False
    return True


def iter_python_files(root: Path):
    """Yield .py files under SCAN_DIRS, excluding tests/__pycache__/.git/*.bak."""
    for dir_name in SCAN_DIRS:
        scan_dir = root / dir_name
        if not scan_dir.exists():
            continue
        for py_file in scan_dir.rglob("*.py"):
            if should_scan(py_file):
                yield py_file


def exception_type_as_written(node: ast.ExceptHandler) -> str:
    """Return a human-readable description of the exception type being caught."""
    if node.type is None:
        return "bare except"
    if isinstance(node.type, ast.Name):
        return node.type.id
    if isinstance(node.type, ast.Tuple):
        parts = []
        for elt in node.type.elts:
            if isinstance(elt, ast.Name):
                parts.append(elt.id)
            elif isinstance(elt, ast.Attribute):
                parts.append(ast.unparse(elt))
            else:
                parts.append(ast.unparse(elt))
        return "tuple (" + ", ".join(parts) + ")"
    return ast.unparse(node.type)


def body_is_pass_only(body: list) -> bool:
    """Return True if every statement in body is ast.Pass."""
    return len(body) >= 1 and all(isinstance(stmt, ast.Pass) for stmt in body)


def has_justify_comment(source_lines: list, lineno: int, lookback: int = 5) -> bool:
    """Check if any of the `lookback` lines before `lineno` look like a justify comment."""
    justify_keywords = (
        "ignore", "noqa", "expected", "intentional", "safe to",
        "suppress", "swallow", "known", "acceptable", "deliberate",
        "todo", "fixme", "xxx", "hack", "stub",
    )
    start = max(0, lineno - lookback - 1)
    for i in range(start, lineno - 1):
        if i >= len(source_lines):
            break
        line = source_lines[i].strip()
        if line.startswith("#"):
            lower = line.lower()
            for kw in justify_keywords:
                if kw in lower:
                    return True
    return False


def run_ast_swallow_scan(root: Path, json_output: bool = False) -> int:
    """Execute Check 1. Returns exit code (0 = clean, 1 = findings)."""
    findings = []
    per_file = {}
    per_file_unjustified = {}
    per_file_justified = {}

    for py_file in iter_python_files(root):
        rel = py_file.relative_to(root).as_posix()
        try:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(rel))
        except SyntaxError as e:
            if json_output:
                findings.append({
                    "file": str(rel),
                    "error": f"SyntaxError: {e}",
                })
            else:
                print(f"SKIP (syntax error): {rel} - {e}")
            continue
        except Exception as e:  # noqa: BLE001
            if json_output:
                findings.append({
                    "file": str(rel),
                    "error": str(e),
                })
            else:
                print(f"SKIP (parse error): {rel} - {e}")
            continue

        source_lines = source.splitlines()

        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            if not body_is_pass_only(node.body):
                continue

            exc_type = exception_type_as_written(node)
            justified = has_justify_comment(source_lines, node.lineno)
            classification = "JUSTIFIED-CANDIDATE" if justified else "UNJUSTIFIED"

            findings.append({
                "file": str(rel),
                "lineno": node.lineno,
                "exception_type": exc_type,
                "classification": classification,
                "justified": justified,
            })

            per_file[str(rel)] = per_file.get(str(rel), 0) + 1
            if justified:
                per_file_justified[str(rel)] = per_file_justified.get(str(rel), 0) + 1
            else:
                per_file_unjustified[str(rel)] = per_file_unjustified.get(str(rel), 0) + 1

    total = len(findings)
    unjustified_total = sum(1 for f in findings if f["classification"] == "UNJUSTIFIED")
    justified_total = total - unjustified_total

    if json_output:
        print(json.dumps({
            "check": "ast-swallow-scan",
            "total": total,
            "unjustified": unjustified_total,
            "justified_candidate": justified_total,
            "per_file": per_file,
            "per_file_unjustified": per_file_unjustified,
            "per_file_justified": per_file_justified,
            "findings": findings,
        }, indent=2))
    else:
        print(f"AST swallow scan: {total} pass-only except handler(s) found")
        print(f"  UNJUSTIFIED: {unjustified_total}")
        print(f"  JUSTIFIED-CANDIDATE: {justified_total}")
        print()

        if per_file:
            print("Per-file counts (top 10):")
            sorted_files = sorted(per_file.items(), key=lambda x: x[1], reverse=True)
            for fname, count in sorted_files[:10]:
                u = per_file_unjustified.get(fname, 0)
                j = per_file_justified.get(fname, 0)
                print(f"  {fname}: total={total} -> {count} total ({u} unjustified, {j} justified)")
            print()

        if findings:
            print("Findings (first 20):")
            for f in findings[:20]:
                flag = f["classification"]
                print(f"  {f['file']}:{f['lineno']} - {f['exception_type']} - {flag}")
            if len(findings) > 20:
                print(f"  ... and {len(findings) - 20} more")

    # Acceptance test
    required = {
        "overnight/llm_client.py": 6,
        "engine/development_budget_broker.py": 3,
        "overnight/openrouter_quota.py": 2,
    }
    acceptance_ok = True
    if total < 35 or total > 45:
        acceptance_ok = False
        print(f"\nACCEPTANCE TEST FAILED: total={total}, expected ~39 (range 35-43)")
    else:
                print(f"\nACCEPTANCE TEST: total={total} approx 39 OK")

    for fname, expected_count in required.items():
        actual = per_file.get(fname, 0)
        if actual < expected_count:
            acceptance_ok = False
            print(f"ACCEPTANCE TEST FAILED: {fname} has {actual} pass-only except sites, expected at least {expected_count}")
        else:
            print(f"ACCEPTANCE TEST: {fname} has {actual} pass-only except sites (expected >= {expected_count}) OK")

    if acceptance_ok:
        print("ALL ACCEPTANCE CRITERIA MET")
    else:
        print("ACCEPTANCE TEST FAILED - investigate AST logic")

    return 1 if total > 0 else 0


# ---------------------------------------------------------------------------
# Check 2 - Phantom-write detection
# ---------------------------------------------------------------------------

FILES_CHANGED_RE = re.compile(r"FILES_CHANGED:\s*(.+)", re.IGNORECASE)
WROTE_RE = re.compile(r"Wrote:\s*(\S+)", re.IGNORECASE)


def extract_claimed_paths(log_path: Path) -> list:
    """Extract claimed file paths from a remediation log.

    Sources:
    - FILES_CHANGED: path1 (existing), path2 (created), ...
    - "Wrote: /path/to/file" lines
    """
    claimed = []
    text = log_path.read_text(encoding="utf-8", errors="replace")

    # Match file paths: start with a known dir, contain path chars, end before
    # whitespace, |, comma, or parenthesis
    PATH_TOKEN_RE = re.compile(
        r"(?:engine|overnight|tools|orchestrator|contracts|edge|memory|scripts|tests|docs)/[\w/\.-]+\.\w+"
    )

    for line in text.splitlines():
        m = FILES_CHANGED_RE.search(line)
        if m:
            raw_paths = m.group(1)
            # Split by comma, then extract clean path tokens from each part
            for part in raw_paths.split(","):
                part = part.strip()
                # Remove parenthetical notes
                part = re.sub(r"\s*\([^)]*\)", "", part).strip()
                # Extract only valid path tokens
                for tok in PATH_TOKEN_RE.findall(part):
                    if tok not in claimed:
                        claimed.append(tok)
            continue

        m2 = WROTE_RE.search(line)
        if m2:
            tok = m2.group(1).strip()
            if tok not in claimed:
                claimed.append(tok)
            continue

    return claimed


def run_phantom_write_check(log_path: Path, root: Path, json_output: bool = False) -> int:
    """Execute Check 2. Returns exit code (0 = clean, 1 = findings)."""
    if not log_path.exists():
        print(f"Log file not found: {log_path}")
        return 2

    claimed = extract_claimed_paths(log_path)
    results = []
    missing_count = 0

    for claim in claimed:
        claim_path = root / claim
        exists = claim_path.exists()
        results.append({
            "claimed_path": claim,
            "exists": exists,
            "status": "PRESENT" if exists else "MISSING",
        })
        if not exists:
            missing_count += 1

    if json_output:
        print(json.dumps({
            "check": "phantom-write-detection",
            "log_file": str(log_path),
            "total_claimed": len(claimed),
            "missing": missing_count,
            "present": len(claimed) - missing_count,
            "results": results,
        }, indent=2))
    else:
        print(f"Phantom-write detection: {len(claimed)} claimed path(s)")
        print(f"  PRESENT: {len(claimed) - missing_count}")
        print(f"  MISSING: {missing_count}")
        for r in results:
            mark = "OK" if r["exists"] else "MISSING"
            print(f"  [{mark}] {r['claimed_path']} - {r['status']}")

    return 1 if missing_count > 0 else 0


# ---------------------------------------------------------------------------
# Check 3 - Claim-vs-diff cross-check
# ---------------------------------------------------------------------------

NO_OP_PATTERNS = [
    re.compile(r"no\s+source\s+edits", re.IGNORECASE),
    re.compile(r"no\s+changes\s+needed", re.IGNORECASE),
    re.compile(r"already\s+present", re.IGNORECASE),
    re.compile(r"already\s+implemented", re.IGNORECASE),
    re.compile(r"no-op", re.IGNORECASE),
]


def extract_no_op_claims(log_path: Path) -> list:
    """Find files the log describes as already present / no changes needed."""
    claimed = []
    text = log_path.read_text(encoding="utf-8", errors="replace")

    for line in text.splitlines():
        if not any(p.search(line) for p in NO_OP_PATTERNS):
            continue
        path_matches = re.findall(
            r"(?:engine|overnight|tools|orchestrator|contracts|edge|memory|scripts|tests|docs)/[\w/\.-]+\.\w+",
            line,
        )
        for p in path_matches:
            claimed.append(p)

    return claimed


def run_claim_vs_diff_check(log_path: Path, root: Path, git_ref: str = "HEAD", json_output: bool = False) -> int:
    """Execute Check 3. Returns exit code (0 = clean, 1 = findings)."""
    if not log_path.exists():
        print(f"Log file not found: {log_path}")
        return 2

    claimed = extract_no_op_claims(log_path)
    false_noops = []

    for claim in claimed:
        claim_path = root / claim
        if not claim_path.exists():
            continue

        try:
            diff_stat = subprocess.check_output(
                ["git", "diff", "--stat", git_ref, "--", claim],
                cwd=root,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except subprocess.CalledProcessError:
            diff_stat = ""

        try:
            git_log = subprocess.check_output(
                ["git", "log", "--oneline", "-3", "--", claim],
                cwd=root,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except subprocess.CalledProcessError:
            git_log = ""

        if diff_stat or git_log:
            false_noops.append({
                "claimed_file": claim,
                "diff_stat": diff_stat,
                "git_log": git_log,
            })

    if json_output:
        print(json.dumps({
            "check": "claim-vs-diff-cross-check",
            "log_file": str(log_path),
            "git_ref": git_ref,
            "no_op_claims_checked": len(claimed),
            "false_no_ops": len(false_noops),
            "results": false_noops,
        }, indent=2))
    else:
        print(f"Claim-vs-diff cross-check: {len(claimed)} no-op claim(s) checked")
        print(f"  FALSE-NO-OP: {len(false_noops)}")
        for r in false_noops:
            print(f"  [FALSE-NO-OP] {r['claimed_file']} - claimed no-op but git shows changes")
            if r["diff_stat"]:
                for line in r["diff_stat"].splitlines():
                    print(f"     diff: {line}")
            if r["git_log"]:
                for line in r["git_log"].splitlines():
                    print(f"     log:  {line}")

    return 1 if len(false_noops) > 0 else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Deterministic verification gate for agent-claimed remediation work.",
    )
    parser.add_argument("--ast-scan", action="store_true",
                        help="Run AST swallow scan for pass-only except handlers")
    parser.add_argument("--log", type=str,
                        help="Path to remediation log file (for checks 2 and 3)")
    parser.add_argument("--check-claims", action="store_true",
                        help="Run phantom-write detection on --log")
    parser.add_argument("--cross-check", action="store_true",
                        help="Run claim-vs-diff cross-check on --log")
    parser.add_argument("--git-ref", default="HEAD",
                        help="Git reference for cross-check (default: HEAD)")
    parser.add_argument("--all", action="store_true",
                        help="Run all checks (requires --log for checks 2 & 3)")
    parser.add_argument("--json", action="store_true",
                        help="Emit machine-readable JSON output")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    if not any([args.ast_scan, args.check_claims, args.cross_check, args.all]):
        print("No check specified. Use --ast-scan, --check-claims, --cross-check, or --all.")
        print("Exit code 2 = usage error.")
        return 2

    if args.all and not args.log:
        print("--all requires --log for checks 2 and 3.")
        return 2

    if (args.check_claims or args.cross_check) and not args.log:
        print("--check-claims and --cross-check require --log.")
        return 2

    log_path = Path(args.log) if args.log else None

    # Ensure UTF-8 output on Windows (cp1252 cannot encode some Unicode)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception as e:
        logger.warning("Failed to reconfigure stdout encoding: %s", e)

    exit_code = 0
    results_summary = []

    if args.ast_scan or args.all:
        print("=" * 60)
        print("CHECK 1 - AST swallow scan")
        print("=" * 60)
        rc = run_ast_swallow_scan(ROOT, json_output=args.json)
        results_summary.append(("ast-swallow-scan", rc))
        exit_code = max(exit_code, rc)
        print()

    if args.check_claims or args.all:
        print("=" * 60)
        print("CHECK 2 - Phantom-write detection")
        print("=" * 60)
        rc = run_phantom_write_check(log_path, ROOT, json_output=args.json)
        results_summary.append(("phantom-write-detection", rc))
        exit_code = max(exit_code, rc)
        print()

    if args.cross_check or args.all:
        print("=" * 60)
        print("CHECK 3 - Claim-vs-diff cross-check")
        print("=" * 60)
        rc = run_claim_vs_diff_check(log_path, ROOT, git_ref=args.git_ref, json_output=args.json)
        results_summary.append(("claim-vs-diff-cross-check", rc))
        exit_code = max(exit_code, rc)

    if not args.json:
        print()
        print("=" * 60)
        print("SUMMARY")
        print("=" * 60)
        for name, rc in results_summary:
            status = "PASS" if rc == 0 else "FINDINGS"
            print(f"  {name}: {status}")
        print(f"Overall exit code: {exit_code}")

    return exit_code


if __name__ == "__main__":
    sys.exit(main())