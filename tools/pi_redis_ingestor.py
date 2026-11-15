#!/usr/bin/env python3
"""Pi critic ingestor. Consumes Redis queue, appends to improvement ledger."""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import redis

from engine.observability import (
    configure_structured_logging,
    correlation_context,
    get_correlation_id,
    logger as obs_logger,
)

logger = logging.getLogger(__name__)

LEDGER_PATH = Path.home() / "Documents/soc-autopilot/overnight/improvement_ledger.jsonl"
QUEUE_NAME = "pi_critic_results"
BLOCK_TIMEOUT_SEC = 5
REDIS_HOST = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
REDIS_DB = int(os.environ.get("REDIS_DB", "0"))


def _require_redis_password() -> str:
    pwd = os.environ.get("REDIS_PASSWORD")
    if not pwd or pwd == "CHANGE_ME":
        raise RuntimeError("Fatal: REDIS_PASSWORD must be explicitly configured")
    return pwd


def _coerce_timestamp(ts: Any) -> str:
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    if isinstance(ts, str) and ts:
        return ts
    return datetime.now(tz=timezone.utc).isoformat()


def _build_entry(data: Dict[str, Any]) -> Dict[str, Any]:
    ledger_event_id = data.get("ledger_event_id")
    if not ledger_event_id:
        raise ValueError("Missing canonical ledger identity")
    verdict = data.get("verdict") or {}
    status = "PI_APPROVED" if verdict.get("approved") else "PI_REJECTED"
    return {
        "ledger_event_id": ledger_event_id,
        "timestamp": _coerce_timestamp(data.get("timestamp")),
        "file": data.get("file", "unknown"),
        "job_id": data.get("job_id", "unknown"),
        "status": status,
        "reason": verdict.get("reason", "No reason provided"),
        "inference_duration_sec": data.get("inference_duration_sec", 0),
        "source": "pi_critic",
    }


def _append_ledger(entry: Dict[str, Any]) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, separators=(",", ":")) + "\n")


def _connect_redis(pwd: str) -> redis.Redis:
    return redis.Redis(
        password=pwd, host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB,
        decode_responses=True, socket_timeout=10, socket_connect_timeout=10,
        retry_on_timeout=True, health_check_interval=30,
    )


def main() -> int:
    cid = get_correlation_id()
    logger.info(
        "pi_redis_ingestor_start",
        extra={"correlation_id": cid, "host": REDIS_HOST, "port": REDIS_PORT,
               "db": REDIS_DB, "queue": QUEUE_NAME},
    )
    try:
        pwd = _require_redis_password()
    except RuntimeError as e:
        logger.error(
            "pi_redis_ingestor_fatal",
            extra={"correlation_id": cid,
                   "exception_type": type(e).__name__,
                   "exception_message": str(e)},
        )
        return 1

    r = _connect_redis(pwd)
    try:
        r.ping()
    except redis.ConnectionError as e:
        logger.error(
            "pi_redis_ingestor_redis_connect_failed",
            extra={"correlation_id": cid,
                   "exception_type": type(e).__name__,
                   "exception_message": str(e)},
        )
        return 1

    logger.info(
        "pi_redis_ingestor_redis_connected",
        extra={"correlation_id": cid},
    )

    while True:
        try:
            result = r.brpop(QUEUE_NAME, timeout=BLOCK_TIMEOUT_SEC)
            if not result:
                continue
            _, item_str = result
            data = json.loads(item_str)
            entry = _build_entry(data)
            _append_ledger(entry)
            logger.info(
                "pi_redis_ingestor_ingested",
                extra={"correlation_id": cid, "job_id": entry["job_id"],
                       "status": entry["status"],
                       "inference_duration_sec": entry["inference_duration_sec"]},
            )
        except redis.ConnectionError as e:
            logger.error(
                "pi_redis_ingestor_redis_connection_lost",
                extra={"correlation_id": cid,
                       "exception_type": type(e).__name__,
                       "exception_message": str(e)},
            )
            time.sleep(2)
            r = _connect_redis(pwd)
            continue
        except json.JSONDecodeError as e:
            logger.error(
                "pi_redis_ingestor_json_decode_error",
                extra={"correlation_id": cid,
                       "exception_type": type(e).__name__,
                       "exception_message": str(e)},
            )
        except ValueError as e:
            logger.error(
                "pi_redis_ingestor_rejected_message",
                extra={"correlation_id": cid,
                       "exception_type": type(e).__name__,
                       "exception_message": str(e)},
            )
        except Exception as e:
            logger.exception(
                "pi_redis_ingestor_loop_error",
                extra={"correlation_id": cid,
                       "exception_type": type(e).__name__,
                       "exception_message": str(e)},
            )
            time.sleep(1)


if __name__ == "__main__":
    configure_structured_logging()
    with correlation_context() as _cid:
        sys.exit(main())
