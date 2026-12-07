---
applyTo: "src/**/*.py"
excludeAgent: "code-review"
---

# Python Billing Engine Guidelines (`src/ledgerbench/`)

Apply these rules whenever editing implementation files under `src/ledgerbench/`:

- **Runtime Dependencies**: Use Python 3.11+ standard library only (`sqlite3`, `decimal`, `datetime`, `zoneinfo`, `asyncio`, `hashlib`, `json`, `re`, `dataclasses`). Do not add third-party imports inside `src/ledgerbench/`.
- **Exact Financial Arithmetic**: Represent monetary rates with `decimal.Decimal` and persisted balances/totals as integer minor units (`*_cents`). Apply largest-remainder allocation when prorating or splitting charges across lines or tax buckets so line totals equal invoice totals and double-entry ledger sums balance to zero.
- **Deterministic Parity**: Any refactor to `billing.py`, `db.py`, or `validator.py` must preserve exact deterministic output (`invoices_created`, `total_cents`, `checksum`) for any dataset and billing period.
- **SQLite Discipline**:
  - Use explicit transactions (`with conn:` or `BEGIN IMMEDIATE` for concurrent read-check-write paths).
  - Add composite indexes matching query filter and sort columns (`(tenant_id, occurred_at)`, `(tenant_id, period_start)`, `(tenant_id, created_at, id)`).
  - Never interpolate untrusted values into SQL; parenthesize `OR` groups when combining with `tenant_id = ?`.
- **Timezone Correctness**: Convert local billing windows via `zoneinfo.ZoneInfo` aware datetimes; handle 23-hour spring-forward and 25-hour fall-back DST days without dropping or duplicating events.
- **Bounded Async State**: Cap in-memory retry buffers, enforce `asyncio.Semaphore` concurrency bounds, and track/clean up spawned tasks.
- **Blind Eval Isolation**: Never inspect `eval/` files while implementing changes.
