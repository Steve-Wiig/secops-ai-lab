import pytest
import sqlite3
import tempfile
import os
import hashlib

from orchestrator.model_registry import ModelRegistryClient, DatabaseError


def _make_db(tmp_path, sha256_value=None, status="active"):
    db = os.path.join(tmp_path, "registry.db")
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE model_registry (adapter_id TEXT, adapter_sha256 TEXT, status TEXT)"
    )
    conn.execute(
        "INSERT INTO model_registry VALUES (?, ?, ?)",
        ("adapter-1", sha256_value, status),
    )
    conn.commit()
    conn.close()
    return db


def _write_adapter_file(tmp_path, content=b"dummy adapter payload"):
    path = os.path.join(tmp_path, "adapter.bin")
    with open(path, "wb") as f:
        f.write(content)
    return path


def _sha256_of_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(4096), b""):
            h.update(block)
    return h.hexdigest()


class TestAdapterIntegrityWiring:
    """Three cases for defensive integrity wiring at get_adapter()."""

    def test_matching_hash_returns_adapter(self, tmp_path):
        """matching hash -> adapter returned."""
        db = _make_db(tmp_path, sha256_value="placeholder")
        adapter_path = _write_adapter_file(tmp_path)
        expected_hash = _sha256_of_file(adapter_path)

        # Recreate DB with the real hash
        conn = sqlite3.connect(db)
        conn.execute("UPDATE model_registry SET adapter_sha256 = ? WHERE adapter_id = ?", (expected_hash, "adapter-1"))
        conn.commit()
        conn.close()

        client = ModelRegistryClient(db_path=db, routing_config={"triage": "adapter-1"})
        result = client.get_adapter("triage", adapter_path=adapter_path)
        assert result["adapter_id"] == "adapter-1"
        assert result["sha256"] == expected_hash
        client.close()

    def test_mismatching_hash_raises_database_error(self, tmp_path):
        """mismatching hash -> rejected/raised."""
        db = _make_db(tmp_path, sha256_value="deadbeef00000000000000000000000000000000000000000000000000000000")
        adapter_path = _write_adapter_file(tmp_path)

        client = ModelRegistryClient(db_path=db, routing_config={"triage": "adapter-1"})
        with pytest.raises(DatabaseError):
            client.get_adapter("triage", adapter_path=adapter_path)
        client.close()

    def test_missing_none_hash_proceeds_with_warning(self, tmp_path, caplog):
        """missing/None hash -> adapter returned AND a warning logged."""
        db = _make_db(tmp_path, sha256_value=None)
        adapter_path = _write_adapter_file(tmp_path)

        client = ModelRegistryClient(db_path=db, routing_config={"triage": "adapter-1"})
        with caplog.at_level("WARNING", logger="orchestrator.model_registry"):
            result = client.get_adapter("triage", adapter_path=adapter_path)
        assert result["adapter_id"] == "adapter-1"
        assert result["sha256"] is None
        assert any(
            "no SHA256 hash" in rec.getMessage() and "adapter-1" in rec.getMessage()
            for rec in caplog.records
        ), f"Expected warning about missing SHA256 for adapter-1. Records: {[r.getMessage() for r in caplog.records]}"
        client.close()
