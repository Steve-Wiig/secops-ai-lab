"""
Redis-backed Fault-Tolerance & State Management for the SOC Autopilot Swarm.
Replaces fragile local JSONL files and in-memory dictionaries with distributed,
crash-proof Redis data structures. Includes a local fallback if Redis is unreachable.
"""
import redis
import json
import os
import time
import logging

logger = logging.getLogger(__name__)

# Configurable via environment variable (e.g., rediss://192.168.1.26:6379/0)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
NAMESPACE = "soc_autopilot:swarm:"


def _build_redis_url() -> str:
    """Build Redis URL, injecting password from REDIS_PASSWORD if present.

    Warns when connecting to a non-localhost Redis without TLS (rediss://)
    or a password, since credentials and data would travel in cleartext.
    """
    from urllib.parse import quote
    url = REDIS_URL
    if REDIS_PASSWORD and "//" in url:
        scheme, rest = url.split("//", 1)
        netloc = rest.split("/", 1)[0]
        # Credentials are present only if the authority contains "@".
        # The previous guard tested for ":" which is always true for host:port,
        # so the password was NEVER injected and every connection fell back to
        # local in-memory state (fail-open distributed locks).
        if "@" not in netloc:
            url = f"{scheme}//:{quote(REDIS_PASSWORD, safe='')}@{rest}"
    if not url.startswith("rediss://") and not REDIS_PASSWORD:
        host_part = url.split("//", 1)[-1].split("/", 1)[0].split("@")[-1]
        host = host_part.split(":")[0]
        if host not in ("localhost", "127.0.0.1", "0.0.0.0"):
            logger.warning(
                "Redis connection to %s uses redis:// (no TLS) with no password — data in cleartext",
                host,
            )
    return url

class SwarmState:
    def __init__(self):
        self.use_redis = False
        try:
            self.r = redis.from_url(_build_redis_url(), decode_responses=True, socket_connect_timeout=2)
            self.r.ping()
            self.use_redis = True
            logger.info("✅ Redis connected. Fault-tolerance enabled.")
        except Exception as e:
            logger.warning(f"⚠️ Redis unavailable ({e}). Falling back to local memory.")
            self._local_backlog = []
            self._local_seen = set()
            self._local_lock = __import__("threading").RLock()

    # --- BACKLOG & DEDUPLICATION (Prevents infinite loops & duplicate fixes) ---
    def add_to_backlog(self, fix_item: dict) -> bool:
        """Adds a fix to the backlog. Returns False if it's a duplicate."""
        item_hash = f"{fix_item.get('file')}:{fix_item.get('line')}:{fix_item.get('desc')}"
        if self.use_redis:
            # SADD returns 1 if added, 0 if already exists (atomic deduplication)
            if self.r.sadd(f"{NAMESPACE}seen_fixes", item_hash):
                self.r.rpush(f"{NAMESPACE}backlog", json.dumps(fix_item))
                return True
        else:
            with self._local_lock:
                if item_hash not in self._local_seen:
                    self._local_seen.add(item_hash)
                    self._local_backlog.append(fix_item)
                    return True
        return False

    def pop_from_backlog(self) -> dict:
        """Atomically pops the next fix from the backlog.

        Returns None if the backlog is empty or the popped item is not valid
        JSON (a corrupted entry is skipped rather than crashing the consumer).
        """
        if self.use_redis:
            item = self.r.lpop(f"{NAMESPACE}backlog")
            if item is None:
                return None
            try:
                return json.loads(item)
            except json.JSONDecodeError as e:
                logger.warning("suppressed exception: %s", e)
                return None
        else:
            with self._local_lock:
                return self._local_backlog.pop(0) if self._local_backlog else None

    def get_backlog_size(self) -> int:
        if self.use_redis:
            return self.r.llen(f"{NAMESPACE}backlog")
        with self._local_lock:
            return len(self._local_backlog)

    # --- DISTRIBUTED LOCKS (Prevents Git & Quota collisions) ---
    def acquire_lock(self, name: str, timeout: int = 15):
        """Acquires a distributed lock. Returns the lock object if acquired, else None.

        The caller must pass the returned object to release_lock() so the lock
        is released conditionally (only if still held by this caller and not
        expired). Never delete the raw Redis key directly, as that can remove a
        lock held by another process after the TTL has expired.
        """
        lock_key = f"{NAMESPACE}lock:{name}"
        if self.use_redis:
            lock = self.r.lock(lock_key, timeout=timeout)
            if lock.acquire(blocking=True, blocking_timeout=2):
                return lock
            return None
        # Local fallback: a single reentrant lock serializes all logical locks
        # within this process. Correct but conservative.
        if self._local_lock.acquire(blocking=True, blocking_timeout=2):
            return self._local_lock
        return None

    def release_lock(self, name: str, lock=None):
        """Release a previously acquired lock.

        Args:
            name: Logical lock name (used for the Redis key and local fallback).
            lock: The object returned by acquire_lock(). When provided, the
                release is conditional (Redis Lua token check) so a lock that
                has expired and been re-acquired by another process is never
                deleted by this caller.

        Raises:
            RuntimeError: If called without a lock object on a Redis-backed
                state. Refusing to delete the raw key prevents accidentally
                removing a lock held by another process after TTL expiry.
        """
        if self.use_redis:
            if lock is not None:
                try:
                    lock.release()
                except Exception as e:  # noqa: BLE001 - best effort release
                    logger.warning("suppressed exception: %s", e)
            else:
                # Refusing to delete the raw key: another process may have
                # re-acquired the lock after this caller's TTL expired.
                raise RuntimeError(
                    f"release_lock('{name}') called without a lock object; "
                    "refusing to delete the raw Redis key (could remove "
                    "another process's lock). Pass the lock object returned "
                    "by acquire_lock()."
                )
            return
        # Local fallback
        if lock is not None:
            try:
                lock.release()
            except RuntimeError as e:
                # Not held by this thread — best effort.
                logger.warning("suppressed exception: %s", e)

    # --- CIRCUIT BREAKER (Protects API quota from broken models) ---
    def record_model_failure(self, model_name: str):
        key = f"{NAMESPACE}breaker:{model_name}"
        if self.use_redis:
            pipe = self.r.pipeline()
            pipe.hincrby(key, "failures", 1)
            pipe.hset(key, "last_failure", time.time())
            # TTL prevents breaker keys from accumulating forever in Redis.
            pipe.expire(key, 86400)
            pipe.execute()
            
    def is_model_blocked(self, model_name: str, threshold: int = 3, cooldown: int = 900) -> bool:
        """Returns True if a model has failed too many times recently."""
        key = f"{NAMESPACE}breaker:{model_name}"
        if self.use_redis:
            data = self.r.hgetall(key)
            if not data: return False
            failures = int(data.get("failures", 0))
            last_fail = float(data.get("last_failure", 0))
            if failures >= threshold and (time.time() - last_fail) < cooldown:
                return True
        return False

    def reset_model_breaker(self, model_name: str):
        if self.use_redis:
            self.r.delete(f"{NAMESPACE}breaker:{model_name}")

# Global singleton for easy importing across the swarm
swarm_state = SwarmState()
