"""End-to-end test for propose_code.py → dispatch_development_worker →
aider_worker → DevelopmentCandidate flow with mocked LLM.

Covers:
- dispatch_development_worker() returns accepted result with mocked worker
- DevelopmentCandidate.from_diff() builds candidate from worker result
- Full flow mirrors scripts/propose_code.py stages 1-2
"""
from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Inject a fake fcntl module so the import chain (dispatch → aider_worker →
# budget_broker → budget_manager → fcntl) works on Windows where fcntl is
# unavailable. This is test-only; production runs on Linux.
if "fcntl" not in sys.modules:
    sys.modules["fcntl"] = types.ModuleType("fcntl")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.development_candidate import DevelopmentCandidate  # noqa: E402
from engine.development_worker_dispatch import (  # noqa: E402
    DevelopmentWorkerDispatchResult,
    DevelopmentWorkerRequest,
    dispatch_development_worker,
)
from engine.aider_development_worker import AiderWorkerResult  # noqa: E402


def _fake_aider_result() -> AiderWorkerResult:
    return AiderWorkerResult(
        success=True,
        changed_files=("src/foo.py",),
        diff="diff --git a/src/foo.py b/src/foo.py\nnew file mode 100644\n--- /dev/null\n+++ b/src/foo.py\n@@ -0,0 +1,3 @@\n+print('hello')\n",
        stdout="",
        stderr="",
        returncode=0,
        reason="Aider produced a proposal.",
        model_name="ollama_chat/qwen2.5-coder:3b",
    )


def test_dispatch_development_worker_accepted_with_mocked_worker():
    """dispatch_development_worker() returns accepted result when mocked
    aider worker succeeds. Mirrors stage 1 of propose_code.py."""
    request = DevelopmentWorkerRequest(
        prompt="Add a hello function to src/foo.py",
        files=("src/foo.py",),
        backend="aider",
        model="ollama_chat/qwen2.5-coder:3b",
        timeout=60,
    )

    with patch(
        "engine.development_worker_dispatch.run_aider_worker",
        return_value=_fake_aider_result(),
    ) as mock_worker:
        result = dispatch_development_worker(request)

    assert isinstance(result, DevelopmentWorkerDispatchResult)
    assert result.accepted_for_review is True
    assert result.worker_result is not None
    assert result.worker_result.success is True
    assert result.worker_result.changed_files == ("src/foo.py",)
    mock_worker.assert_called_once()


def test_dispatch_development_worker_rejected_on_worker_failure():
    """dispatch_development_worker() returns rejected result when mocked
    aider worker fails."""
    request = DevelopmentWorkerRequest(
        prompt="Do something",
        files=("src/foo.py",),
        backend="aider",
        model="ollama_chat/qwen2.5-coder:3b",
        timeout=60,
    )

    failed = AiderWorkerResult(
        success=False,
        changed_files=(),
        diff="",
        stdout="",
        stderr="provider timeout",
        returncode=1,
        reason="provider timeout",
        model_name="ollama_chat/qwen2.5-coder:3b",
    )

    with patch(
        "engine.development_worker_dispatch.run_aider_worker",
        return_value=failed,
    ):
        result = dispatch_development_worker(request)

    assert result.accepted_for_review is False
    assert result.worker_result.success is False


def test_development_candidate_from_worker_result():
    """DevelopmentCandidate.from_diff() builds a valid candidate from a
    worker result, mirroring stage 2 of propose_code.py."""
    worker_result = _fake_aider_result()

    candidate = DevelopmentCandidate.from_diff(
        candidate_id="prop-test123",
        base_commit="HEAD",
        diff_text=worker_result.diff,
        changed_files=list(worker_result.changed_files),
        generator_worker_id="aider-aider-ollama_chat/qwen2.5-coder:3b",
    )

    assert candidate.candidate_id == "prop-test123"
    assert candidate.base_commit == "HEAD"
    assert candidate.diff_sha256 == __import__("hashlib").sha256(
        worker_result.diff.encode("utf-8")
    ).hexdigest()
    assert candidate.changed_files == ["src/foo.py"]
    assert candidate.verify_diff_integrity(worker_result.diff) is True


def test_development_candidate_integrity_detects_tampering():
    """verify_diff_integrity() returns False if diff was modified after
    candidate creation."""
    worker_result = _fake_aider_result()
    candidate = DevelopmentCandidate.from_diff(
        candidate_id="prop-tamper",
        base_commit="HEAD",
        diff_text=worker_result.diff,
        changed_files=list(worker_result.changed_files),
        generator_worker_id="aider-test",
    )

    assert candidate.verify_diff_integrity("diff --git tampered\n") is False
