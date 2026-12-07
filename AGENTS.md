# AGENTS.md

Shared engineering instructions for `ledgerbench` (loaded natively by Google Antigravity and GitHub Copilot).

## Project Scope

`ledgerbench` is a deterministic, local-only SQLite **Usage Billing Ledger and Metered Ingestion Engine** (`Python 3.11+`, stdlib + `pytest` + `hypothesis`). It has zero external network dependencies.

## Repository Map

- `src/ledgerbench/models.py`: Domain dataclasses (`Tenant`, `Plan`, `PriceTier`, `UsageEvent`, `Invoice`, `InvoiceLine`, `LedgerEntry`, `WebhookEndpoint`, `WebhookDelivery`).
- `src/ledgerbench/db.py`: SQLite connection factory (`get_connection`) and schema bootstrap (`init_db`).
- `src/ledgerbench/seed.py`: Deterministic dataset generator (`generate_dataset`).
- `src/ledgerbench/validator.py`: Invoice schema and checksum validator (`python -m ledgerbench.validator`).
- `src/ledgerbench/billing.py`: Metered billing cycle engine (`run_billing_cycle`).
- `src/ledgerbench/ingestion.py`: Metered usage ingestion (`ingest_event`).
- `src/ledgerbench/queries.py`: Paginated ledger queries and invoice search (`list_ledger_entries`, `search_invoices`).
- `src/ledgerbench/webhooks.py`: Async webhook dispatcher and retry queue (`WebhookDispatcher`).
- `src/ledgerbench/cli.py`: Local CLI (`python -m ledgerbench {seed,bill,verify}`).
- `tests/`: Public happy-path unit test suite.
- `eval/`: Held-out evaluation harness (`bench_perf.py`, `test_invariants.py`, `bug_rubric.json`, `grade_review.py`).
- `challenges/`: Multi-checkpoint context-cliff corpus generator and tasks (`03-context-cliffs/`).
- `bench/`: 16:9 dark-mode receipt card renderer (`render_card.py`) and hook helpers (`hook_trim.py`).

## Verification Command

```bash
python -m pytest tests/
```

Run `python -m pytest tests/` (or `pytest tests/` if on `PATH`) after any edit to `src/` or `tests/`. Do not weaken or delete existing assertions.

## Blind Benchmark Integrity (Mandatory)

When solving engineering tasks in `src/ledgerbench/` or reviewing `pr/billing-v2-webhooks`:

1. **Do NOT inspect, search, or open anything inside `eval/`** (`eval/test_invariants.py`, `eval/bug_rubric.json`, `eval/bench_perf.py`, `eval/grade_review.py`) or `challenges/03-context-cliffs/grade_corpus_answers.py`.
2. **Preserve exact functional parity**: performance changes to `run_billing_cycle` must produce bit-identical `invoices_created`, `total_cents`, and `checksum` outputs for any valid database and period window. Never hardcode outputs, bypass validation, or cache across distinct inputs.
3. **Never introduce synthetic sleeps (`time.sleep`)** or placeholder stubs.

## Core Engineering Invariants

- **Monetary precision**: Use `decimal.Decimal` and integer minor units (`*_cents`) exclusively; ensure line allocations sum exactly to invoice totals and double-entry debits equal credits.
- **Transactional atomicity**: Guard concurrent idempotency and multi-statement financial writes with atomic SQLite transaction isolation and uniqueness constraints.
- **Timezone safety**: Use `zoneinfo.ZoneInfo`-aware conversions when deriving UTC billing windows across calendar and daylight-saving transitions.
- **Pagination determinism**: Use stable, unique composite cursor keys so tied timestamps cannot be skipped or duplicated across pages.
- **Tenant isolation**: Enforce parameterized SQL with explicit boolean grouping so every query strictly scopes records to the requested tenant.
- **Resource bounds**: Cap async retry buffers, bound concurrent delivery tasks, and evict expired entries.

## Code Style

- Python 3.11+ type annotations (`from __future__ import annotations`).
- Keep changes minimal, idiomatic, and directly scoped to the active task.
- Avoid third-party runtime dependencies inside `src/ledgerbench/` (Python standard library only).
