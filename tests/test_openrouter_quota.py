"""Unit tests for openrouter_quota.py real implementations (_load, _save, _refresh, _remaining)."""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from overnight import openrouter_quota


class TestLoadSaveHappyPath:
    """Happy path: _load and _save work correctly."""

    def test_load_returns_default_when_no_file(self):
        """_load returns default dict when quota file doesn't exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quota_file = Path(tmpdir) / "openrouter_quota.json"
            with patch.object(openrouter_quota, "QUOTA_FILE", quota_file):
                result = openrouter_quota._load()
                assert result == {
                    "used_today": 0,
                    "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    "locked_until": None,
                }

    def test_load_returns_existing_data(self):
        """_load returns data from existing quota file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quota_file = Path(tmpdir) / "openrouter_quota.json"
            data = {"used_today": 42, "day": "2026-11-14", "locked_until": None}
            quota_file.write_text(json.dumps(data))
            with patch.object(openrouter_quota, "QUOTA_FILE", quota_file):
                result = openrouter_quota._load()
                assert result == data

    def test_save_writes_atomically(self):
        """_save writes data atomically via temp file + replace."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quota_file = Path(tmpdir) / "openrouter_quota.json"
            data = {"used_today": 100, "day": "2026-11-14", "locked_until": None}
            with patch.object(openrouter_quota, "QUOTA_FILE", quota_file):
                openrouter_quota._save(data)
                assert quota_file.exists()
                loaded = json.loads(quota_file.read_text())
                assert loaded == data

    def test_load_handles_corrupt_file(self):
        """_load raises on corrupt JSON file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quota_file = Path(tmpdir) / "openrouter_quota.json"
            quota_file.write_text("not valid json{{{")
            with patch.object(openrouter_quota, "QUOTA_FILE", quota_file):
                try:
                    openrouter_quota._load()
                except Exception:
                    return
                raise AssertionError("Expected exception for corrupt JSON")


class TestRefreshEdgeCases:
    """Edge cases for _refresh()."""

    def test_refresh_resets_on_new_day(self):
        """_refresh resets used_today when day changes."""
        data = {"used_today": 500, "day": "2026-11-13", "locked_until": None}
        tomorrow = (datetime.now(timezone.utc) + __import__("datetime").timedelta(days=1)).strftime("%Y-%m-%d")
        with patch.object(openrouter_quota, "datetime") as mock_dt:
            mock_dt.now.return_value = datetime.strptime(tomorrow, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)
            result = openrouter_quota._refresh(data)
            assert result["used_today"] == 0
            assert result["day"] == tomorrow

    def test_refresh_clears_expired_lock(self):
        """_refresh clears lock when locked_until is in the past."""
        data = {"used_today": 10, "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "locked_until": "2020-01-01T00:00:00+00:00"}
        result = openrouter_quota._refresh(data)
        assert result["locked_until"] is None

    def test_refresh_keeps_valid_lock(self):
        """_refresh keeps lock when locked_until is in the future."""
        future = (datetime.now(timezone.utc) + __import__("datetime").timedelta(hours=1)).isoformat()
        data = {"used_today": 10, "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "locked_until": future}
        result = openrouter_quota._refresh(data)
        assert result["locked_until"] == future


class TestRemainingErrorCases:
    """Error cases for _remaining()."""

    def test_remaining_returns_positive_when_under_limit(self):
        """_remaining returns positive value when under daily limit."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quota_file = Path(tmpdir) / "openrouter_quota.json"
            data = {"used_today": 100, "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "locked_until": None}
            quota_file.write_text(json.dumps(data))
            with patch.object(openrouter_quota, "QUOTA_FILE", quota_file):
                result = openrouter_quota._remaining()
                assert result == openrouter_quota.DAILY_LIMIT - 100

    def test_remaining_returns_zero_when_at_limit(self):
        """_remaining returns 0 when at daily limit."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quota_file = Path(tmpdir) / "openrouter_quota.json"
            data = {"used_today": openrouter_quota.DAILY_LIMIT, "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "locked_until": None}
            quota_file.write_text(json.dumps(data))
            with patch.object(openrouter_quota, "QUOTA_FILE", quota_file):
                result = openrouter_quota._remaining()
                assert result == 0

    def test_remaining_never_negative(self):
        """_remaining never returns negative."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quota_file = Path(tmpdir) / "openrouter_quota.json"
            data = {"used_today": openrouter_quota.DAILY_LIMIT + 500, "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "locked_until": None}
            quota_file.write_text(json.dumps(data))
            with patch.object(openrouter_quota, "QUOTA_FILE", quota_file):
                result = openrouter_quota._remaining()
                assert result == 0
