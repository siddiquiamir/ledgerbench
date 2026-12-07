# Pull Request Review Checklist

Authoritative engineering review standards for `ledgerbench` (consumed by GitHub Copilot Code Review, Copilot CLI, and `.github/agents/strict-reviewer.agent.md`).

Flag **concrete correctness, isolation, and reliability defects only**. Do not report formatting preferences, naming opinions, or speculative issues without a reproducible failure path.

## 1. Numeric Precision and Financial Conservation

- Reject floating-point arithmetic in billing, proration, tier calculation, discounting, or tax allocation.
- Verify split or prorated monetary calculations use fixed-point `decimal.Decimal` and integer minor units (`*_cents`) with an explicit allocation strategy so line items sum exactly to invoice totals and double-entry ledger debits equal credits with zero rounding drift.

## 2. Concurrency and Transaction Atomicity

- Audit multi-step read-check-write and idempotency paths for check-then-act races under concurrent connections or threads.
- Verify idempotent ingestion and financial posting rely on atomic transaction isolation and database uniqueness guarantees rather than unlocked application-level pre-checks.

## 3. Timezone and Calendar Window Boundaries

- Audit local-to-UTC billing window generation across daylight-saving transitions and variable-length calendar days.
- Require timezone-aware conversions (`zoneinfo.ZoneInfo`) rather than naive fixed-duration date arithmetic so events near boundary transitions are neither dropped nor double-counted.

## 4. Pagination and Ordering Determinism

- Audit cursor / keyset pagination queries whenever the primary sort column can contain duplicate timestamps or non-unique values.
- Require a unique deterministic composite cursor and matching ordering predicate so records sharing identical sort keys are never skipped or duplicated across page boundaries.

## 5. Async Resource Bounds and Backpressure

- Audit background dispatchers, async queues, and retry loops under sustained downstream failures or throttling.
- Reject unbounded in-memory buffers holding full request payloads, uncapped background task creation, missing concurrency limits, or missing attempt/TTL eviction policies.

## 6. Multi-Tenant Data Isolation

- Audit every SQL filter, compound boolean predicate, and join for strict tenant scoping.
- Verify compound boolean conditions use explicit grouping or parameterized set membership so tenant predicates can never be weakened by operator precedence; require parameterized SQL throughout.

## 7. Query Plans and Runtime Overhead

- Flag N+1 SQL queries inside per-tenant or per-event loops, missing composite indexes on hot filter/order columns, per-row autocommits, inner-loop file I/O or regex compilation, and avoidable subprocess cold-boots in hot paths.
