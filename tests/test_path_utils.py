from pathlib import Path
from engine.path_utils import get_repo_root

def test_returns_path():
    assert isinstance(get_repo_root(), Path)

def test_is_absolute():
    assert get_repo_root().is_absolute()

def test_exists_and_is_dir():
    root = get_repo_root()
    assert root.exists() and root.is_dir()

def test_contains_engine_dir():
    assert (get_repo_root() / "engine").is_dir()
