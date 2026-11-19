"""
Local Aider development-worker adapter.

Aider is an implementation worker only:
- Receives an explicitly bounded file set.
- Runs only from a clean Git worktree.
- Must not create the authoritative Git commit.
- May stage files internally, but staging is never trusted.
- The adapter captures the complete HEAD -> working-tree delta.
- Any path outside the explicit allowlist is a hard rejection.
- Validation, quorum, safety gates, tests, canary, and Git governance
  remain outside this module.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
import logging
import os
from pathlib import Path
from engine.aider_sandbox import build_aider_sandbox_command
from engine.development_budget_broker import DevelopmentBudgetBrokerContext
from engine.observability import (
    configure_structured_logging,
    correlation_context,
    get_correlation_id,
    logger as obs_logger,
    record_llm_call,
    record_sandbox_spawn,
)
from engine.openrouter_catalog import validate_openrouter_model_allowed
from overnight.budget_manager import APIBudgetManager
import shutil
import subprocess
import time
import uuid
from typing import Sequence

from engine.git_isolation import run_in_worktree


logger = logging.getLogger(__name__)


DEFAULT_OLLAMA_API_BASE = "http://127.0.0.1:11434"
DEFAULT_MODEL = "ollama_chat/qwen2.5-coder:3b"
DEFAULT_TIMEOUT = 300

AIDER_BUDGET_SHIM = Path(__file__).with_name("aider_budget_shim.py")


_PROVIDER_FAILURE_MARKERS = (
    "401",
    "403",
    "429",
    "authentication",
    "unauthorized",
    "forbidden",
    "rate limit",
    "rate-limit",
    "quota",
    "budget exhausted",
    "budget denied",
    "provider unavailable",
    "service unavailable",
    "connection",
    "connecterror",
    "connectionerror",
    "timed out",
    "timeout",
    "model not found",
    "does not exist",
    "api error",
    "api request",
    "cloud request blocked",
    "budget broker unavailable",
    "budget control failure",
    "no api key supplied",
)


def _provider_failure_observed(
    *,
    stdout: str,
    stderr: str,
) -> bool:
    """Detect provider/inference failures even when Aider exits 0."""

    text = f"{stdout}\n{stderr}".lower()
    return any(marker in text for marker in _PROVIDER_FAILURE_MARKERS)



def _as_text(value: str | bytes | None) -> str:
    """Normalize subprocess output to a string."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)

CLOUD_PROVIDER_BY_MODEL_PREFIX = {
    "openrouter/": "openrouter",
    "gemini/": "gemini",
}


FAILURE_CLASS_PROVIDER = "PROVIDER"
FAILURE_CLASS_TERMINAL = "TERMINAL"
FAILURE_CLASS_WORKER = "WORKER"


def _provider_from_model(model: str) -> str | None:
    for prefix, provider in CLOUD_PROVIDER_BY_MODEL_PREFIX.items():
        if model.startswith(prefix):
            return provider
    return None


# Explicitly recognized Aider-only ephemeral artifacts.
# Anything else outside the orchestrator allowlist remains unauthorized.
AIDER_ARTIFACT_NAMES = frozenset({
    ".aider.chat.history.md",
    ".aider.input.history",
})
AIDER_ARTIFACT_DIRS = frozenset({
    ".aider.tags.cache.v4",
})


@dataclass(frozen=True)
class AiderWorkerResult:
    success: bool
    changed_files: tuple[str, ...]
    diff: str
    stdout: str
    stderr: str
    returncode: int
    reason: str

    model_name: str = ""
    prompt_hash: str = ""
    failure_class: str = FAILURE_CLASS_WORKER


def _repo_root() -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
        check=True,
    )
    return Path(result.stdout.strip()).resolve()


def _resolve_bounded_files(
    repo_root: Path,
    files: Sequence[str | Path],
) -> list[Path]:
    if not files:
        raise ValueError("At least one bounded worker file is required.")

    resolved: list[Path] = []

    for item in files:
        candidate = (repo_root / item).resolve()

        try:
            candidate.relative_to(repo_root)
        except ValueError as exc:
            raise ValueError(
                f"Worker file escapes repository root: {item}"
            ) from exc

        # ALLOW FILE CREATION: Skip existence check so Aider can create new files
        # if not candidate.is_file():
        #     raise FileNotFoundError(
        #         f"Worker file does not exist: {candidate}"
        #     )

        resolved.append(candidate)

    return list(dict.fromkeys(resolved))


def _is_aider_artifact(path: str) -> bool:
    """Return True only for explicitly recognized Aider ephemeral artifacts."""
    parts = Path(path).parts
    if path in AIDER_ARTIFACT_NAMES:
        return True
    return bool(parts and parts[0] in AIDER_ARTIFACT_DIRS)


def _worktree_paths_vs_head(repo_root: Path, allowed_paths: set[str] | None = None) -> tuple[str, ...]:
    """Return every source path changed from the worker baseline.

    Known Aider-only ephemeral artifacts are deliberately excluded.
    """
    tracked = subprocess.run(
        ["git", "diff", "--name-only", "HEAD", "--"],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )

    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )

    paths = set()

    for line in tracked.stdout.splitlines():
        line = line.strip()
        if line and not _is_aider_artifact(line):
            paths.add(line)

    for line in untracked.stdout.splitlines():
        line = line.strip()
        if line and not _is_aider_artifact(line):
            paths.add(line)

    # Explicitly check allowed paths in case they are gitignored (e.g., new file creation)
    if allowed_paths:
        for path in allowed_paths:
            absolute = repo_root / path
            if absolute.exists() and not absolute.is_symlink():
                # Check if it's already tracked in HEAD
                tracked_check = subprocess.run(
                    ["git", "ls-files", "--error-unmatch", "--", path],
                    cwd=repo_root,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                if tracked_check.returncode != 0 and not _is_aider_artifact(path):
                    paths.add(path)

    return tuple(sorted(paths))


def _cleanup_aider_artifacts(repo_root: Path) -> None:
    """Remove only known ephemeral Aider artifacts."""
    for name in AIDER_ARTIFACT_NAMES:
        target = repo_root / name
        try:
            if target.is_file() or target.is_symlink():
                target.unlink()
        except OSError as e:
            logger.warning("suppressed exception: %s", e)

    for name in AIDER_ARTIFACT_DIRS:
        target = repo_root / name
        try:
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
        except OSError as e:
            logger.warning("suppressed exception: %s", e)


def _is_clean_worktree(repo_root: Path, cid: str | None = None) -> bool:
    """Require both tracked and untracked state to be clean."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return False

    if not result.stdout.strip():
        return True

    # Allow known runtime artifacts that don't affect the codebase
    allowed_prefixes = ('proposals/', '.aider', '.worktrees/')
    allowed_exact = {'.env', 'overnight.sh', 'overnight/', '.worktrees'}
    
    dirty_files = []
    for line in result.stdout.splitlines():
        path = line[3:].strip()
        if path in allowed_exact or any(path.startswith(p) for p in allowed_prefixes):
            continue
        dirty_files.append(path)
        
    if dirty_files:
        logger.debug(
            "worktree_not_clean",
            extra={"correlation_id": cid, "dirty_files": dirty_files},
        )
        return False

    return True

def _diff_vs_head(
    repo_root: Path,
    paths: Sequence[str],
    *,
    base_ref: str = "HEAD",
) -> str:
    """Return reviewable diffs for tracked and untracked paths."""
    chunks: list[str] = []

    for path in sorted(paths):
        absolute = repo_root / path

        tracked_check = subprocess.run(
            [
                "git",
                "ls-files",
                "--error-unmatch",
                "--",
                path,
            ],
            cwd=repo_root,
            text=True,
            capture_output=True,
            check=False,
        )

        if tracked_check.returncode == 0:
            result = subprocess.run(
                [
                    "git",
                    "diff",
                    base_ref,
                    "--",
                    path,
                ],
                cwd=repo_root,
                text=True,
                capture_output=True,
                check=False,
            )

            if result.returncode != 0:
                raise RuntimeError(
                    f"git diff failed for tracked path {path}: "
                    f"{result.stderr.strip()}"
                )

            if result.stdout:
                chunks.append(result.stdout)

            continue

        if not absolute.exists():
            continue

        result = subprocess.run(
            [
                "git",
                "diff",
                "--no-index",
                "--",
                "/dev/null",
                path,  # Use relative path so git apply works from repo root
            ],
            cwd=repo_root,
            text=True,
            capture_output=True,
            check=False,
        )

        if result.returncode not in (0, 1):
            raise RuntimeError(
                f"git diff --no-index failed for untracked path {path}: "
                f"{result.stderr.strip()}"
            )

        if result.stdout:
            chunks.append(result.stdout)

    return "".join(chunks)


def run_aider_worker(
    prompt: str,
    files: Sequence[str | Path],
    *,
    model: str = DEFAULT_MODEL,
    api_base: str = DEFAULT_OLLAMA_API_BASE,
    timeout: int = 300,
    provider_name: str | None = None,
    api_key_env: str | None = None,
) -> AiderWorkerResult:
    """Run Aider as a bounded, non-committing implementation worker."""
    configure_structured_logging()
    cid = get_correlation_id()
    logger.info(
        "aider_worker_start",
        extra={"correlation_id": cid, "model": model, "provider": provider_name,
               "timeout": timeout, "file_count": len(files)},
    )

    # PHASE 1: SCOPED FIX MODE (relaxed from strict Scope Shrinker)
    # Allow focused, single-issue fixes while preventing massive rewrites.

    if not prompt or not prompt.strip():
        return AiderWorkerResult(
            success=False,
            changed_files=(),
            diff="",
            stdout="",
            stderr="",
            returncode=-1,
            reason="Worker prompt is empty.",
        )

    scope_shrinker_directive = (
        "\n\n[SYSTEM DIRECTIVE: FOCUSED FIX MODE]\n"
        "You must make ONLY the specific fix requested in the issue description below.\n"
        "Rules:\n"
        "1. Fix ONLY the one issue described. Do not refactor unrelated code.\n"
        "2. Keep changes minimal and focused on the described problem.\n"
        "3. Preserve existing imports, function signatures, and module structure.\n"
        "4. If the fix requires changing more than 30 lines, make the minimal version.\n"
        "5. If you cannot make a safe, minimal fix, make NO CHANGES.\n"
        "----------------------------------------------------------------\n\n"
    )
    prompt = scope_shrinker_directive + prompt

    if timeout <= 0:
        return AiderWorkerResult(
            success=False,
            changed_files=(),
            diff="",
            stdout="",
            stderr="",
            returncode=-1,
            reason="Worker timeout must be positive.",
        )

    repo_root = _repo_root()

    # Safety invariant: the canonical developer checkout must start clean.
    # Aider itself never receives the canonical checkout as its cwd.
    if not _is_clean_worktree(repo_root, cid):
        return AiderWorkerResult(
            success=False,
            changed_files=(),
            diff="",
            stdout="",
            stderr="",
            returncode=-1,
            reason="Worker repository must start from a clean worktree.",
        )

    bounded_files = _resolve_bounded_files(repo_root, files)
    allowed = {
        str(path.relative_to(repo_root))
        for path in bounded_files
    }

    aider = shutil.which("aider")
    if not aider:
        return AiderWorkerResult(
            success=False,
            changed_files=(),
            diff="",
            stdout="",
            stderr="",
            returncode=127,
            reason="Aider executable not found on PATH.",
        )

    relative_files = sorted(allowed)

    selected_provider = provider_name or _provider_from_model(model)

    api_key = None
    if api_key_env:
        api_key = os.environ.get(api_key_env, "").strip()
        if not api_key:
            return AiderWorkerResult(
                success=False,
                changed_files=(),
                diff="",
                stdout="",
                stderr="",
                returncode=126,
                reason=(
                    "Required development credential is missing: "
                    + api_key_env
                ),
                model_name=model,
            )

    if selected_provider in {"openrouter", "gemini"} and not api_key_env:
        raise RuntimeError(
            "Cloud Aider worker attempts require an explicit api_key_env."
        )

    if selected_provider == "openrouter":
        if not validate_openrouter_model_allowed(
            model,
            api_key=api_key,
            environ={
                "SOC_AUTOPILOT_DEVELOPMENT_FREE_ONLY": os.environ.get(
                    "SOC_AUTOPILOT_DEVELOPMENT_FREE_ONLY", ""
                ),
            },
        ):
            return AiderWorkerResult(
                success=False,
                changed_files=(),
                diff="",
                stdout="",
                stderr="",
                returncode=126,
                reason=(
                    "OpenRouter model is not permitted by the current "
                    "development provider policy."
                ),
                model_name=model,
            )

    budget_context = (
        DevelopmentBudgetBrokerContext(
            APIBudgetManager(),
            allowed_provider=selected_provider,
            allowed_model=model,
        )
        if selected_provider is not None
        else nullcontext(None)
    )

    # Minimal environment: do not leak secrets (API keys, tokens, etc.) to the aider subprocess.
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "OLLAMA_API_BASE": api_base,
    }
    # Preserve only non-secret variables that aider may need.
    for key in ("LANG", "LC_ALL", "USER", "LOGNAME"):
        if key in os.environ:
            env[key] = os.environ[key]

    # Aider command is constructed only after entering the disposable worker worktree.
    branch_name = f"isolated/aider-{uuid.uuid4().hex[:16]}"

    try:
        with run_in_worktree(
            repo_root,
            branch_name,
            base_ref="HEAD",
        ) as worker_root:

            head_before = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=worker_root,
                text=True,
                capture_output=True,
                check=False,
            )

            if head_before.returncode != 0:
                return AiderWorkerResult(
                    success=False,
                    changed_files=(),
                    diff="",
                    stdout="",
                    stderr=head_before.stderr,
                    returncode=125,
                    reason="Failed closed: could not establish worker HEAD.",
                    model_name=model,
                )

            base_head = head_before.stdout.strip()

            with budget_context as budget_broker:
                command = build_aider_sandbox_command(

                    aider_executable=aider,
                    worker_root=worker_root,
                    model=model,
                    prompt=prompt,
                    relative_files=relative_files,
                    api_base=api_base,
                    api_key_env=api_key_env,
                    api_key=api_key,
                    budget_socket_path=(
                        budget_broker.socket_path
                        if budget_broker is not None
                        else None
                    ),
                    budget_shim_path=(
                        AIDER_BUDGET_SHIM
                        if budget_broker is not None
                        else None
                    ),
                )

                
                # Force non-interactive mode
                if "--yes" not in command and "--yes-all" not in command:
                    command.append("--yes")

                process = None
                reader = None
                try:
                    # ROBUST STREAMING: Threaded read to prevent blocking on stdout, with hard timeout
                    sandbox_start = time.monotonic()
                    process = subprocess.Popen(
                        command,
                        cwd=worker_root,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                    )

                    import queue
                    import threading

                    output_queue = queue.Queue(maxsize=1000)
                    output_lines = []

                    def read_output():
                        try:
                            for line in process.stdout:
                                output_queue.put(line)
                        finally:
                            output_queue.put(None)

                    reader = threading.Thread(target=read_output, daemon=True)
                    reader.start()

                    deadline = time.monotonic() + timeout
                    stream_closed = False

                    while True:
                        while True:
                            try:
                                item = output_queue.get_nowait()
                            except queue.Empty:
                                break

                            if item is None:
                                stream_closed = True
                                continue

                            output_lines.append(item)
                            logger.debug(
                                "aider_live_output",
                                extra={"correlation_id": cid, "output_line": item.rstrip("\n")},
                            )

                        returncode = process.poll()
                        if returncode is not None and stream_closed:
                            break

                        if time.monotonic() >= deadline:
                            # Graceful shutdown: terminate first, then kill if needed.
                            process.terminate()
                            try:
                                process.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                try:
                                    process.wait(timeout=5)
                                except subprocess.TimeoutExpired as e:
                                    logger.warning("suppressed exception: %s", e)  # Process is a zombie; move on
                            
                            while True:
                                try:
                                    item = output_queue.get_nowait()
                                except queue.Empty:
                                    break
                                if item is not None:
                                    output_lines.append(item)
                            
                            raise subprocess.TimeoutExpired(command, timeout, output="".join(output_lines))

                        time.sleep(0.05)  # noqa: intentional-throttle

                    class MockCompleted:
                        pass
                    completed = MockCompleted()
                    completed.stdout = "".join(output_lines)
                    completed.stderr = ""
                    completed.returncode = process.returncode
                    sandbox_elapsed = time.monotonic() - sandbox_start
                    record_sandbox_spawn(sandbox_elapsed, True)
                    logger.info(
                        "aider_worker_sandbox_spawn",
                        extra={"correlation_id": cid,
                               "elapsed_sec": round(sandbox_elapsed, 4),
                               "returncode": process.returncode},
                    )

                except subprocess.TimeoutExpired as exc:
                    sandbox_elapsed = time.monotonic() - sandbox_start
                    record_sandbox_spawn(sandbox_elapsed, False)
                    changed = _worktree_paths_vs_head(worker_root, allowed)
                    _cleanup_aider_artifacts(worker_root)
                    return AiderWorkerResult(
                        success=False,
                        changed_files=changed,
                        diff="",
                        stdout=_as_text(exc.output),
                        stderr="",
                        returncode=124,
                        reason=f"Aider worker timed out after {timeout}s.",
                        model_name=model,
                        failure_class=FAILURE_CLASS_PROVIDER,
                    )
                except OSError as exc:
                    sandbox_elapsed = time.monotonic() - sandbox_start
                    record_sandbox_spawn(sandbox_elapsed, False)
                    return AiderWorkerResult(
                        success=False,
                        changed_files=(),
                        diff="",
                        stdout="",
                        stderr=str(exc),
                        returncode=126,
                        reason=f"Failed to launch Aider: {exc}",
                        model_name=model,
                    )
                finally:
                    # Ensure the Aider subprocess is never left running if an
                    # unexpected exception escapes the streaming loop (resource leak).
                    if process is not None:
                        if process.poll() is None:
                            try:
                                process.terminate()
                                process.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                try:
                                    process.kill()
                                    process.wait(timeout=5)
                                except Exception as e:
                                    logger.warning("suppressed exception: %s", e)
                            except Exception as e:
                                logger.warning("suppressed exception: %s", e)
                        # Close the stdout pipe to avoid leaking the file descriptor.
                        # Join the reader thread first so it is not mid-read
                        # when the pipe is closed (avoids ValueError in the
                        # daemon thread).
                        if reader is not None:
                            reader.join(timeout=2.0)
                        try:
                            if process.stdout is not None:
                                process.stdout.close()
                        except Exception as e:
                            logger.warning("suppressed exception: %s", e)


            head_after = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=worker_root,
                text=True,
                capture_output=True,
                check=False,
            )

            if head_after.returncode != 0:
                return AiderWorkerResult(
                    success=False,
                    changed_files=(),
                    diff="",
                    stdout=completed.stdout,
                    stderr=(
                        completed.stderr
                        + "\n"
                        + head_after.stderr
                    ),
                    returncode=125,
                    reason=(
                        "Aider isolation failed closed: "
                        "could not verify worker HEAD."
                    ),
                    model_name=model,
                )

            if head_after.stdout.strip() != base_head:
                changed_after_commit = _worktree_paths_vs_head(
                    worker_root, allowed
                )

                diff = _diff_vs_head(
                    worker_root,
                    list(changed_after_commit),
                    base_ref=base_head,
                )

                _cleanup_aider_artifacts(worker_root)

                return AiderWorkerResult(
                    success=False,
                    changed_files=changed_after_commit,
                    diff=diff,
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    returncode=125,
                    reason=(
                        "Aider modified Git history; worker commits "
                        "are forbidden."
                    ),
                    model_name=model,
                    failure_class=FAILURE_CLASS_TERMINAL,
                )

            changed = _worktree_paths_vs_head(worker_root, allowed)

            unauthorized = tuple(
                path for path in changed
                if path not in allowed
            )

            if unauthorized:
                diff = _diff_vs_head(worker_root, list(changed), base_ref=base_head)
                _cleanup_aider_artifacts(worker_root)
                return AiderWorkerResult(
                    success=False,
                    changed_files=changed,
                    diff=diff,
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    returncode=completed.returncode,
                    reason=(
                        "Aider modified unauthorized paths: "
                        + ", ".join(unauthorized)
                    ),
                    model_name=model,
                    failure_class=FAILURE_CLASS_TERMINAL,
                )

            if completed.returncode != 0:
                diff = _diff_vs_head(worker_root, list(changed), base_ref=base_head)
                _cleanup_aider_artifacts(worker_root)
                failure_class = (
                    FAILURE_CLASS_PROVIDER
                    if _provider_failure_observed(
                        stdout=_as_text(completed.stdout),
                        stderr=_as_text(completed.stderr),
                    )
                    else FAILURE_CLASS_WORKER
                )
                return AiderWorkerResult(
                    success=False,
                    changed_files=changed,
                    diff=diff,
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    returncode=completed.returncode,
                    reason="Aider exited with a non-zero status.",
                    model_name=model,
                    failure_class=failure_class,
                )

            if not changed:
                completed_stdout = _as_text(completed.stdout)
                completed_stderr = _as_text(completed.stderr)

                if _provider_failure_observed(
                    stdout=completed_stdout,
                    stderr=completed_stderr,
                ):
                    _cleanup_aider_artifacts(worker_root)
                    return AiderWorkerResult(
                        success=False,
                        changed_files=(),
                        diff="",
                        stdout=completed_stdout,
                        stderr=completed_stderr,
                        returncode=completed.returncode,
                        reason=(
                            "Aider provider/inference failure observed "
                            "without a working-tree change."
                        ),
                        model_name=model,
                        failure_class=FAILURE_CLASS_PROVIDER,
                    )

                _cleanup_aider_artifacts(worker_root)
                return AiderWorkerResult(
                    success=False,
                    changed_files=(),
                    diff="",
                    stdout=completed_stdout,
                    stderr=completed_stderr,
                    returncode=completed.returncode,
                    reason="Aider completed but produced no working-tree change.",
                    model_name=model,
                    failure_class=FAILURE_CLASS_TERMINAL,
                )

            diff = _diff_vs_head(worker_root, list(changed), base_ref=base_head)

            if not diff.strip():
                _cleanup_aider_artifacts(worker_root)
                return AiderWorkerResult(
                    success=False,
                    changed_files=changed,
                    diff="",
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    returncode=completed.returncode,
                    reason="Changed paths detected but no diff was produced.",
                    model_name=model,
                    failure_class=FAILURE_CLASS_TERMINAL,
                )

            _cleanup_aider_artifacts(worker_root)

            # Check for provider failures even when aider exits 0 and modifies files.
            # Aider may exit 0 while still emitting provider errors (rate limits, quota, etc.).
            _provider_stdout = _as_text(completed.stdout)
            _provider_stderr = _as_text(completed.stderr)
            if _provider_failure_observed(
                stdout=_provider_stdout,
                stderr=_provider_stderr,
            ):
                return AiderWorkerResult(
                    success=False,
                    changed_files=changed,
                    diff=diff,
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    returncode=completed.returncode,
                    reason=(
                        "Aider provider/inference failure observed in output "
                        "despite zero exit code."
                    ),
                    model_name=model,
                    failure_class=FAILURE_CLASS_PROVIDER,
                )

            return AiderWorkerResult(
                success=True,
                changed_files=changed,
                diff=diff,
                stdout=completed.stdout,
                stderr=completed.stderr,
                returncode=completed.returncode,
                reason="Aider produced an allowlisted working-tree proposal in isolation.",
                model_name=model,
            )
    except Exception as exc:
        logger.error(
            "aider_worker_failed",
            extra={"correlation_id": cid,
                   "exception_type": type(exc).__name__,
                   "exception_message": str(exc)},
            exc_info=True,
        )
        return AiderWorkerResult(
            success=False,
            changed_files=(),
            diff="",
            stdout="",
            stderr=str(exc),
            returncode=125,
            reason=f"Aider isolation failed closed: {exc}",
            model_name=model,
        )
