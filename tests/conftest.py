"""Pytest configuration and shared fixtures for the secops-ai-lab test suite."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


# ---------------------------------------------------------------------------
# Pytest marker registration
# ---------------------------------------------------------------------------

def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line(
        "markers", "linux_only: mark test as requiring Linux (AF_UNIX sockets, etc.)"
    )


# ---------------------------------------------------------------------------
# Fixture: conditional skip based on platform
# ---------------------------------------------------------------------------

import pytest  # noqa: E402


@pytest.fixture
def skip_if_not_linux():
    """Skip the test if not running on Linux.

    Use this fixture in tests that require Linux-specific features
    such as AF_UNIX domain sockets.
    """
    if sys.platform != "linux":
        pytest.skip("Test requires Linux (AF_UNIX sockets not available on this platform)")
