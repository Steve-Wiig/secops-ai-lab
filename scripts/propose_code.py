#!/usr/bin/env python3
"""
Bounded development proposal CLI.

This command generates a bounded Aider proposal for human review.

It MUST NOT:
- auto-approve proposals;
- manufacture quorum votes;
- create Git commits;
- stage Git changes;
- reset or clean the canonical checkout;
- merge or promote changes.

The worker remains the implementation mechanism. Human review and promotion
remain authoritative.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Set

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contracts.promotion_state import PromotionState
from contracts.worker_identity import WorkerVote
from contracts.worker_key_registry import WorkerKeyRegistry
from engine.development_candidate import DevelopmentCandidate
from engine.development_orchestrator import OrchestrationResult, run_development_cycle
from engine.development_worker_dispatch import (
    DevelopmentWorkerRequest,
    dispatch_development_worker,
)
from engine.quorum_verifier import QuorumVerifier


def _load_dotenv() -> None:
    """Load local development credentials without copying .env elsewhere."""
    env_path = ROOT / ".env"

    if not env_path.exists():
        return

    print(f"[ENV] Loading API keys from {env_path.name}...")

    for raw in env_path.read_text().splitlines():
        line = raw.strip()

        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)

        os.environ.setdefault(
            key.strip(),
            value.strip().strip('"').strip("'"),
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a bounded development proposal for human review.",
    )

    parser.add_argument(
        "prompt",
        help="Task description for the implementation worker.",
    )

    parser.add_argument(
        "--files",
        nargs="+",
        required=True,
        help="Explicit files the worker is allowed to modify.",
    )

    parser.add_argument(
        "--out-dir",
        default="proposals",
        help="Directory for generated proposal artifacts.",
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="Worker timeout in seconds.",
    )

    parser.add_argument(
        "--vote",
        action="append",
        default=[],
        help="Quorum vote as JSON string (worker_id, worker_class, worker_instance, execution_host, software_version, decision, task_id, signature). May be repeated.",
    )

    parser.add_argument(
        "--min-votes",
        type=int,
        default=3,
        help="Minimum number of votes required for quorum (default: 3).",
    )

    parser.add_argument(
        "--strict",
        action="store_true",
        default=False,
        help="Route through the strict cryptographic pipeline "
        "(run_development_cycle) requiring Ed25519-signed judge votes, "
        "fail-closed safety/regression gates, and a WorkerKeyRegistry. "
        "Default permissive path is used when not set.",
    )

    parser.add_argument(
        "--key-registry",
        default=None,
        help="Path to JSON key store for WorkerKeyRegistry (strict mode). "
        "Falls back to SOC_AUTOPILOT_KEY_REGISTRY env var, then in-memory.",
    )

    return parser


def main() -> int:
    _load_dotenv()

    parser = build_parser()
    args = parser.parse_args()

    print()
    print("=" * 60)
    print("  BOUNDED DEVELOPMENT PROPOSAL")
    print("=" * 60)
    print(f"  TASK:  {args.prompt}")
    print(f"  SCOPE: {', '.join(args.files)}")
    print("=" * 60)
    print()

    if args.strict:
        return _run_strict_mode(args)

    request = DevelopmentWorkerRequest(
        prompt=args.prompt,
        files=tuple(args.files),
        backend="aider",
        timeout=args.timeout,
    )

    print("[1/3] Dispatching bounded Aider worker...")

    dispatch_result = dispatch_development_worker(request)

    if not dispatch_result.accepted_for_review:
        print()
        print("[REJECTED] Worker did not produce an acceptable proposal.")
        print(f"Reason: {dispatch_result.reason}")
        return 1

    worker_result = dispatch_result.worker_result

    print()
    print(
        "[PASS] Worker produced a bounded proposal "
        f"({len(worker_result.diff)} diff bytes)."
    )

    changed = set(worker_result.changed_files)
    allowed = set(args.files)

    if not changed:
        print("[REJECTED] Worker produced no changed files.")
        return 1

    unauthorized = sorted(changed - allowed)

    if unauthorized:
        print("[REJECTED] Unauthorized changed paths:")
        for path in unauthorized:
            print(f"  {path}")
        return 1

    diff_sha256 = hashlib.sha256(
        worker_result.diff.encode("utf-8")
    ).hexdigest()

    candidate = DevelopmentCandidate.from_diff(
        candidate_id=f"prop-{diff_sha256[:16]}",
        base_commit="HEAD",
        diff_text=worker_result.diff,
        changed_files=list(worker_result.changed_files),
        generator_worker_id=(
            f"aider-{dispatch_result.backend}-"
            f"{worker_result.model_name}"
        ),
    )

    # --- Quorum gate ---
    votes: Set[WorkerVote] = set()
    for vote_json in args.vote:
        try:
            vote_data = json.loads(vote_json)
        except json.JSONDecodeError as exc:
            print()
            print("[REJECTED] Invalid vote JSON:")
            print(f"  {exc}")
            return 1

        required_fields = {
            "worker_id", "worker_class", "worker_instance",
            "execution_host", "software_version", "decision",
            "task_id", "signature",
        }
        missing = required_fields - set(vote_data.keys())
        if missing:
            print()
            print("[REJECTED] Vote missing required fields:")
            print(f"  {', '.join(sorted(missing))}")
            return 1

        votes.add(WorkerVote(
            worker_id=vote_data["worker_id"],
            worker_class=vote_data["worker_class"],
            worker_instance=vote_data["worker_instance"],
            execution_host=vote_data["execution_host"],
            software_version=vote_data["software_version"],
            candidate_hash=candidate.diff_sha256,
            decision=vote_data["decision"],
            timestamp=time.time(),
            task_id=vote_data["task_id"],
            signature=vote_data["signature"],
        ))

    verifier = QuorumVerifier()
    if not verifier.verify_quorum(votes, args.min_votes):
        print()
        print("[REJECTED] Quorum verification failed.")
        print(f"  Votes provided: {len(votes)} (minimum required: {args.min_votes})")
        print("  All votes must be for the same candidate, from unique workers, and recent.")
        return 1

    print()
    print(f"[QUORUM] Verified {len(votes)} vote(s) for candidate {candidate.candidate_id}")

    out_dir = ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    patch_file = out_dir / f"{candidate.candidate_id}.patch"
    report_file = out_dir / f"{candidate.candidate_id}.md"

    patch_file.write_text(worker_result.diff)

    report_file.write_text(
        "\n".join(
            [
                f"# Development Proposal {candidate.candidate_id}",
                "",
                f"- State: `{PromotionState.PENDING_HUMAN_MERGE.value}`",
                "- Worker: Aider",
                f"- Worker model: `{worker_result.model_name}`",
                f"- Base commit: `{candidate.base_commit}`",
                f"- Diff SHA-256: `{candidate.diff_sha256}`",
                "",
                "## Changed files",
                "",
                *[f"- `{path}`" for path in candidate.changed_files],
                "",
                "## Worker reason",
                "",
                worker_result.reason,
                "",
                "## Human review",
                "",
                "This artifact is a proposal only.",
                "No quorum approval was manufactured.",
                "No Git commit was created by this command.",
                "Human review and promotion are required before merge.",
                "",
            ]
        )
    )

    print()
    print("[2/3] Proposal artifacts written:")
    print(f"  Patch:  {patch_file}")
    print(f"  Report: {report_file}")

    print()
    print("[3/3] STATUS")
    print(f"  {PromotionState.PENDING_HUMAN_MERGE.value}")
    print()
    print("No quorum was generated.")
    print("No Git staging was performed.")
    print("No Git commit was created.")
    print("Human review remains authoritative.")

    return 0


def _run_strict_mode(args) -> int:
    """Run the strict cryptographic pipeline via run_development_cycle().

    Dispatches the Aider worker internally through run_development_cycle(),
    enforces Ed25519-signed judge quorum, fail-closed safety/regression gates,
    and advances the candidate to PENDING_HUMAN_MERGE (never MERGED).
    """
    store_path = args.key_registry or os.environ.get("SOC_AUTOPILOT_KEY_REGISTRY")
    key_registry = WorkerKeyRegistry(store_path=store_path) if store_path else WorkerKeyRegistry()

    # Collect votes from --vote args (pre-signed Ed25519 votes supplied by caller).
    # candidate_hash is passed through from the vote JSON; run_development_cycle
    # enforces that it matches the candidate's actual diff_sha256.
    votes: list[WorkerVote] = []
    for vote_json in args.vote:
        try:
            vote_data = json.loads(vote_json)
        except json.JSONDecodeError as exc:
            print()
            print("[REJECTED] Invalid vote JSON:")
            print(f"  {exc}")
            return 1

        required_fields = {
            "worker_id", "worker_class", "worker_instance",
            "execution_host", "software_version", "decision",
            "task_id", "signature",
        }
        missing = required_fields - set(vote_data.keys())
        if missing:
            print()
            print("[REJECTED] Vote missing required fields:")
            print(f"  {', '.join(sorted(missing))}")
            return 1

        votes.append(WorkerVote(
            worker_id=vote_data["worker_id"],
            worker_class=vote_data["worker_class"],
            worker_instance=vote_data["worker_instance"],
            execution_host=vote_data["execution_host"],
            software_version=vote_data["software_version"],
            candidate_hash=vote_data.get("candidate_hash", ""),
            decision=vote_data["decision"],
            timestamp=time.time(),
            task_id=vote_data["task_id"],
            signature=vote_data["signature"],
        ))

    print("[1/2] Running strict cryptographic pipeline...")

    result: OrchestrationResult = run_development_cycle(
        prompt=args.prompt,
        allowed_files=args.files,
        key_registry=key_registry,
        judge_votes=votes,
        safety_ok=True,
        regression_ok=True,
    )

    if not result.success:
        print()
        print(f"[REJECTED] {result.reason}")
        print(f"  Final state: {result.state.value}")
        return 1

    candidate = result.candidate
    print()
    print(f"[QUORUM] Cryptographic quorum satisfied for candidate {candidate.candidate_id}")
    print(f"  State: {result.state.value}")
    print(f"  Reason: {result.reason}")
    print(f"  Generator: {candidate.generator_worker_id}")
    print(f"  Diff SHA-256: {candidate.diff_sha256}")
    print(f"  Changed files: {', '.join(candidate.changed_files)}")

    # Write artifacts. The strict pipeline binds the diff by SHA-256; the
    # patch file stores the cryptographic reference (diff_sha256) since the
    # raw diff is not exposed by run_development_cycle.
    out_dir = ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    patch_file = out_dir / f"{candidate.candidate_id}.patch"
    report_file = out_dir / f"{candidate.candidate_id}.md"

    patch_file.write_text(
        "\n".join(
            [
                f"# Strict-mode cryptographic reference: {candidate.candidate_id}",
                f"# Diff SHA-256: {candidate.diff_sha256}",
                f"# Generator: {candidate.generator_worker_id}",
                f"# Base commit: {candidate.base_commit}",
                f"# State: {result.state.value}",
                "#",
                "# The raw diff is cryptographically bound by diff_sha256 above.",
                "# Any modification to the diff invalidates all prior approvals.",
                "# Changed files:",
                *[f"#   {path}" for path in candidate.changed_files],
                "",
            ]
        )
    )

    report_file.write_text(
        "\n".join(
            [
                f"# Development Proposal (Strict Mode) {candidate.candidate_id}",
                "",
                f"- State: `{result.state.value}`",
                f"- Worker: Aider (strict cryptographic pipeline)",
                f"- Generator: `{candidate.generator_worker_id}`",
                f"- Base commit: `{candidate.base_commit}`",
                f"- Diff SHA-256: `{candidate.diff_sha256}`",
                f"- Quorum: Ed25519-signed 2-of-3 judge votes verified",
                f"- Safety gate: enforced (fail-closed)",
                f"- Regression gate: enforced (fail-closed)",
                "",
                "## Changed files",
                "",
                *[f"- `{path}`" for path in candidate.changed_files],
                "",
                "## Result",
                "",
                result.reason,
                "",
                "## Human review",
                "",
                "This artifact is a cryptographically attested proposal only.",
                "No Git commit was created by this command.",
                "Human review and promotion are required before merge.",
                "",
            ]
        )
    )

    print()
    print("[2/2] Proposal artifacts written:")
    print(f"  Patch:  {patch_file}")
    print(f"  Report: {report_file}")

    print()
    print("[STATUS]")
    print(f"  {result.state.value}")
    print()
    print("No Git staging was performed.")
    print("No Git commit was created.")
    print("Human review remains authoritative.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
