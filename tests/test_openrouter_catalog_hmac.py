"""Unit tests for OpenRouter catalog HMAC validation (Track A1).

Property verified:
  - write_cache() computes HMAC-SHA256 signature when SOC_OPENROUTER_CACHE_HMAC_KEY is set
  - read_cache() verifies signature before loading; rejects on mismatch or missing .sig
  - Missing HMAC key logs warning but still loads cache (fail-open for dev)
  - Tampered cache is rejected
"""

from __future__ import annotations

import base64
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from engine.openrouter_catalog import read_cache, write_cache

VALID_HMAC_KEY = base64.b64encode(b"0" * 32).decode("ascii")


def _write_keyless_cache(cache_path: Path, models: list) -> None:
    """Write a cache file without HMAC (simulating pre-HMAC or no-key scenario)."""
    payload = {"fetched_at": 9999999999, "models": models}
    cache_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


class TestWriteCacheWithHMAC:
    """write_cache() writes .sig sidecar when key is configured."""

    def test_writes_sig_sidecar_when_key_configured(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOC_OPENROUTER_CACHE_HMAC_KEY", VALID_HMAC_KEY)
        cache_path = tmp_path / "catalog.json"
        models = [{"id": "test-model", "pricing": {}}]
        write_cache(models, path=cache_path)
        sig_path = cache_path.with_suffix(cache_path.suffix + ".sig")
        assert sig_path.exists(), "Sidecar .sig file should be created"
        sig_content = sig_path.read_text().strip()
        assert len(sig_content) == 64, "HMAC-SHA256 hex digest should be 64 chars"

    def test_no_sig_sidecar_when_key_missing(self, tmp_path, monkeypatch):
        monkeypatch.delenv("SOC_OPENROUTER_CACHE_HMAC_KEY", raising=False)
        cache_path = tmp_path / "catalog.json"
        models = [{"id": "test-model", "pricing": {}}]
        write_cache(models, path=cache_path)
        sig_path = cache_path.with_suffix(cache_path.suffix + ".sig")
        assert not sig_path.exists(), "No .sig file when key is missing"

    def test_logs_warning_when_key_missing(self, tmp_path, monkeypatch, caplog):
        monkeypatch.delenv("SOC_OPENROUTER_CACHE_HMAC_KEY", raising=False)
        cache_path = tmp_path / "catalog.json"
        models = [{"id": "test-model", "pricing": {}}]
        with caplog.at_level("WARNING"):
            write_cache(models, path=cache_path)
        assert "SOC_OPENROUTER_CACHE_HMAC_KEY not set" in caplog.text or \
            "cache HMAC verification disabled" in caplog.text


class TestReadCacheWithHMAC:
    """read_cache() verifies HMAC signature before loading."""

    def test_valid_cache_passes_verification(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOC_OPENROUTER_CACHE_HMAC_KEY", VALID_HMAC_KEY)
        cache_path = tmp_path / "catalog.json"
        models = [{"id": "test-model", "pricing": {}}]
        write_cache(models, path=cache_path)
        result = read_cache(path=cache_path)
        assert result == models, "Valid cache with correct HMAC should load"

    def test_tampered_cache_is_rejected(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOC_OPENROUTER_CACHE_HMAC_KEY", VALID_HMAC_KEY)
        cache_path = tmp_path / "catalog.json"
        models = [{"id": "test-model", "pricing": {}}]
        write_cache(models, path=cache_path)
        # Tamper with the cache data (not the signature)
        cache_path.write_text(
            json.dumps(
                {"fetched_at": 9999999999, "models": [{"id": "tampered", "pricing": {}}]},
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        result = read_cache(path=cache_path)
        assert result is None, "Tampered cache should be rejected"

    def test_missing_sig_file_is_rejected(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOC_OPENROUTER_CACHE_HMAC_KEY", VALID_HMAC_KEY)
        cache_path = tmp_path / "catalog.json"
        _write_keyless_cache(cache_path, [{"id": "test-model", "pricing": {}}])
        # No .sig file exists
        result = read_cache(path=cache_path)
        assert result is None, "Missing .sig file should cause rejection"

    def test_missing_key_warns_but_loads(self, tmp_path, monkeypatch, caplog):
        monkeypatch.delenv("SOC_OPENROUTER_CACHE_HMAC_KEY", raising=False)
        cache_path = tmp_path / "catalog.json"
        # Write cache without HMAC (simulating pre-existing cache)
        _write_keyless_cache(cache_path, [{"id": "test-model", "pricing": {}}])
        with caplog.at_level("WARNING"):
            result = read_cache(path=cache_path)
        assert result == [{"id": "test-model", "pricing": {}}], \
            "Cache should load without key (fail-open)"
        assert "not set" in caplog.text or "disabled" in caplog.text, \
            "Warning should be logged when key is missing"

    def test_still_respects_ttl(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOC_OPENROUTER_CACHE_HMAC_KEY", VALID_HMAC_KEY)
        cache_path = tmp_path / "catalog.json"
        models = [{"id": "test-model", "pricing": {}}]
        write_cache(models, path=cache_path)
        # Cache with max_age_seconds=0 should be stale
        result = read_cache(path=cache_path, max_age_seconds=0)
        assert result is None, "Expired cache should be rejected"


class TestReadCacheWithoutHMAC:
    """read_cache() with no key configured should work for caches without .sig."""

    def test_cache_without_sig_loads_when_no_key(self, tmp_path, monkeypatch):
        monkeypatch.delenv("SOC_OPENROUTER_CACHE_HMAC_KEY", raising=False)
        cache_path = tmp_path / "catalog.json"
        _write_keyless_cache(cache_path, [{"id": "test-model", "pricing": {}}])
        result = read_cache(path=cache_path)
        assert result == [{"id": "test-model", "pricing": {}}], \
            "Cache without .sig should load when no key configured"
