# Pull Request Review Checklist

Authoritative engineering review standards for `ledgerbench` (consumed by GitHub Copilot Code Review, Copilot CLI, and `.github/agents/strict-reviewer.agent.md`).

Flag **concrete correctness, isolation, and reliability defects only**. Do not report formatting preferences, naming opinions, or speculative issues without a reproducible failure path.

## 1. Numeric Precision and Financial Conservation

- Reject any `float` arithmetic in billing, proration, tier calculation, discounting, or tax allocation.
- Verify prorated or split charges use `decimal.Decimal` with explicit rounding strategy (e.g., largest-remainder allocation in integer cents) so:
  - `sum(line.amount_cents for line in invoice.lines) == invoice.total_cents`
  - Double-entry ledger debits equal credits with zero penny drift across arbitrary fractional days and tiered unit rates.

## 2. Concurrency and Transaction Atomicity

- Audit idempotency paths for check-then-act (TOCTOU) races: a `SELECT` check followed by an `INSERT` outside a `BEGIN IMMEDIATE` transaction (or without a `UNIQUE` constraint + conflict handler) will double-apply usage or charges under concurrent threads or connections.
- Verify multi-statement financial writes execute atomically inside a single transaction.

## 3. Timezone and DST Window Boundaries

- Audit all billing-period and daily/monthly window slicing across daylight-saving transitions (e.g., `America/New_York` 23-hour spring-forward and 25-hour fall-back days).
- Reject naive `timedelta(days=1)` arithmetic or `.replace()` on local timestamps when deriving UTC query boundaries; require `zoneinfo.ZoneInfo`-aware wall-clock construction converted explicitly to UTC.

## 4. Pagination and Ordering Determinism

- Audit keyset / cursor pagination queries for non-unique sort keys.
- `WHERE tenant_id = ? AND created_at > ? ORDER BY created_at ASC LIMIT ?` silently drops rows sharing identical `created_at` values across page boundaries. Require a composite cursor and deterministic tie-breaker `(created_at, id)`.

## 5. Async Resource Bounds and Backpressure

- Audit background retry queues and async dispatchers under sustained `429`/`503` downstream outages.
- Reject unbounded in-memory retry buffers retaining full payloads/headers, untracked `asyncio.create_task` fan-out, missing concurrency semaphores, or missing max-attempt / TTL eviction policies.

## 6. Multi-Tenant Data Isolation

- Inspect every SQL `WHERE` clause filtering by `tenant_id` for operator-precedence errors.
- `WHERE tenant_id = ? AND status = ? OR status = ?` evaluates as `(tenant_id = ? AND status = ?) OR status = ?` and leaks invoices across tenants. Require explicit parentheses (`AND (status = ? OR status = ?)`) or parameterized `IN (...)`.
- Verify every query and join enforces tenant scoping explicitly.

## 7. Query Plans and Runtime Overhead

- Flag N+1 SQL queries inside per-tenant or per-event loops, missing composite indexes on hot filter/order columns, per-row autocommits, inner-loop file I/O or `re.compile()`, and avoidable subprocess cold-boots in hot paths.
