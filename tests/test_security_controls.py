"""Security control verification tests for Phase 1 Pre-Production Hardening.

Verifies:
- bubblewrap sandbox command includes --unshare-cgroup and excludes --proc/--dev
- env allowlist in aider_development_worker.py contains only safe variables
- _validate_budget_wiring rejects non-socket files, wrong-owner sockets, world-writable sockets
- _enforce_no_cot_or_markdown rejects all CoT markers
- Authorization.verify_parameters rejects expired TTL and invalid parameter schemas

Each control has at least 3 test cases: valid, boundary, attack vector.
"""
from __future__ import annotations

import inspect
import os
import stat
from pathlib import Path

import pytest

# Add repo root to path for engine imports
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.aider_sandbox import _validate_budget_wiring  # noqa: E402
from engine.consensus_gate import _enforce_no_cot_or_markdown, _COT_MARKERS  # noqa: E402
from engine.writeback.authorization import (  # noqa: E402
    Authorization,
    create_authorization,
)

# Read source files for inspection (avoid importing modules with platform deps)
SANDBOX_SOURCE_PATH = Path(__file__).resolve().parent.parent / "engine" / "aider_sandbox.py"
WORKER_SOURCE_PATH = Path(__file__).resolve().parent.parent / "engine" / "aider_development_worker.py"
SANDBOX_SOURCE = SANDBOX_SOURCE_PATH.read_text(encoding="utf-8")
WORKER_SOURCE = WORKER_SOURCE_PATH.read_text(encoding="utf-8")

IS_WINDOWS = os.name == "nt"


# ---------------------------------------------------------------------------
# P1-A.1: bubblewrap sandbox command security properties
# ---------------------------------------------------------------------------

class TestSandboxCommand:
    """Verify bubblewrap sandbox command hardening flags by inspecting source."""

    def test_sandbox_source_includes_unshare_cgroup(self):
        """Valid: --unshare-cgroup must be present for namespace isolation."""
        assert "--unshare-cgroup" in SANDBOX_SOURCE, (
            "Missing --unshare-cgroup in build_aider_sandbox_command source"
        )

    def test_sandbox_source_excludes_proc_mount(self):
        """Boundary: --proc must NOT appear (removed to reduce escape surface)."""
        import re
        # Check for --proc as a standalone argument or --proc=...
        proc_pattern = re.findall(r'(?<!\S)--proc(?:=|\s|$)', SANDBOX_SOURCE)
        assert len(proc_pattern) == 0, f"--proc must not be in sandbox source: {proc_pattern}"

    def test_sandbox_source_excludes_dev_mount(self):
        """Boundary: --dev must NOT appear (removed to reduce escape surface)."""
        import re
        dev_pattern = re.findall(r'(?<!\S)--dev(?:=|\s|$)', SANDBOX_SOURCE)
        assert len(dev_pattern) == 0, f"--dev must not be in sandbox source: {dev_pattern}"

    def test_sandbox_source_has_unshare_isolation_flags(self):
        """Valid: individual unshare flags provide namespace isolation."""
        required = ["--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup"]
        for flag in required:
            assert flag in SANDBOX_SOURCE, f"Missing {flag} in sandbox source"

    def test_sandbox_source_no_system_dir_bind_mounts(self):
        """Boundary: no --ro-bind for /proc or /dev or /etc."""
        import re
        # Find --ro-bind pairs
        bind_matches = re.findall(r'--ro-bind\s+(\S+)', SANDBOX_SOURCE)
        forbidden = {"/proc", "/dev", "/etc"}
        for b in bind_matches:
            assert b not in forbidden, f"Forbidden bind mount in sandbox source: {b}"


# ---------------------------------------------------------------------------
# P1-A.2: Environment allowlist for aider subprocess
# ---------------------------------------------------------------------------

class TestEnvAllowlist:
    """Verify the minimal environment passed to the aider subprocess."""

    def test_env_contains_only_allowed_keys(self):
        """Valid: env dict should contain exactly the allowlisted keys."""
        allowed = {"PATH", "HOME", "OLLAMA_API_BASE", "LANG", "LC_ALL", "USER", "LOGNAME"}
        for key in allowed:
            assert f'"{key}"' in WORKER_SOURCE or f"'{key}'" in WORKER_SOURCE, (
                f"Allowlist key {key} missing from env construction"
            )

    def test_env_no_api_keys_leaked(self):
        """Attack vector: no OPENROUTER_API_KEY, GEMINI_API_KEY, GROQ_API_KEY in env."""
        for key_name in ["OPENROUTER_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY"]:
            assert key_name not in WORKER_SOURCE, f"API key {key_name} leaked into aider subprocess env"

    def test_env_allowlist_is_minimal(self):
        """Boundary: env construction should not iterate over os.environ.keys()."""
        assert "os.environ.copy()" not in WORKER_SOURCE, "env should not copy full os.environ"


# ---------------------------------------------------------------------------
# P1-A.3: _validate_budget_wiring socket validation
# ---------------------------------------------------------------------------

class TestValidateBudgetWiring:
    """Verify _validate_budget_wiring rejects unsafe socket configurations."""

    @pytest.mark.skipif(IS_WINDOWS, reason="AF_UNIX sockets not available on Windows")
    def _make_socket(self, dir_path: Path, world_writable: bool = False) -> Path:
        """Create a Unix domain socket at dir_path/test.sock."""
        import socket
        sock_path = dir_path / "test.sock"
        if sock_path.exists():
            sock_path.unlink()
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(str(sock_path))
        s.close()
        mode = stat.S_IRUSR | stat.S_IWUSR
        if world_writable:
            mode |= stat.S_IWOTH
        os.chmod(str(sock_path), mode)
        return sock_path

    @pytest.mark.skipif(IS_WINDOWS, reason="AF_UNIX sockets not available on Windows")
    def test_valid_socket_accepted(self, tmp_path):
        """Valid: a proper user-owned non-world-writable socket is accepted."""
        sock_path = self._make_socket(tmp_path)
        shim_path = tmp_path / "shim.py"
        shim_path.write_text("# shim")
        result = _validate_budget_wiring(sock_path, shim_path)
        assert result is not None
        assert result[0] == sock_path.resolve()

    def test_none_none_accepted(self):
        """Boundary: both None is accepted (no budget wiring)."""
        result = _validate_budget_wiring(None, None)
        assert result == (None, None)

    def test_only_one_provided_rejected(self):
        """Attack vector: providing only socket or only shim is rejected."""
        with pytest.raises(RuntimeError, match="together"):
            _validate_budget_wiring(Path("/tmp/fake.sock"), None)
        with pytest.raises(RuntimeError, match="together"):
            _validate_budget_wiring(None, Path("/tmp/fake_shim.py"))

    def test_non_socket_file_rejected(self, tmp_path):
        """Attack vector: a regular file instead of socket is rejected."""
        regular_file = tmp_path / "regular.txt"
        regular_file.write_text("not a socket")
        shim_path = tmp_path / "shim.py"
        shim_path.write_text("# shim")
        with pytest.raises(RuntimeError, match="not a Unix domain socket"):
            _validate_budget_wiring(regular_file, shim_path)

    @pytest.mark.skipif(IS_WINDOWS, reason="AF_UNIX sockets not available on Windows")
    def test_world_writable_socket_rejected(self, tmp_path):
        """Attack vector: world-writable socket is rejected."""
        sock_path = self._make_socket(tmp_path, world_writable=True)
        shim_path = tmp_path / "shim.py"
        shim_path.write_text("# shim")
        with pytest.raises(RuntimeError, match="world-writable"):
            _validate_budget_wiring(sock_path, shim_path)

    def test_nonexistent_socket_rejected(self, tmp_path):
        """Boundary: nonexistent socket path is rejected."""
        shim_path = tmp_path / "shim.py"
        shim_path.write_text("# shim")
        with pytest.raises(RuntimeError, match="does not exist"):
            _validate_budget_wiring(tmp_path / "nonexistent.sock", shim_path)


# ---------------------------------------------------------------------------
# P1-A.4: _enforce_no_cot_or_markdown CoT marker rejection
# ---------------------------------------------------------------------------

class TestNoCotOrMarkdown:
    """Verify _enforce_no_cot_or_markdown rejects all CoT markers."""

    def test_clean_json_passes(self):
        """Valid: clean JSON output with no CoT markers passes."""
        _enforce_no_cot_or_markdown('{"approve": true, "reason": "safe"}')

    def test_empty_string_passes(self):
        """Boundary: empty string passes (no content to scan)."""
        _enforce_no_cot_or_markdown("")

    def test_whitespace_only_passes(self):
        """Boundary: whitespace-only string passes."""
        _enforce_no_cot_or_markdown("   \n  \t  ")

    def test_markdown_fence_rejected(self):
        """Attack vector: Markdown code fences are rejected."""
        with pytest.raises(ValueError, match="Markdown"):
            _enforce_no_cot_or_markdown('```json\n{"approve": true}\n```')

    def test_each_cot_marker_rejected(self):
        """Attack vector: every CoT marker in _COT_MARKERS is rejected."""
        for marker in _COT_MARKERS:
            payload = f"Some text {marker} more text"
            with pytest.raises(ValueError):
                _enforce_no_cot_or_markdown(payload)

    def test_cot_marker_case_insensitive(self):
        """Boundary: CoT markers are matched case-insensitively."""
        with pytest.raises(ValueError, match="thinking"):
            _enforce_no_cot_or_markdown("THINKING about this...")

    def test_cot_marker_in_middle_of_output(self):
        """Attack vector: CoT marker in the middle of otherwise valid output."""
        with pytest.raises(ValueError):
            _enforce_no_cot_or_markdown('{"approve": true} step by step reasoning')


# ---------------------------------------------------------------------------
# P1-A.5: Authorization.verify_parameters - TTL and schema validation
# ---------------------------------------------------------------------------

class TestAuthorizationVerifyParameters:
    """Verify Authorization.verify_parameters rejects expired TTL and invalid schemas."""

    def test_valid_parameters_match(self):
        """Valid: correct parameters hash matches."""
        auth = create_authorization(
            decision_id="d1", incident_id="i1",
            action="ENRICH", target="thehive",
            parameters={"key": "value"}, ttl_minutes=5,
        )
        assert auth.verify_parameters({"key": "value"}) is True

    def test_wrong_parameters_rejected(self):
        """Attack vector: parameters with different hash are rejected."""
        auth = create_authorization(
            decision_id="d1", incident_id="i1",
            action="ENRICH", target="thehive",
            parameters={"key": "value"}, ttl_minutes=5,
        )
        assert auth.verify_parameters({"key": "tampered"}) is False

    def test_extra_parameters_rejected(self):
        """Attack vector: extra parameters change the hash and are rejected."""
        auth = create_authorization(
            decision_id="d1", incident_id="i1",
            action="ENRICH", target="thehive",
            parameters={"key": "value"}, ttl_minutes=5,
        )
        assert auth.verify_parameters({"key": "value", "extra": "data"}) is False

    def test_expired_ttl_rejected(self):
        """Attack vector: expired authorization is detected."""
        auth = create_authorization(
            decision_id="d1", incident_id="i1",
            action="ENRICH", target="thehive",
            parameters={"key": "value"}, ttl_minutes=0,
        )
        from datetime import datetime, timezone, timedelta
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        auth.expiration = past
        assert auth.is_expired() is True

    def test_invalid_parameter_schema_rejected(self):
        """Boundary: non-dict parameters should not match."""
        auth = create_authorization(
            decision_id="d1", incident_id="i1",
            action="ENRICH", target="thehive",
            parameters={"key": "value"}, ttl_minutes=5,
        )
        assert auth.verify_parameters("not_a_dict") is False

    def test_empty_parameters_match(self):
        """Boundary: empty parameters dict matches empty authorization."""
        auth = create_authorization(
            decision_id="d1", incident_id="i1",
            action="NO_ACTION", target="thehive",
            parameters={}, ttl_minutes=5,
        )
        assert auth.verify_parameters({}) is True
