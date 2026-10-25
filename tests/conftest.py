"""
Global test fixtures to prevent CI hangs and mock external dependencies.
Injected by Gated Comprehensive Fix Engine.
"""
import pytest
from unittest.mock import patch, MagicMock

@pytest.fixture(autouse=True)
def neutralize_time_sleep():
    """Prevent tests from hanging on time.sleep (e.g., 65s rate limit sleeps)."""
    with patch("time.sleep", return_value=None):
        yield

@pytest.fixture(autouse=True)
def neutralize_network():
    """Prevent tests from making real HTTP requests."""
    # Mock requests.Session and requests.get/post
    mock_session = MagicMock()
    mock_session.request.return_value = MagicMock(status_code=200, json=lambda: {})
    
    with patch("requests.Session", return_value=mock_session), \
         patch("requests.get", return_value=MagicMock(status_code=200, json=lambda: {})), \
         patch("requests.post", return_value=MagicMock(status_code=200, json=lambda: {})):
        yield
