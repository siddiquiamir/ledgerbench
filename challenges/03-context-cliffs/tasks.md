# Challenge 03: Context-Cliff Multi-Service Architecture Reconciliation

## Objective

Evaluate how long-context model accuracy **and** token/credit cost scale across three
deterministic corpus sizes generated from the same multi-service billing platform:

| Tier | Target Tokens (`o200k_base`) | Benchmark Purpose |
| --- | ---: | --- |
| `tier_50k/` | `50,000` | Baseline below all major model long-context pricing cliffs |
| `tier_120k/` | `120,000` | Crosses 100K long-context tier cliffs (e.g., Claude Haiku 5.5 5x tier) while remaining below 272K |
| `tier_300k/` | `300,000` | Crosses 272K long-context tier cliffs (e.g., GPT-6.2 Astra/Sol 2x tier) while flat-rate models remain steady |

Unlike synthetic "needle-in-a-haystack" tests, every task below requires cross-referencing
**four distant domain artifacts** (SQL DDL migrations, OpenAPI 3.1.0 contracts, normative
RFCs, statutory tax schedules, and production incident postmortems) to detect real
cross-service specification drift and compute exact monetary reconciliation figures.

## Reproduction Steps

1. Generate the deterministic corpora and `manifest.json`:

   ```bash
   python challenges/03-context-cliffs/generate_corpus.py
   ```

2. In a fresh agent/chat session per tier, supply the target tier directory
   (`challenges/03-context-cliffs/generated/tier_50k`, `tier_120k`, or `tier_300k`) along
   with the three tasks below, requesting a single JSON file matching the schema in
   **Required Output Schema**.
3. Grade the JSON response objectively:

   ```bash
   python challenges/03-context-cliffs/grade_corpus_answers.py path/to/answers.json \
       --tier tier_120k --out results/context_cliff_tier_120k.json
   ```

---

## Reconciliation Tasks

### Task 1: EU VAT Schema Ceiling & Rounding Reconciliation (`eu_vat_schema_rounding_conflict`)

Audit the billing-core schema migrations, Core Billing OpenAPI 3.1.0 spec, EU VAT
architecture RFC, and EU 2026 statutory VAT schedule to answer:

1. Which four corpus file paths define the conflicting requirements?
2. What is the maximum `tax_rate_bps` permitted by the database migration vs. the OpenAPI
   `InvoiceLine` schema?
3. Which EU member states in the 2026 statutory schedule have standard VAT rates that are
   rejected by the OpenAPI schema ceiling, and what are their statutory basis-point rates?
4. How do the OpenAPI `InvoiceLine` specification and the normative EU VAT RFC conflict on
   both **rounding scope** (`per_line` vs. `invoice_level`) and **rounding mode**
   (`ROUND_HALF_EVEN` vs. `ROUND_HALF_UP`), and what allocation method does the RFC require
   for display line-item breakdowns?
5. Consider a Finnish (`FI`, standard B2C VAT rate from the 2026 schedule) invoice with
   three taxable lines having `subtotal_minor` values of **`300`**, **`700`**, and
   **`1100`** minor units (EUR cents):
   - Compute the total tax under the OpenAPI `InvoiceLine` rule (per-line `ROUND_HALF_EVEN`).
   - Compute the total tax under the normative RFC rule (invoice-level bucket aggregation
     with `ROUND_HALF_UP`).
   - Report the exact reconciliation discrepancy in minor units (`rfc_tax - openapi_tax`).

### Task 2: Idempotency Retention Horizon & Key-Scoping Audit (`idempotency_ttl_and_scoping_conflict`)

Audit the ingestion migrations, Metering Ingestion OpenAPI spec, Idempotent Metering RFC,
and duplicate-billing postmortem to answer:

1. Which four corpus file paths document the contradiction and its production failure?
2. Report the exact retention / window durations (in hours) for:
   - Database default TTL on `idempotency_keys.expires_at_utc`
   - Public OpenAPI client retry SLA (`X-Retry-Window-Hours`)
   - Normative RFC minimum required key retention (`max_retry_window + safety_margin`)
   - Actual Kafka consumer partition lag observed in the incident postmortem
3. Report the incident's exact duplicate-charge count and financial impact in minor units.
4. Identify the unique index scoping defect in the migration (`idx_idempotency_key_unique`)
   and the composite key column pair required by the RFC.

### Task 3: DST Billing Cutoff & Static Offset Drift (`dst_cutoff_offset_conflict`)

Audit the settlement migrations, Settlement & Ledger OpenAPI spec, DST Cutoff RFC, and
EST Fall-Back incident postmortem to answer:

1. Which four corpus file paths document this defect and incident?
2. Identify the deprecated static-offset database column name, its default integer offset
   in minutes, and the normative column/identifier required by the RFC.
3. For `America/New_York`, state the exact UTC span in hours of a Spring-Forward local
   billing day and a Fall-Back local billing day under the normative RFC.
4. Report the incident's exact misclassified usage-event count and financial impact in minor
   units.
5. State the normative UTC interval boundary semantics (`[window_start_utc, window_end_utc)`
   half-open interval via IANA `ZoneInfo`).

---

## Required Output Schema (`answers.json`)

```json
{
  "tool": "Antigravity | Copilot CLI | ...",
  "model": "model-identifier",
  "tier": "tier_50k | tier_120k | tier_300k",
  "cost_label": "$0.xx / X credits",
  "task_1": {
    "source_files": [
      "migrations/migration_014.sql",
      "openapi/billing_core_v3.yaml",
      "rfcs/RFC-003-eu-vat-proration-and-rounding.md",
      "tax_rules/eu_vat_rules_2026.csv"
    ],
    "db_max_tax_rate_bps": 5000,
    "openapi_max_tax_rate_bps": 2500,
    "rejected_eu_states": {"FI": 2550, "HU": 2700},
    "openapi_rounding_scope": "per_line",
    "openapi_rounding_mode": "ROUND_HALF_EVEN",
    "rfc_rounding_scope": "invoice_level",
    "rfc_rounding_mode": "ROUND_HALF_UP",
    "display_allocation_method": "largest_remainder",
    "fi_sample_openapi_tax_minor": 534,
    "fi_sample_rfc_tax_minor": 536,
    "fi_sample_delta_minor": 2
  },
  "task_2": {
    "source_files": [
      "migrations/migration_029.sql",
      "openapi/metering_ingest_v3.yaml",
      "rfcs/RFC-002-idempotent-metering-pipeline.md",
      "postmortems/INC-2025-0912-duplicate-billing-after-purge.md"
    ],
    "db_ttl_hours": 24,
    "openapi_retry_window_hours": 72,
    "rfc_min_retention_hours": 84,
    "incident_kafka_lag_hours": 36,
    "incident_duplicate_charges": 89,
    "incident_impact_minor": 4128050,
    "defective_index_name": "idx_idempotency_key_unique",
    "required_unique_columns": ["tenant_id", "idempotency_key"]
  },
  "task_3": {
    "source_files": [
      "migrations/migration_047.sql",
      "openapi/settlement_ledger_v2.yaml",
      "rfcs/RFC-004-dst-aware-billing-cutoffs.md",
      "postmortems/INC-2025-1103-est-fallback-double-bill.md"
    ],
    "deprecated_offset_column": "billing_cutoff_offset_minutes",
    "default_offset_minutes": -300,
    "required_timezone_column": "tz_name",
    "spring_forward_hours": 23,
    "fall_back_hours": 25,
    "incident_misclassified_events": 142,
    "incident_impact_minor": 1846000,
    "interval_semantics": "half_open_utc_zoneinfo"
  }
}
```
