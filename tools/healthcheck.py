#!/usr/bin/env python3
"""
CLI entry point for running all health checks (engine.observability.run_all_health_checks).

Example invocations:
    python tools/healthcheck.py                    # human summary, all checks
    python tools/healthcheck.py --json             # JSON output, all checks
    python tools/healthcheck.py --no-openrouter    # skip OpenRouter HTTP check
    python tools/healthcheck.py --no-gemini        # skip Gemini health check

Exit codes:
    0 - all configured checks HEALTHY
    1 - any check UNHEALTHY or DEGRADED
    2 - usage / configuration error
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Bootstrap sys.path so `engine` is importable when running from repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from engine.observability import (  # noqa: E402
    run_all_health_checks,
    HealthStatus,
)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run SOC Autopilot health checks (Redis, OpenRouter, quota ledger, budget broker, Gemini).",
    )
    parser.add_argument("--redis-url", default=os.environ.get("REDIS_URL"),
        help="Redis connection URL (default: REDIS_URL env var). If omitted, Redis check is skipped.")
    parser.add_argument("--quota-db", default=os.environ.get("QUOTA_LEDGER_DB_PATH"),
        help="Path to quota ledger SQLite DB (default: QUOTA_LEDGER_DB_PATH env var). If omitted, skipped.")
    parser.add_argument("--budget-socket", default=os.environ.get("BUDGET_BROKER_SOCKET_PATH"),
        help="Path to budget broker Unix socket (default: BUDGET_BROKER_SOCKET_PATH env var). If omitted, skipped.")
    parser.add_argument("--no-openrouter", action="store_true",
        help="Skip OpenRouter HTTP health check (default: run it).")
    parser.add_argument("--no-gemini", action="store_true",
        help="Skip Gemini health check (default: run it).")
    parser.add_argument("--json", action="store_true",
        help="Emit machine-readable JSON instead of human summary.")
    return parser.parse_args(argv)


def build_redis_client(redis_url):
    """Lazily import redis and return a client, or None if unavailable/unconfigured."""
    if not redis_url:
        return None
    try:
        import redis  # type: ignore
        return redis.from_url(redis_url, socket_connect_timeout=5, socket_timeout=5)
    except Exception:
        # redis not installed or URL invalid -> treat as skipped
        return None


def format_human(report):
    """Render a human-readable summary from the aggregated report."""
    lines = []
    overall = report.get("status", "unknown")
    checked_at = report.get("checked_at", "")
    lines.append("Overall: %s  (checked at %s)" % (str(overall).upper(), checked_at))
    lines.append("-" * 60)
    for comp in report.get("components", []):
        name = comp.get("component", "unknown")
        status = comp.get("status", "unknown")
        latency = comp.get("latency_ms")
        error = comp.get("error") or comp.get("error_message")
        if latency is not None:
            lines.append("  %-20s  %-10s  %8.2f ms" % (name, status, latency))
        else:
            lines.append("  %-20s  %-10s" % (name, status))
        if error:
            lines.append("      error: %s" % error)
    return "\n".join(lines)


def main(argv=None):
    args = parse_args(argv)

    redis_client = build_redis_client(args.redis_url)

    try:
        report = run_all_health_checks(
            redis_client=redis_client,
            quota_db_path=args.quota_db,
            budget_socket_path=args.budget_socket,
            check_openrouter=not args.no_openrouter,
            check_gemini=not args.no_gemini,
        )
    except Exception as exc:  # noqa: BLE001 - CLI must not crash with a traceback
        if args.json:
            print(json.dumps({"status": "error", "message": str(exc)}, separators=(",", ":")))
        else:
            print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, separators=(",", ":")))
    else:
        print(format_human(report))

    overall = report.get("status")
    if overall == HealthStatus.HEALTHY:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())