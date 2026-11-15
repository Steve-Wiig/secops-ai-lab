# P2-4 / AD-14 Hash Chain Sealer Crash Behavior Analysis

**Decision Status:** PARTIAL → Decision-ready artifact produced  
**Source:** `engine/hash_chain_sealer.py`  
**Related:** DECISION_BRIEF.md Section 1 (AD-14/P2-4), Track B2

---

## 1. Batch Commit Logic Overview

The hash chain sealer processes pending handoffs in batches and commits each batch to PostgreSQL. Key functions:

### `compute_chain_hashes()` — `engine/hash_chain_sealer.py:174–222`

Pure computation function. Takes a batch of handoff rows, computes SHA-256 chain hashes sequentially:
- Each row hash = SHA256(seq || prev_hash || payload_sha256)
- Returns `(rows_to_insert, new_last_seq, new_prev_hash)`
- **No database writes occur here.** Validation errors raise `ValueError` before any DB interaction.

### `insert_chain_links()` — `engine/hash_chain_sealer.py:225–240`

Bulk INSERT into `audit_chain` table using `psycopg2.extras.execute_values()`:
```python
INSERT INTO audit_chain
(chain_seq, table_name, row_id, row_ts, canonical_payload_sha256,
 previous_hash, row_hash)
VALUES %s
```
- Uses the cursor passed by the caller (no cursor lifecycle management inside)
- **No commit happens here.** Caller is responsible for `conn.commit()`.

### `_process_pending_batches()` — `engine/hash_chain_sealer.py:301–337`

The main batch processing loop:
```python
for batch in fetch_pending_batches(pending_cursor, batch_size):
    rows_to_insert, current_seq, current_hash = compute_chain_hashes(
        batch, current_seq, current_hash
    )
    insert_chain_links(cursor, rows_to_insert)
    conn.commit()           # ← Commit after EACH batch
    pending_count += len(rows_to_insert)
```

### `seal_audit_chain_with_connection()` — `engine/hash_chain_sealer.py:340–387`

Entry point that:
1. Acquires PostgreSQL advisory lock (`_advisory_lock`)
2. Reads last chain state (`get_last_chain_state`)
3. Creates holdable server-side cursor (`create_pending_cursor`)
4. Calls `_process_pending_batches`
5. On exception: rolls back the entire transaction, logs error, raises `RuntimeError`

---

## 2. Crash Behavior: What Happens Mid-Batch?

### Scenario: Process crashes during `_process_pending_batches`

| Crash Point | State After Restart | Chain Verifiable? | Data Loss? |
|-------------|---------------------|-------------------|------------|
| Before `conn.commit()` (during batch N) | Batch N never committed. Advisory lock released on connection close. Last committed batch is N-1. | Yes — chain hash links from genesis to batch N-1 are intact. | Batch N handoffs remain unprocessed (in `handoffs` table but not in `audit_chain`). Re-processed on next seal run. |
| After `conn.commit()` (batch N committed) | Batch N is durable. Next seal starts from batch N+1. | Yes — chain extends through batch N. | None. |
| During `compute_chain_hashes()` (validation error) | `ValueError` propagates to `seal_audit_chain_with_connection` → rollback → `RuntimeError`. No partial writes. | Yes — no uncommitted changes. | Batch being computed is lost but re-computed on retry. |
| During `insert_chain_links()` (DB error mid-bulk-insert) | `execute_values` may have inserted some rows before error. `conn.rollback()` undoes entire batch. | Yes — rollback restores pre-batch state. | Batch is re-attempted on next seal run. |

### Key Properties

1. **Per-batch atomicity**: Each batch is committed individually (`conn.commit()` after each batch in `_process_pending_batches`, line 335). A crash between batches leaves prior batches durable.

2. **Advisory lock released on connection close**: PostgreSQL advisory locks are session-scoped. If the process crashes, the connection closes and the lock is automatically released. No deadlock.

3. **Holdable cursor (`WITH HOLD`)**: The pending cursor (`create_pending_cursor`, line 136) uses `withhold=True`, so it survives transaction commits within the same session. This allows fetching batches across multiple commit boundaries without re-querying.

4. **No partial rows visible within a batch**: If the process crashes mid-`execute_values`, the transaction is rolled back on connection close. Either all rows of a batch are visible, or none.

5. **Chain remains verifiable**: Every row hash incorporates `previous_hash`, forming an unbroken chain from `GENESIS_HASH`. Committed batches are always internally consistent.

---

## 3. Gap Severity Assessment

| Gap | Severity | Description |
|-----|----------|-------------|
| Cursor leak on exception (AUDIT [15]) | **FIXED** | `create_pending_cursor()` at line 136–150 wraps `execute()` in try/finally with `cursor.close()` on exception. |
| No transaction wrapping across batches | **MEDIUM** | Each batch commits independently. A crash after batch N but before batch N+1 leaves batch N durable — acceptable. |
| No WAL-level durability guarantee | **LOW** | `conn.commit()` relies on PostgreSQL default `synchronous_commit=on`. Crash between commit and WAL flush is possible but extremely rare. |
| No idempotency on re-seal | **LOW** | On restart, unprocessed handoffs are re-fetched and re-hashed. If a batch was partially committed (shouldn't happen due to rollback), chain could have gaps. |

**Overall:** The current design is reasonably crash-safe. Per-batch commits + advisory locks + rollback-on-error provide good durability. The main risk is unprocessed handoffs remaining in `handoffs` table after a crash, which are re-processed on the next seal run.

---

## 4. Fix Options Ranked by Effort

| Option | Effort | Description | Pros | Cons |
|--------|--------|-------------|------|------|
| **A) No change** | 0 hrs | Current behavior is acceptable | Zero risk, no code change | Small window of unprocessed handoffs after crash |
| **B) Add crash simulation test** | 4–8 hrs | Write chaos test that kills process mid-batch and verifies chain integrity on restart | Quantifies actual risk, provides evidence | Doesn't change behavior |
| **C) Wrap all batches in single transaction** | 8–16 hrs | Move `conn.commit()` outside the batch loop; one commit for all batches | Stronger atomicity | Longer lock hold time, larger rollback on failure, memory pressure for large batches |
| **D) Add idempotency check** | 16–24 hrs | Before inserting, check if `row_id` already exists in `audit_chain`; skip duplicates | Prevents duplicate chain links on re-seal | Additional query per row, performance impact |

**Recommended:** Option B (crash simulation test) to quantify risk, then decide on C or D based on results.

---

## 5. Code Snippets: Vulnerable Section

```python
# engine/hash_chain_sealer.py:301–337
def _process_pending_batches(
    conn, cursor, pending_cursor, batch_size, last_seq, prev_hash
) -> Tuple[int, str, int]:
    current_seq = last_seq
    current_hash = prev_hash
    pending_count = 0
    for batch in fetch_pending_batches(pending_cursor, batch_size):
        rows_to_insert, current_seq, current_hash = compute_chain_hashes(
            batch, current_seq, current_hash
        )
        insert_chain_links(cursor, rows_to_insert)
        conn.commit()              # <-- Per-batch commit
        pending_count += len(rows_to_insert)
    return current_seq, current_hash, pending_count
```

```python
# engine/hash_chain_sealer.py:374–387 — Error handling
except Exception as e:
    logger.error("Sealer failed", extra={...}, exc_info=True)
    if conn:
        conn.rollback()            # <-- Rollback entire transaction on error
    raise RuntimeError(f"Sealer failed: {e}") from e
```

---

## 6. Recommended Next Actions for Human Decision

1. **Accept current behavior** if per-batch atomicity is sufficient (unprocessed handoffs are re-processed on next seal).
2. **Run crash simulation test** (Option B) to validate chain integrity after simulated mid-batch crash.
3. **Consider single-transaction wrapping** (Option C) if stronger atomicity is required for compliance/audit purposes.

---