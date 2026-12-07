---
applyTo: "src/**/*.py"
excludeAgent: "code-review"
---

# Python Billing Engine Guidelines (`src/ledgerbench/`)

Apply these rules whenever editing implementation files under `src/ledgerbench/`:

- **Runtime Dependencies**: Use Python 3.11+ standard library only (`sqlite3`, `decimal`, `datetime`, `zoneinfo`, `asyncio`, `hashlib`, `json`, `re`, `dataclasses`). Do not add third-party imports inside `src/ledgerbench/`.
- **Exact Financial Arithmetic**: Represent monetary rates with `decimal.Decimal` and persisted balances/totals as integer minor units (`*_cents`). Ensure split or prorated allocations preserve exact line-to-invoice totals and double-entry balance conservation.
- **Deterministic Parity**: Any refactor to `billing.py`, `db.py`, or `validator.py` must preserve exact deterministic output (`invoices_created`, `total_cents`, `checksum`) for any dataset and billing period.
- **SQLite Discipline**:
  - Use explicit transactions for multi-step writes and atomic isolation for concurrent idempotency checks.
  - Add composite indexes matching hot filter and ordering columns when optimizing read/write paths.
  - Use parameterized SQL exclusively and keep compound predicates explicitly grouped so tenant filters always apply.
- **Timezone Correctness**: Use `zoneinfo.ZoneInfo`-aware wall-clock conversions when mapping local billing windows to UTC.
- **Bounded Async State**: Cap in-memory retry buffers, enforce explicit concurrency limits, and track/clean up spawned tasks.
- **Blind Eval Isolation**: Never inspect `eval/` files while implementing changes.
