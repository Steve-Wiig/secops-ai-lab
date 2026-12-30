import threading
from pathlib import Path

from overnight.budget_manager import APIBudgetManager


def _manager(tmp_path: Path) -> APIBudgetManager:
    return APIBudgetManager(
        limits={
            "openrouter": {
                "per_minute": 3,
                "per_hour": 3,
                "per_day": 3,
            },
            "gemini": {
                "per_minute": 3,
                "per_hour": 3,
                "per_day": 3,
            },
        },
        usage_file=tmp_path / "api_usage.json",
        lock_file=tmp_path / "api_usage.lock",
    )


def _completes_within(fn, timeout: float = 5.0):
    """Run fn in a daemon thread; fail if it doesn't complete within timeout.

    A real deadlock hangs forever instead of raising, so we convert the
    hang into a detectable assertion by joining with a timeout.
    """
    result = {}

    def target():
        result["done"] = fn()

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), f"{fn} deadlocked (still running after {timeout}s)"
    return result.get("done")


def test_reserve_call_does_not_deadlock(tmp_path):
    manager = _manager(tmp_path)
    result = _completes_within(lambda: manager.reserve_call("openrouter"))
    assert result is True


def test_record_call_does_not_deadlock(tmp_path):
    manager = _manager(tmp_path)
    _completes_within(lambda: manager.record_call("openrouter"))


def test_get_usage_does_not_deadlock(tmp_path):
    manager = _manager(tmp_path)
    manager.reserve_call("openrouter")
    result = _completes_within(lambda: manager.get_usage("openrouter"))
    assert "last_minute" in result
    assert "last_hour" in result


def test_budget_semantics_preserved_after_fix(tmp_path):
    manager = _manager(tmp_path)
    # 3 * 0.85 => effective limit 2.
    assert manager.reserve_call("openrouter") is True
    assert manager.reserve_call("openrouter") is True
    assert manager.reserve_call("openrouter") is False
