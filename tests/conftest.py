"""Pytest configuration and shared fixtures for the secops-ai-lab test suite."""
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line(
        "markers", "linux_only: mark test as requiring Linux (AF_UNIX sockets, etc.)"
    )


@pytest.fixture
def skip_if_not_linux():
    """Skip the test if not running on Linux."""
    if sys.platform != "linux":
        pytest.skip("Test requires Linux (AF_UNIX sockets not available on this platform)")


@pytest.fixture(autouse=True)
def neutralize_time_sleep():
    """Prevent tests from hanging on time.sleep (e.g. 65s rate limit sleeps)."""
    with patch("time.sleep", return_value=None):
        yield


@pytest.fixture(autouse=True)
def neutralize_network():
    """Prevent tests from making real HTTP requests."""
    mock_session = MagicMock()
    mock_session.request.return_value = MagicMock(status_code=200, json=lambda: {})
    with patch("requests.Session", return_value=mock_session, create=True), \
         patch("requests.get", return_value=MagicMock(status_code=200, json=lambda: {}), create=True), \
         patch("requests.post", return_value=MagicMock(status_code=200, json=lambda: {}), create=True):
        yield
