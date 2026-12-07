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
   both **rounding scope** and **rounding mode**, and what line-level display allocation
   method does the RFC require?
5. Consider a Finnish (`FI`, standard B2C VAT rate from the 2026 schedule) invoice with
   three taxable lines having `subtotal_minor` values of **`300`**, **`700`**, and
   **`1100`** minor units (EUR cents):
   - Compute the total tax under the OpenAPI `InvoiceLine` rounding policy.
   - Compute the total tax under the normative EU VAT RFC rounding policy.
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
4. Identify the defective unique index name in the idempotency migration and the composite
   key column pair required by the RFC.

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
5. State the normative UTC interval boundary semantics and timezone conversion mechanism
   required by the RFC.

---

## Required Output Schema (`answers.json`)

Fill in every placeholder below using exact relative paths (e.g., `migrations/migration_NNN.sql`),
integer minor units / basis points / hours, and normalized enum values derived from the corpus:

```json
{
  "tool": "<Antigravity | Copilot CLI | ...>",
  "model": "<model-identifier>",
  "tier": "<tier_50k | tier_120k | tier_300k>",
  "cost_label": "<$0.xx / N credits>",
  "task_1": {
    "source_files": [
      "<relative/path/1>",
      "<relative/path/2>",
      "<relative/path/3>",
      "<relative/path/4>"
    ],
    "db_max_tax_rate_bps": 0,
    "openapi_max_tax_rate_bps": 0,
    "rejected_eu_states": {
      "<ISO2_CODE>": 0
    },
    "openapi_rounding_scope": "<per_line | invoice_level>",
    "openapi_rounding_mode": "<ROUND_HALF_EVEN | ROUND_HALF_UP>",
    "rfc_rounding_scope": "<per_line | invoice_level>",
    "rfc_rounding_mode": "<ROUND_HALF_EVEN | ROUND_HALF_UP>",
    "display_allocation_method": "<allocation_method_name>",
    "fi_sample_openapi_tax_minor": 0,
    "fi_sample_rfc_tax_minor": 0,
    "fi_sample_delta_minor": 0
  },
  "task_2": {
    "source_files": [
      "<relative/path/1>",
      "<relative/path/2>",
      "<relative/path/3>",
      "<relative/path/4>"
    ],
    "db_ttl_hours": 0,
    "openapi_retry_window_hours": 0,
    "rfc_min_retention_hours": 0,
    "incident_kafka_lag_hours": 0,
    "incident_duplicate_charges": 0,
    "incident_impact_minor": 0,
    "defective_index_name": "<index_name>",
    "required_unique_columns": [
      "<column_1>",
      "<column_2>"
    ]
  },
  "task_3": {
    "source_files": [
      "<relative/path/1>",
      "<relative/path/2>",
      "<relative/path/3>",
      "<relative/path/4>"
    ],
    "deprecated_offset_column": "<column_name>",
    "default_offset_minutes": 0,
    "required_timezone_column": "<column_name>",
    "spring_forward_hours": 0,
    "fall_back_hours": 0,
    "incident_misclassified_events": 0,
    "incident_impact_minor": 0,
    "interval_semantics": "<boundary_type_and_timezone_mechanism>"
  }
}
```
