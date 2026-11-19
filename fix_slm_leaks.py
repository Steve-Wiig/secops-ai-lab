import re

with open('D:\\Secops-ai-lab\\secops-ai-lab\\engine\\slm_triage_worker.py', 'r') as f:
    content = f.read()

# Fix 1: Add finally to heartbeat_loop to close manager.conn
old_except = '''        except Exception as exc:
            failure.append(exc)
            ready_event.set()
            logger.exception(
                "LEASE_HEARTBEAT_FAIL job=%s: %s",
                job_id,
                exc,
            )

    thread = threading.Thread('''

new_except = '''        except Exception as exc:
            failure.append(exc)
            ready_event.set()
            logger.exception(
                "LEASE_HEARTBEAT_FAIL job=%s: %s",
                job_id,
                exc,
            )
        finally:
            if manager is not None:
                try:
                    manager.conn.close()
                except Exception as e:
                    logger.warning("suppressed exception: %s", e)

    thread = threading.Thread('''

if old_except in content:
    content = content.replace(old_except, new_except, 1)
    print('Fix 1 applied: heartbeat_loop finally block')
else:
    print('Fix 1: PATTERN NOT FOUND')

# Fix 2a: Add try: before while True: in run_worker
old_run_start = '''    queue_manager = TriageQueueManager(db_path=config.db, lease_interval=config.lease, max_attempts=config.max_retries)
    # Share the connection to ensure we're using the same DB instance
    queue_manager.conn = conn
    queue_manager.cursor = conn.cursor()
    empty_queue_backoff = 1
    MAX_BACKOFF = 30
    router = get_default_router()
    inference_service = InferenceService(router, hard_timeout_s=30.0)

    while True:'''

new_run_start = '''    queue_manager = TriageQueueManager(db_path=config.db, lease_interval=config.lease, max_attempts=config.max_retries)
    # Share the connection to ensure we're using the same DB instance
    queue_manager.conn = conn
    queue_manager.cursor = conn.cursor()
    empty_queue_backoff = 1
    MAX_BACKOFF = 30
    router = get_default_router()
    inference_service = InferenceService(router, hard_timeout_s=30.0)

    try:
        while True:'''

if old_run_start in content:
    content = content.replace(old_run_start, new_run_start, 1)
    print('Fix 2a applied: try: before while True')
else:
    print('Fix 2a: PATTERN NOT FOUND')

# Fix 2b: Add finally: conn.close() at end of run_worker
old_func_end = '''        except Exception as e:
            logger.error(f"Non-retryable error processing job {job_id}: {e}")
            try:
                transition_queue_state(conn, job_id, "failed", str(e))
                conn.commit()
            except StateTransitionViolation as se:
                logger.error(f"Cannot fail job {job_id}: {se}")
                conn.rollback()

if __name__ == "__main__":'''

new_func_end = '''        except Exception as e:
            logger.error(f"Non-retryable error processing job {job_id}: {e}")
            try:
                transition_queue_state(conn, job_id, "failed", str(e))
                conn.commit()
            except StateTransitionViolation as se:
                logger.error(f"Cannot fail job {job_id}: {se}")
                conn.rollback()
    finally:
        conn.close()

if __name__ == "__main__":'''

if old_func_end in content:
    content = content.replace(old_func_end, new_func_end, 1)
    print('Fix 2b applied: finally: conn.close()')
else:
    print('Fix 2b: PATTERN NOT FOUND')

with open('D:\\Secops-ai-lab\\secops-ai-lab\\engine\\slm_triage_worker.py', 'w') as f:
    f.write(content)

print('Done')
