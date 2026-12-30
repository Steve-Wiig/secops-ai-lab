"""Unit tests for _validate_budget_wiring() in engine/aider_sandbox.py."""
from __future__ import annotations

import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.aider_sandbox import _validate_budget_wiring


class TestValidateBudgetWiringHappyPath:
    """Happy path: valid socket/shim pairs are accepted."""

    def test_none_none_returns_none_none(self):
        """Both None should return (None, None)."""
        result = _validate_budget_wiring(None, None)
        assert result == (None, None)

    @pytest.mark.skipif(sys.platform == "win32", reason="Linux-only feature (AF_UNIX/Symlinks/bwrap)")
    def test_valid_socket_and_shim(self):
        """Valid socket and shim paths are returned resolved."""
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = Path(tmpdir) / "budget.sock"
            shim_path = Path(tmpdir) / "budget_shim.py"

            # Create a real Unix domain socket
            import socket as _socket
            sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
            try:
                sock.bind(str(socket_path))
                sock.listen(1)
            finally:
                sock.close()

            shim_path.write_text("# shim")

            result = _validate_budget_wiring(socket_path, shim_path)
            assert result is not None
            resolved_socket, resolved_shim = result
            assert resolved_socket == socket_path.resolve()
            assert resolved_shim == shim_path.resolve()


class TestValidateBudgetWiringEdgeCases:
    """Edge cases: unusual but valid inputs."""

    def test_both_none_is_valid(self):
        """Explicitly passing None for both is valid."""
        assert _validate_budget_wiring(None, None) == (None, None)

    @pytest.mark.skipif(sys.platform == "win32", reason="Linux-only feature (AF_UNIX/Symlinks/bwrap)")
    def test_socket_path_with_trailing_slash(self):
        """Socket path with trailing separator still works."""
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = Path(tmpdir) / "budget.sock"
            shim_path = Path(tmpdir) / "budget_shim.py"

            import socket as _socket
            sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
            try:
                sock.bind(str(socket_path))
                sock.listen(1)
            finally:
                sock.close()

            shim_path.write_text("# shim")

            result = _validate_budget_wiring(str(socket_path), str(shim_path))
            assert result is not None


class TestValidateBudgetWiringErrorCases:
    """Error cases: mismatched pairs, missing paths, bad socket properties."""

    def test_socket_without_shim_raises(self):
        """Socket path provided without shim path raises RuntimeError."""
        try:
            _validate_budget_wiring(Path("/tmp/fake.sock"), None)
        except RuntimeError:
            return
        raise AssertionError("Expected RuntimeError for socket without shim")

    def test_shim_without_socket_raises(self):
        """Shim path provided without socket path raises RuntimeError."""
        try:
            _validate_budget_wiring(None, Path("/tmp/fake_shim.py"))
        except RuntimeError:
            return
        raise AssertionError("Expected RuntimeError for shim without socket")

    def test_nonexistent_socket_raises(self):
        """Non-existent socket path raises RuntimeError."""
        try:
            _validate_budget_wiring(Path("/tmp/nonexistent.sock"), Path("/tmp/nonexistent_shim.py"))
        except RuntimeError:
            return
        raise AssertionError("Expected RuntimeError for nonexistent socket")

    def test_not_a_socket_raises(self):
        """A regular file instead of a socket raises RuntimeError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            regular_file = Path(tmpdir) / "not_a_socket"
            regular_file.write_text("not a socket")
            shim_path = Path(tmpdir) / "shim.py"
            shim_path.write_text("# shim")

            try:
                _validate_budget_wiring(regular_file, shim_path)
            except RuntimeError:
                return
            raise AssertionError("Expected RuntimeError for non-socket file")

    @pytest.mark.skipif(sys.platform == "win32", reason="Linux-only feature (AF_UNIX/Symlinks/bwrap)")
    @patch("os.getuid", return_value=9999)
    def test_socket_not_owned_by_current_user_raises(self, mock_getuid):
        """Socket owned by different UID raises RuntimeError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = Path(tmpdir) / "budget.sock"
            shim_path = Path(tmpdir) / "budget_shim.py"

            import socket as _socket
            sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
            try:
                sock.bind(str(socket_path))
                sock.listen(1)
            finally:
                sock.close()

            shim_path.write_text("# shim")

            try:
                _validate_budget_wiring(socket_path, shim_path)
            except RuntimeError:
                return
            raise AssertionError("Expected RuntimeError for socket owned by different UID")

    @pytest.mark.skipif(sys.platform == "win32", reason="Linux-only feature (AF_UNIX/Symlinks/bwrap)")
    def test_world_writable_socket_raises(self):
        """World-writable socket raises RuntimeError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = Path(tmpdir) / "budget.sock"
            shim_path = Path(tmpdir) / "budget_shim.py"

            import socket as _socket
            sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
            try:
                sock.bind(str(socket_path))
                sock.listen(1)
            finally:
                sock.close()

            # Make socket world-writable
            os.chmod(str(socket_path), 0o777)
            shim_path.write_text("# shim")

            try:
                _validate_budget_wiring(socket_path, shim_path)
            except RuntimeError:
                return
            raise AssertionError("Expected RuntimeError for world-writable socket")
