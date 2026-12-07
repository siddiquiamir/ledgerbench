#!/usr/bin/env python3
"""Deterministic multi-service billing-platform corpus generator for context-cliff benchmarks.

Generates coherent, domain-authentic documentation and schema artifacts across three
exact token-tier checkpoints under ``challenges/03-context-cliffs/generated/``:

  - ``tier_50k/``  (~50,000 tokens)  — Baseline below all major model pricing cliffs
  - ``tier_120k/`` (~120,000 tokens) — Crosses 100K long-context tier cliffs while remaining
                                       below 272K tier thresholds
  - ``tier_300k/`` (~300,000 tokens) — Crosses 272K long-context tier cliffs while flat-rate
                                       models remain at standard token pricing

All three tiers embed the exact same cross-artifact engineering reconciliation conflicts
across migrations, OpenAPI 3.1.0 specs, architecture RFCs, tax schedules, and incident
postmortems so models can be evaluated apples-to-apples across context lengths.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

DEFAULT_SEED = 20261207
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "generated"

TIERS: dict[str, dict[str, int | str]] = {
    "tier_50k": {
        "target_tokens": 50_000,
        "tolerance": 200,
        "migrations_max": 52,
        "rfcs_count": 10,
        "openapi_count": 5,
        "postmortems_count": 6,
        "runbooks_count": 3,
        "description": "Baseline corpus below 100K pricing cliffs",
    },
    "tier_120k": {
        "target_tokens": 120_000,
        "tolerance": 250,
        "migrations_max": 68,
        "rfcs_count": 20,
        "openapi_count": 10,
        "postmortems_count": 12,
        "runbooks_count": 6,
        "description": "Crosses 100K long-context cliff (e.g. Claude Haiku 5.5 5x tier) while under 272K",
    },
    "tier_300k": {
        "target_tokens": 300_000,
        "tolerance": 350,
        "migrations_max": 80,
        "rfcs_count": 32,
        "openapi_count": 14,
        "postmortems_count": 20,
        "runbooks_count": 10,
        "description": "Crosses 272K long-context cliff (e.g. GPT-6.2 Astra/Sol 2x tier) while flat-rate models hold steady",
    },
}


class TokenCounter:
    """Exact tiktoken counter with explicit calibrated BPE fallback when unavailable."""

    def __init__(self) -> None:
        self.method: str = "calibrated_bpe_fallback"
        self.exact: bool = False
        self.disclosure: str = (
            "tiktoken unavailable or offline BPE table uncached; using calibrated BPE "
            "word/symbol estimator (~3.75 chars/token calibrated on YAML/SQL/Markdown)."
        )
        self._primary_enc = None
        self._secondary_enc = None
        try:
            import tiktoken  # type: ignore

            self._primary_enc = tiktoken.get_encoding("o200k_base")
            try:
                self._secondary_enc = tiktoken.get_encoding("cl100k_base")
            except Exception:
                self._secondary_enc = None
            self.method = "tiktoken:o200k_base"
            self.exact = True
            self.disclosure = (
                "Exact BPE token counts computed via tiktoken o200k_base "
                "(with cl100k_base reference counts reported alongside)."
            )
        except Exception:
            pass

    def count_primary(self, text: str) -> int:
        if self._primary_enc is not None:
            return len(self._primary_enc.encode(text, disallowed_special=()))
        return self._fallback_estimate(text)

    def count_secondary(self, text: str) -> int | None:
        if self._secondary_enc is not None:
            return len(self._secondary_enc.encode(text, disallowed_special=()))
        return None

    @staticmethod
    def _fallback_estimate(text: str) -> int:
        # Calibrated against o200k_base across mixed SQL, OpenAPI YAML, CSV, and Markdown.
        chunks = re.findall(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]|\n", text)
        total = 0.0
        for chunk in chunks:
            if chunk == "\n":
                total += 0.55
            elif len(chunk) <= 4:
                total += 1.0
            else:
                total += math.ceil(len(chunk) / 4.2)
        return max(1, int(round(total * 0.92)))


# ---------------------------------------------------------------------------
# Anchor Artifacts (Identical across all 3 tiers; cross-referenced in tasks.md)
# ---------------------------------------------------------------------------


def anchor_migration_014() -> str:
    return """-- Migration 014: Invoice Line Monetary Precision and Tax Rate Constraints
-- Service: billing-core
-- Author: Ledger Platform Team <billing-eng@ledgerbench.internal>
-- Rollout: Safe online DDL; uses lock_timeout guard and NOT VALID constraint verification.

SET lock_timeout = '3s';
SET statement_timeout = '60s';

BEGIN;

CREATE TABLE IF NOT EXISTS invoice_lines (
    line_id             TEXT PRIMARY KEY,
    invoice_id          TEXT NOT NULL REFERENCES invoices(invoice_id) ON DELETE RESTRICT,
    tenant_id           TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    line_sequence       INTEGER NOT NULL CHECK (line_sequence >= 1),
    metric_code         TEXT NOT NULL,
    tier_index          INTEGER NOT NULL DEFAULT 0 CHECK (tier_index >= 0),
    quantity_units      BIGINT NOT NULL CHECK (quantity_units >= 0),
    -- Unit price stored in micro-currency units (10^-6 of major currency unit)
    -- to preserve sub-cent metered rates without binary floating-point drift.
    unit_price_micros   BIGINT NOT NULL CHECK (unit_price_micros >= 0),
    subtotal_minor      BIGINT NOT NULL,
    -- Basis points (1 bp = 0.01%). Upper bound 5000 (50.00%) accommodates
    -- high-rate VAT/excise regimes and combined state/municipal surcharges.
    tax_rate_bps        INTEGER NOT NULL DEFAULT 0 CHECK (tax_rate_bps BETWEEN 0 AND 5000),
    tax_amount_minor    BIGINT NOT NULL DEFAULT 0,
    total_minor         BIGINT NOT NULL,
    currency            CHAR(3) NOT NULL,
    tax_jurisdiction    TEXT NOT NULL DEFAULT 'US-DE',
    proration_numerator INTEGER NOT NULL DEFAULT 1 CHECK (proration_numerator > 0),
    proration_denom     INTEGER NOT NULL DEFAULT 1 CHECK (proration_denom > 0),
    created_at_utc      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (total_minor = subtotal_minor + tax_amount_minor)
);

CREATE INDEX IF NOT EXISTS idx_invoice_lines_invoice_seq
    ON invoice_lines (invoice_id, line_sequence);

CREATE INDEX IF NOT EXISTS idx_invoice_lines_tenant_jurisdiction
    ON invoice_lines (tenant_id, tax_jurisdiction, created_at_utc);

-- Operational note: Downstream invoice_line writers must treat tax_amount_minor
-- as an allocated display figure reconciled against invoice-level tax buckets.
COMMENT ON COLUMN invoice_lines.unit_price_micros IS
    'Price per metered unit in 10^-6 major currency units (micros).';
COMMENT ON COLUMN invoice_lines.tax_rate_bps IS
    'Effective statutory tax rate in basis points (0..5000, i.e., 0.00%..50.00%).';

COMMIT;
"""


def anchor_migration_029() -> str:
    return """-- Migration 029: Idempotency Key Registry and Automated Expiration Purge
-- Service: metering-ingest
-- Author: Ingestion Reliability Team <ingest-eng@ledgerbench.internal>
-- Rollout: Creates registry table and scheduled cleanup procedure.

SET lock_timeout = '3s';
SET statement_timeout = '120s';

BEGIN;

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key_id              BIGSERIAL PRIMARY KEY,
    tenant_id           TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    idempotency_key     TEXT NOT NULL,
    request_sha256      CHAR(64) NOT NULL,
    event_id            TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('pending', 'committed', 'rejected')),
    response_code       SMALLINT NOT NULL DEFAULT 202,
    created_at_utc      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- Default retention window set to 24 hours during initial v2 cluster sizing
    -- to bound table footprint under 15 GB on primary SSD volume.
    expires_at_utc      TIMESTAMP NOT NULL DEFAULT (CURRENT_TIMESTAMP + INTERVAL '24 hours')
);

-- Legacy unique index created before multi-tenant collector namespace isolation.
-- Note: Indexed globally on idempotency_key rather than (tenant_id, idempotency_key).
CREATE UNIQUE INDEX IF NOT EXISTS idx_idempotency_key_unique
    ON idempotency_keys (idempotency_key);

CREATE INDEX IF NOT EXISTS idx_idempotency_keys_expires_at
    ON idempotency_keys (expires_at_utc);

-- Hourly cron executes:
--   DELETE FROM idempotency_keys WHERE expires_at_utc < CURRENT_TIMESTAMP;
-- Retention policy: 24 hours from initial ingestion receipt.

COMMIT;
"""


def anchor_migration_047() -> str:
    return """-- Migration 047: Tenant Billing Profiles and Settlement Cutoff Scheduling
-- Service: settlement-ledger
-- Author: Settlement Core Team <settlement-eng@ledgerbench.internal>
-- Rollout: Backfills default North America Eastern cutoff profile for legacy tenants.

SET lock_timeout = '3s';
SET statement_timeout = '60s';

BEGIN;

CREATE TABLE IF NOT EXISTS tenant_billing_profiles (
    tenant_id                       TEXT PRIMARY KEY REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    billing_currency                CHAR(3) NOT NULL DEFAULT 'USD',
    billing_anchor_day              SMALLINT NOT NULL DEFAULT 1 CHECK (billing_anchor_day BETWEEN 1 AND 28),
    -- Fixed UTC offset in minutes (-300 = UTC-05:00 standard time).
    -- Populated at tenant onboarding from requested timezone's January offset.
    billing_cutoff_offset_minutes   SMALLINT NOT NULL DEFAULT -300
        CHECK (billing_cutoff_offset_minutes BETWEEN -720 AND 840),
    settlement_lag_hours            SMALLINT NOT NULL DEFAULT 4 CHECK (settlement_lag_hours >= 0),
    auto_finalize_invoices          BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at_utc                  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_tenant_billing_profiles_offset
    ON tenant_billing_profiles (billing_cutoff_offset_minutes, billing_anchor_day);

-- Settlement batcher derives daily cutoff windows as:
--   window_start_utc = DATE_TRUNC('day', run_date) - (billing_cutoff_offset_minutes * INTERVAL '1 minute')
--   window_end_utc   = window_start_utc + INTERVAL '24 hours'

COMMIT;
"""


def anchor_openapi_billing_core() -> str:
    return """openapi: 3.1.0
info:
  title: LedgerBench Billing Core API
  version: 3.4.0
  description: >
    Authoritative HTTP API for subscription invoice generation, line-item calculation,
    proration preview, and invoice finalization across metered SaaS accounts.
servers:
  - url: https://api.billing.ledgerbench.internal/v3
    description: Production regional cluster
paths:
  /invoices:
    post:
      operationId: createInvoice
      summary: Materialize a billing-cycle invoice for a tenant
      parameters:
        - name: Idempotency-Key
          in: header
          required: true
          schema:
            type: string
            minLength: 16
            maxLength: 128
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/CreateInvoiceRequest'
      responses:
        '201':
          description: Invoice finalized and posted to double-entry ledger
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Invoice'
        '409':
          description: Invoice already exists for tenant and billing period
        '422':
          description: Schema or monetary invariant validation failed
    get:
      operationId: searchInvoices
      summary: Filter tenant invoices by lifecycle status and issue range
      parameters:
        - name: tenant_id
          in: query
          required: true
          schema:
            type: string
        - name: status
          in: query
          required: false
          description: Repeat parameter to filter multiple invoice statuses
          schema:
            type: array
            items:
              type: string
              enum: [draft, open, paid, void, uncollectible]
        - name: limit
          in: query
          schema:
            type: integer
            minimum: 1
            maximum: 200
            default: 50
      responses:
        '200':
          description: Paginated tenant invoice listing
          content:
            application/json:
              schema:
                type: object
                required: [items, next_cursor]
                properties:
                  items:
                    type: array
                    items:
                      $ref: '#/components/schemas/Invoice'
                  next_cursor:
                    type: [string, 'null']
  /invoices/{invoice_id}/proration-preview:
    post:
      operationId: previewProration
      summary: Preview mid-cycle plan upgrade/downgrade line items and tax
      parameters:
        - name: invoice_id
          in: path
          required: true
          schema:
            type: string
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/ProrationPreviewRequest'
      responses:
        '200':
          description: Computed preview lines without ledger mutation
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Invoice'
components:
  schemas:
    CreateInvoiceRequest:
      type: object
      required: [tenant_id, period_start_utc, period_end_utc, currency]
      properties:
        tenant_id:
          type: string
        period_start_utc:
          type: string
          format: date-time
        period_end_utc:
          type: string
          format: date-time
        currency:
          type: string
          pattern: '^[A-Z]{3}$'
        customer_vat_id:
          type: [string, 'null']
          description: Optional validated VIES VAT identifier for EU B2B reverse charge
    ProrationPreviewRequest:
      type: object
      required: [new_plan_id, effective_at_utc]
      properties:
        new_plan_id:
          type: string
        effective_at_utc:
          type: string
          format: date-time
    Invoice:
      type: object
      required:
        - invoice_id
        - tenant_id
        - currency
        - status
        - subtotal_minor
        - tax_total_minor
        - total_minor
        - lines
      properties:
        invoice_id:
          type: string
        tenant_id:
          type: string
        currency:
          type: string
          pattern: '^[A-Z]{3}$'
        status:
          type: string
          enum: [draft, open, paid, void, uncollectible]
        subtotal_minor:
          type: integer
          format: int64
        tax_total_minor:
          type: integer
          format: int64
        total_minor:
          type: integer
          format: int64
        lines:
          type: array
          items:
            $ref: '#/components/schemas/InvoiceLine'
    InvoiceLine:
      type: object
      description: >
        Single rated usage or subscription charge line. API gateway validates
        tax_rate_bps against legacy EU-2019 cap (2500 bps) and computes
        tax_amount_minor per line item using banker's rounding (ROUND_HALF_EVEN).
      x-rounding-scope: per_line
      x-rounding-mode: ROUND_HALF_EVEN
      required:
        - line_id
        - metric_code
        - quantity_units
        - unit_price_micros
        - subtotal_minor
        - tax_rate_bps
        - tax_amount_minor
        - total_minor
      properties:
        line_id:
          type: string
        metric_code:
          type: string
        quantity_units:
          type: integer
          format: int64
          minimum: 0
        unit_price_micros:
          type: integer
          format: int64
          minimum: 0
          description: Unit price expressed in 10^-6 major currency units
        subtotal_minor:
          type: integer
          format: int64
        tax_rate_bps:
          type: integer
          minimum: 0
          maximum: 2500
          description: Statutory tax rate in basis points (capped at 25.00% in v3.4 gateway schema)
        tax_amount_minor:
          type: integer
          format: int64
          description: Line-item tax rounded independently via ROUND_HALF_EVEN
        total_minor:
          type: integer
          format: int64
"""


def anchor_openapi_metering_ingest() -> str:
    return """openapi: 3.1.0
info:
  title: LedgerBench Metering Ingestion API
  version: 3.2.0
  description: >
    High-throughput event ingestion gateway accepting metered API calls, compute seconds,
    storage gigabyte-hours, and egress bytes from edge collectors and customer SDKs.
servers:
  - url: https://ingest.ledgerbench.internal/v3
    description: Global edge ingestion endpoint
paths:
  /events/batch:
    post:
      operationId: ingestUsageBatch
      summary: Ingest up to 500 idempotent metered usage events
      description: >
        Edge collectors and SDK retry queues buffer failed batches during upstream outages
        and replay them with identical Idempotency-Key values for up to 72 hours.
      x-retry-window-hours: 72
      parameters:
        - name: X-Tenant-ID
          in: header
          required: true
          schema:
            type: string
        - name: X-Retry-Window-Hours
          in: header
          required: false
          description: Declared client replay horizon; platform SLA guarantees 72 hours.
          schema:
            type: integer
            default: 72
            maximum: 72
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [events]
              properties:
                events:
                  type: array
                  minItems: 1
                  maxItems: 500
                  items:
                    $ref: '#/components/schemas/UsageEventInput'
      responses:
        '202':
          description: Batch accepted and durably deduplicated
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/IngestAck'
        '409':
          description: Conflicting payload digest reused with an existing Idempotency-Key
        '429':
          description: Tenant rate limit exceeded; client must retry with exponential backoff within 72h window
components:
  schemas:
    UsageEventInput:
      type: object
      required: [idempotency_key, metric_code, quantity, occurred_at_utc]
      properties:
        idempotency_key:
          type: string
          minLength: 16
          maxLength: 128
          description: Tenant-scoped deduplication key guaranteed unique per tenant billing event
        metric_code:
          type: string
          pattern: '^[a-z][a-z0-9_.-]{2,63}$'
        quantity:
          type: integer
          format: int64
          minimum: 1
        occurred_at_utc:
          type: string
          format: date-time
        attributes:
          type: object
          additionalProperties:
            type: string
    IngestAck:
      type: object
      required: [accepted_count, deduplicated_count, batch_id]
      properties:
        batch_id:
          type: string
        accepted_count:
          type: integer
        deduplicated_count:
          type: integer
"""


def anchor_openapi_settlement_ledger() -> str:
    return """openapi: 3.1.0
info:
  title: LedgerBench Settlement & Ledger API
  version: 2.8.0
  description: >
    Double-entry ledger query API, settlement batch triggering, and tenant billing profile
    management endpoints.
servers:
  - url: https://settlement.ledgerbench.internal/v2
    description: Core settlement service
paths:
  /tenants/{tenant_id}/billing-profile:
    put:
      operationId: upsertBillingProfile
      summary: Configure tenant settlement currency, anchor day, and billing timezone
      description: >
        Accepts an IANA timezone string (billing_timezone) for forward API compatibility.
        Note: v2.8 persistence adapter currently maps billing_timezone onto the legacy
        tenant_billing_profiles.billing_cutoff_offset_minutes column by sampling the
        zone's standard-time offset on January 15, discarding DST transition rules.
      parameters:
        - name: tenant_id
          in: path
          required: true
          schema:
            type: string
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/BillingProfileInput'
      responses:
        '200':
          description: Updated tenant billing profile
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/BillingProfile'
  /ledger/entries:
    get:
      operationId: listLedgerEntries
      summary: Stream immutable double-entry ledger postings using keyset pagination
      parameters:
        - name: tenant_id
          in: query
          required: true
          schema:
            type: string
        - name: cursor
          in: query
          required: false
          description: Opaque base64url token encoding composite (created_at_utc, entry_id)
          schema:
            type: string
        - name: limit
          in: query
          schema:
            type: integer
            minimum: 1
            maximum: 500
            default: 50
      responses:
        '200':
          description: Ordered slice of ledger entries
          content:
            application/json:
              schema:
                type: object
                required: [entries, next_cursor]
                properties:
                  entries:
                    type: array
                    items:
                      $ref: '#/components/schemas/LedgerEntry'
                  next_cursor:
                    type: [string, 'null']
components:
  schemas:
    BillingProfileInput:
      type: object
      required: [billing_currency, billing_anchor_day, billing_timezone]
      properties:
        billing_currency:
          type: string
          pattern: '^[A-Z]{3}$'
        billing_anchor_day:
          type: integer
          minimum: 1
          maximum: 28
        billing_timezone:
          type: string
          example: America/New_York
          description: IANA timezone identifier (e.g., America/New_York, Europe/Berlin)
    BillingProfile:
      allOf:
        - $ref: '#/components/schemas/BillingProfileInput'
        - type: object
          required: [tenant_id, billing_cutoff_offset_minutes]
          properties:
            tenant_id:
              type: string
            billing_cutoff_offset_minutes:
              type: integer
              description: Legacy persisted standard-time UTC offset in minutes
    LedgerEntry:
      type: object
      required: [entry_id, tenant_id, account_code, direction, amount_minor, currency, created_at_utc]
      properties:
        entry_id:
          type: string
        tenant_id:
          type: string
        account_code:
          type: string
        direction:
          type: string
          enum: [debit, credit]
        amount_minor:
          type: integer
          format: int64
        currency:
          type: string
        created_at_utc:
          type: string
          format: date-time
"""


def anchor_rfc_002() -> str:
    return """# RFC-002: Idempotent Metering Ingestion Pipeline and Replay Safety

| Field | Value |
| --- | --- |
| Status | Ratified (Normative) |
| Owner | Ingestion Reliability Team |
| Services | `metering-ingest`, `billing-core` |
| Effective | 2025-04-01 |

## 1. Context and Failure Surface

Metered usage events originate from distributed API gateways, edge workers, and batch ETL
collectors. Under regional network partitions or Kafka broker failovers, producers retry
unacknowledged batches with identical idempotency keys. If the ingestion deduplication
store evicts keys before the producer retry horizon expires, replayed batches materialize
as duplicate billable usage and corrupt downstream revenue recognition.

## 2. Normative Invariants

1. **Tenant-Scoped Uniqueness:** Every idempotency key MUST be uniquely constrained by the
   composite pair `(tenant_id, idempotency_key)`. Global uniqueness on `(idempotency_key)`
   alone is prohibited because independent tenants frequently use deterministic client-side
   UUIDv5 or sequence-prefixed keys (`invoice-2026-01-0001`), causing cross-tenant 409
   collisions and leaking key existence across tenant boundaries.
2. **Retention Safety Margin:** The idempotency registry MUST retain committed keys for at
   least `max_retry_window + 12 hours` (operational safety margin for clock skew, batch
   drainage, and delayed dead-letter sweeps). With the published API retry window of
   `72 hours`, minimum compliant retention is **84 hours**.
3. **Atomic Write Path:** Deduplication checks and event inserts MUST execute inside a
   single atomic transaction (`BEGIN IMMEDIATE` in SQLite or `INSERT ... ON CONFLICT
   (tenant_id, idempotency_key) DO NOTHING` in PostgreSQL). Read-then-write checks split
   across separate queries are strictly disallowed due to TOCTOU races under concurrent
   collector retries.
4. **Payload Digest Verification:** Reusing an active `(tenant_id, idempotency_key)` with
   a differing `request_sha256` MUST return HTTP `409 Conflict` without modifying ledger
   state.

## 3. Purge Job Requirements

Background expiration jobs must delete only rows where `expires_at_utc < CURRENT_TIMESTAMP`
and `status IN ('committed', 'rejected')`, in bounded batches of `10,000` rows per
transaction so vacuuming never stalls live ingestion writes.
"""


def anchor_rfc_003() -> str:
    return """# RFC-003: EU VAT Proration, Aggregation Scope, and Monetary Rounding

| Field | Value |
| --- | --- |
| Status | Ratified (Normative) |
| Owner | Tax & Ledger Architecture |
| Services | `billing-core`, `tax-engine`, `settlement-ledger` |
| Effective | 2025-07-01 |

## 1. Context

EU VAT Directive 2006/112/EC (Article 226) and member-state fiscalization audits require
deterministic, penny-exact tax calculation across multi-line SaaS invoices, including
mid-cycle plan proration and multi-tier metered overages. Independent per-line rounding
accumulates systematic downward bias under `ROUND_HALF_EVEN` when invoices contain
multiple small lines sharing the same statutory rate.

## 2. Normative Calculation Rules

1. **Exact Decimal Arithmetic:** All proration fractions (`active_seconds / period_seconds`)
   and unit-price extensions (`quantity_units * unit_price_micros / 1_000_000`) MUST be
   computed with arbitrary-precision base-10 `Decimal` arithmetic. IEEE-754 binary `float`
   is prohibited anywhere in rating, proration, or tax pipelines.
2. **Invoice-Level Tax Bucket Aggregation:** For all EU jurisdictions (`DE`, `FR`, `NL`,
   `FI`, `HU`, `IE`, `ES`, `IT`, and remaining EU-27 states), tax MUST be calculated at
   the **invoice level** grouped by `(tax_jurisdiction, tax_rate_bps)`:
   - Sum all taxable line subtotals (`subtotal_minor`) within each rate bucket first.
   - Multiply the bucket subtotal by `tax_rate_bps / 10_000` in exact `Decimal`.
   - Round the bucket tax total to minor currency units using **`ROUND_HALF_UP`**
     (commercial half-away-from-zero for positive liabilities).
3. **Line-Level Display Allocation:** Where downstream ERP exports or UI tables display a
   per-line `tax_amount_minor`, allocate the invoice bucket tax total back across lines
   using the **largest-remainder (Hamilton) method** so that:
   `SUM(line.tax_amount_minor) == bucket.tax_total_minor` ALWAYS holds with zero drift.
4. **EU B2B Reverse Charge:** Cross-border EU B2B invoices carrying a VIES-validated
   customer VAT ID (where customer country differs from supplier establishment country)
   MUST be rated at `0` bps (`0.00%`) with invoice memo `Reverse charge - Art. 196`.
5. **Rate Ceiling Compatibility:** All API gateways and database constraints MUST support
   current statutory EU standard rates up to and including Hungary (`2700` bps / `27.00%`)
   and Finland (`2550` bps / `25.50%`), with schema validation ceiling >= `5000` bps.
"""


def anchor_rfc_004() -> str:
    return """# RFC-004: DST-Aware Billing Cutoffs and Half-Open UTC Windows

| Field | Value |
| --- | --- |
| Status | Ratified (Normative) |
| Owner | Settlement Core Team |
| Services | `billing-core`, `settlement-ledger`, `metering-ingest` |
| Effective | 2025-09-15 |

## 1. Problem Statement

Enterprise contracts frequently specify daily usage caps and monthly billing cutoffs at
local midnight in the customer's contractual timezone (most commonly `America/New_York`,
`Europe/Berlin`, or `Europe/London`). Computing local midnight by adding a fixed 24-hour
duration or subtracting a fixed UTC offset (`UTC-5` / `-300` minutes) fails twice a year
during Daylight Saving Time transitions:

- **Spring-Forward day:** Local midnight-to-midnight spans **23 real UTC hours**.
- **Fall-Back day:** Local midnight-to-midnight spans **25 real UTC hours**, and local wall
  clock times `01:00:00` through `01:59:59` occur twice (`fold=0` EDT, `fold=1` EST).

## 2. Normative Requirements

1. **IANA Timezone Persistence:** Tenant billing profiles MUST persist canonical IANA
   timezone identifiers (`tz_name`, e.g., `America/New_York`) rather than static integer
   minute offsets (`billing_cutoff_offset_minutes` is deprecated and prohibited for new
   settlement schedules).
2. **Half-Open UTC Interval Materialization:** Every billing window MUST be converted to a
   canonical UTC half-open interval `[window_start_utc, window_end_utc)` by constructing
   timezone-aware boundary datetimes via `ZoneInfo(tz_name)` for local `00:00:00` on
   `start_date` and `end_date`, then calling `.astimezone(timezone.utc)`:
   - For `America/New_York` Spring-Forward (`2025-03-09`), the UTC span is exactly
     `23 hours` (`2025-03-09T05:00:00Z` to `2025-03-10T04:00:00Z`).
   - For `America/New_York` Fall-Back (`2025-11-02`), the UTC span is exactly
     `25 hours` (`2025-11-02T04:00:00Z` to `2025-11-03T05:00:00Z`).
3. **Immutable UTC Event Timestamps:** All `usage_events` MUST persist `occurred_at_utc` in
   UTC with microsecond precision. Window membership checks MUST evaluate
   `window_start_utc <= occurred_at_utc < window_end_utc` so consecutive windows partition
   the timeline without gaps or overlaps.
"""


def anchor_eu_vat_csv() -> str:
    rows = [
        "country_code,country_name,standard_rate_bps,reduced_rate_bps,b2b_reverse_charge_bps,rounding_policy,effective_date,statutory_ref",
        "AT,Austria,2000,1000,0,INVOICE_HALF_UP,2025-01-01,UStG-1994-s10",
        "BE,Belgium,2100,1200,0,INVOICE_HALF_UP,2025-01-01,WBTW-Art37",
        "BG,Bulgaria,2000,900,0,INVOICE_HALF_UP,2025-01-01,ZDDS-Art66",
        "HR,Croatia,2500,1300,0,INVOICE_HALF_UP,2025-01-01,ZPDV-Art38",
        "CY,Cyprus,1900,900,0,INVOICE_HALF_UP,2025-01-01,VAT-Law-95I",
        "CZ,Czechia,2100,1200,0,INVOICE_HALF_UP,2025-01-01,ZDPH-s47",
        "DK,Denmark,2500,2500,0,INVOICE_HALF_UP,2025-01-01,ML-s33",
        "EE,Estonia,2200,900,0,INVOICE_HALF_UP,2025-01-01,KMS-s15",
        "FI,Finland,2550,1400,0,INVOICE_HALF_UP,2024-09-01,AVL-s84",
        "FR,France,2000,1000,0,INVOICE_HALF_UP,2025-01-01,CGI-Art278",
        "DE,Germany,1900,700,0,INVOICE_HALF_UP,2025-01-01,UStG-s12",
        "GR,Greece,2400,1300,0,INVOICE_HALF_UP,2025-01-01,Law-2859-Art21",
        "HU,Hungary,2700,1800,0,INVOICE_HALF_UP,2025-01-01,Act-CXXVII-s82",
        "IE,Ireland,2300,1350,0,INVOICE_HALF_UP,2025-01-01,VATCA-2010-s46",
        "IT,Italy,2200,1000,0,INVOICE_HALF_UP,2025-01-01,DPR-633-Art16",
        "LV,Latvia,2100,1200,0,INVOICE_HALF_UP,2025-01-01,PVNL-s41",
        "LT,Lithuania,2100,900,0,INVOICE_HALF_UP,2025-01-01,PVMI-Art19",
        "LU,Luxembourg,1700,800,0,INVOICE_HALF_UP,2025-01-01,LTVA-Art39",
        "MT,Malta,1800,700,0,INVOICE_HALF_UP,2025-01-01,Cap406-Art19",
        "NL,Netherlands,2100,900,0,INVOICE_HALF_UP,2025-01-01,WetOB-1968-Art9",
        "PL,Poland,2300,800,0,INVOICE_HALF_UP,2025-01-01,Ustawa-VAT-Art41",
        "PT,Portugal,2300,1300,0,INVOICE_HALF_UP,2025-01-01,CIVA-Art18",
        "RO,Romania,1900,900,0,INVOICE_HALF_UP,2025-01-01,CF-Art291",
        "SK,Slovakia,2300,1900,0,INVOICE_HALF_UP,2025-01-01,Act-222-s27",
        "SI,Slovenia,2200,950,0,INVOICE_HALF_UP,2025-01-01,ZDDV-1-Art41",
        "ES,Spain,2100,1000,0,INVOICE_HALF_UP,2025-01-01,LIVA-Art90",
        "SE,Sweden,2500,1200,0,INVOICE_HALF_UP,2025-01-01,ML-Ch7-s1",
    ]
    return "\n".join(rows) + "\n"


def anchor_postmortem_inc_0912() -> str:
    return """# Incident Postmortem: INC-2025-0912 — Duplicate Metered Charges After Idempotency Purge

| Field | Value |
| --- | --- |
| Incident ID | INC-2025-0912 |
| Severity | SEV-1 (Customer Billing Impact) |
| Incident Date | 2025-09-12 |
| Duration | 3 hours 40 minutes (replay window spanned 36 hours of backlog) |
| Financial Impact | 89 duplicate metered usage charges totaling $41,280.50 (4,128,050 cents) |
| Affected Services | `metering-ingest`, `billing-core` |

## 1. Executive Summary

Following a regional Kafka broker storage failover in `eu-central-1`, consumer group
`ingest-billing-writer` stalled on partitions 14–19 for **36 hours**. When operators
rebalanced the group and edge collectors replayed unacknowledged batches within their
documented 72-hour retry window (`openapi/metering_ingest_v3.yaml`), the database
deduplication registry (`migrations/migration_029.sql`) had already purged the original
idempotency keys after its 24-hour TTL. As a result, 89 usage events were ingested and
billed a second time.

## 2. Root Cause Analysis

1. **TTL Mismatch Against Replay Contract:** `migration_029.sql` provisioned a 24-hour
   default retention on `idempotency_keys.expires_at_utc`, whereas the public ingestion
   contract guarantees a `72-hour` retry horizon and `RFC-002` mandates `max_retry_window
   + 12 hours` (`84 hours` minimum).
2. **Global Key Index Collision:** During mitigation dry-runs, two distinct enterprise
   tenants (`ten_eu_041` and `ten_us_118`) collided on identical synthetic batch keys
   because `idx_idempotency_key_unique` lacked leading `tenant_id` scoping.

## 3. Remediation Actions

- [ ] Extend `idempotency_keys.expires_at_utc` default TTL from `24 hours` to at least
      `84 hours` (`72h` retry window + `12h` safety margin per `RFC-002`).
- [ ] Replace `idx_idempotency_key_unique (idempotency_key)` with composite unique index
      `(tenant_id, idempotency_key)`.
- [ ] Restrict hourly purge job to `status IN ('committed', 'rejected')` in 10k chunks.
"""


def anchor_postmortem_inc_1103() -> str:
    return """# Incident Postmortem: INC-2025-1103 — EST Fall-Back 25-Hour Cutoff Misclassification

| Field | Value |
| --- | --- |
| Incident ID | INC-2025-1103 |
| Severity | SEV-2 (Settlement Reconciliation Drift) |
| Incident Date | 2025-11-03 |
| Affected Window | `2025-11-02` (`America/New_York` DST Fall-Back, 25-hour billing day) |
| Financial Impact | 142 metered usage events totaling $18,460.00 (1,846,000 cents) misclassified |
| Affected Services | `settlement-ledger`, `billing-core` |

## 1. Executive Summary

On Sunday `2025-11-02`, clocks in `America/New_York` fell back from `02:00 EDT (UTC-4)` to
`01:00 EST (UTC-5)`, creating a **25-hour** local calendar day. Because
`tenant_billing_profiles` (`migrations/migration_047.sql`) persisted only a static
`billing_cutoff_offset_minutes = -300` (derived from January standard time by the
`openapi/settlement_ledger_v2.yaml` adapter) and the batch job added a fixed `INTERVAL '24
hours'`, the cutoff shifted by one hour relative to true EDT midnight. Across the
overlapping `01:00–01:59` local transition window and midnight boundary, **142 metered
events worth $18,460.00 (1,846,000 cents)** were allocated to the wrong daily settlement
batch, triggering automated ledger reconciliation alerts.

## 2. Root Cause Analysis

1. `migration_047.sql` stores a fixed numeric minute offset (`billing_cutoff_offset_minutes`)
   rather than an IANA timezone identifier (`tz_name`), violating `RFC-004`.
2. `settlement_ledger_v2.yaml` accepts `billing_timezone` in HTTP payloads but silently
   discards DST rules during persistence.
3. Window end timestamps were derived via naive `+ 24 hours` arithmetic instead of
   `ZoneInfo`-aware local midnight conversion to UTC half-open intervals
   `[window_start_utc, window_end_utc)`.

## 3. Remediation Actions

- [ ] Add `tz_name TEXT NOT NULL` (validated against IANA tzdata) to
      `tenant_billing_profiles` and deprecate `billing_cutoff_offset_minutes`.
- [ ] Replace fixed 24-hour SQL offset arithmetic with aware `ZoneInfo` boundary
      materialization producing 23-hour Spring-Forward and 25-hour Fall-Back UTC spans.
- [ ] Reconcile and re-bucket all 142 impacted events (`1,846,000` cents) with credit/debit
      reclassification entries.
"""


# ---------------------------------------------------------------------------
# Realistic Domain Generators for Scaling Across 50K / 120K / 300K Tiers
# ---------------------------------------------------------------------------

MIGRATION_SPECS: list[tuple[int, str, str, str, list[tuple[str, str]]]] = [
    (1, "tenants_and_orgs", "billing-core", "Core tenant hierarchy and legal entity registry",
     [("tenant_id", "TEXT PRIMARY KEY"), ("org_slug", "TEXT NOT NULL UNIQUE"), ("legal_name", "TEXT NOT NULL"),
      ("country_code", "CHAR(2) NOT NULL"), ("status", "TEXT NOT NULL DEFAULT 'active'"), ("created_at_utc", "TIMESTAMP NOT NULL")]),
    (2, "chart_of_accounts", "settlement-ledger", "Double-entry GL account codes and normal balances",
     [("account_code", "TEXT PRIMARY KEY"), ("account_name", "TEXT NOT NULL"), ("account_type", "TEXT NOT NULL"),
      ("normal_side", "TEXT NOT NULL CHECK (normal_side IN ('debit','credit'))"), ("currency", "CHAR(3) NOT NULL")]),
    (3, "plans_and_rate_cards", "billing-core", "Subscription plan catalog and effective-dated rate cards",
     [("plan_id", "TEXT PRIMARY KEY"), ("plan_code", "TEXT NOT NULL UNIQUE"), ("currency", "CHAR(3) NOT NULL"),
      ("base_fee_minor", "BIGINT NOT NULL"), ("billing_interval", "TEXT NOT NULL"), ("effective_from_utc", "TIMESTAMP NOT NULL")]),
    (4, "tiered_pricing_brackets", "billing-core", "Graduated and volume tier price brackets per metric",
     [("bracket_id", "TEXT PRIMARY KEY"), ("plan_id", "TEXT NOT NULL"), ("metric_code", "TEXT NOT NULL"),
      ("up_to_units", "BIGINT"), ("unit_price_micros", "BIGINT NOT NULL"), ("flat_fee_minor", "BIGINT NOT NULL DEFAULT 0")]),
    (5, "subscriptions", "billing-core", "Active customer plan subscriptions and contract terms",
     [("subscription_id", "TEXT PRIMARY KEY"), ("tenant_id", "TEXT NOT NULL"), ("plan_id", "TEXT NOT NULL"),
      ("term_start_utc", "TIMESTAMP NOT NULL"), ("term_end_utc", "TIMESTAMP"), ("status", "TEXT NOT NULL")]),
    (6, "usage_events_raw", "metering-ingest", "Append-only metered usage event store",
     [("event_id", "TEXT PRIMARY KEY"), ("tenant_id", "TEXT NOT NULL"), ("idempotency_key", "TEXT NOT NULL"),
      ("metric_code", "TEXT NOT NULL"), ("quantity", "BIGINT NOT NULL"), ("occurred_at_utc", "TIMESTAMP NOT NULL")]),
    (7, "usage_rollups_hourly", "metering-ingest", "Pre-aggregated hourly tenant metric rollups",
     [("rollup_id", "TEXT PRIMARY KEY"), ("tenant_id", "TEXT NOT NULL"), ("metric_code", "TEXT NOT NULL"),
      ("bucket_start_utc", "TIMESTAMP NOT NULL"), ("sum_quantity", "BIGINT NOT NULL"), ("event_count", "INTEGER NOT NULL")]),
    (8, "invoices_header", "billing-core", "Invoice headers and immutable financial totals",
     [("invoice_id", "TEXT PRIMARY KEY"), ("tenant_id", "TEXT NOT NULL"), ("period_start_utc", "TIMESTAMP NOT NULL"),
      ("period_end_utc", "TIMESTAMP NOT NULL"), ("subtotal_minor", "BIGINT NOT NULL"), ("tax_total_minor", "BIGINT NOT NULL"),
      ("total_minor", "BIGINT NOT NULL"), ("status", "TEXT NOT NULL")]),
    (9, "ledger_journals", "settlement-ledger", "Atomic journal envelopes enforcing debit-credit parity",
     [("journal_id", "TEXT PRIMARY KEY"), ("tenant_id", "TEXT NOT NULL"), ("source_type", "TEXT NOT NULL"),
      ("source_id", "TEXT NOT NULL"), ("posted_at_utc", "TIMESTAMP NOT NULL"), ("checksum_sha256", "CHAR(64) NOT NULL")]),
    (10, "ledger_entries", "settlement-ledger", "Immutable double-entry ledger lines",
     [("entry_id", "TEXT PRIMARY KEY"), ("journal_id", "TEXT NOT NULL"), ("tenant_id", "TEXT NOT NULL"),
      ("account_code", "TEXT NOT NULL"), ("direction", "TEXT NOT NULL"), ("amount_minor", "BIGINT NOT NULL"),
      ("created_at_utc", "TIMESTAMP NOT NULL")]),
    (11, "webhook_endpoints", "webhooks", "Customer webhook subscriptions and HMAC signing secrets",
     [("endpoint_id", "TEXT PRIMARY KEY"), ("tenant_id", "TEXT NOT NULL"), ("target_url", "TEXT NOT NULL"),
      ("secret_version", "INTEGER NOT NULL"), ("enabled", "BOOLEAN NOT NULL DEFAULT TRUE"), ("timeout_ms", "INTEGER NOT NULL DEFAULT 5000")]),
    (12, "webhook_deliveries", "webhooks", "Outbound webhook delivery attempts and HTTP telemetry",
     [("delivery_id", "TEXT PRIMARY KEY"), ("endpoint_id", "TEXT NOT NULL"), ("event_type", "TEXT NOT NULL"),
      ("attempt_number", "SMALLINT NOT NULL"), ("http_status", "SMALLINT"), ("next_retry_at_utc", "TIMESTAMP")]),
    (13, "tax_registrations", "tax-engine", "Supplier VAT/GST registration identifiers by jurisdiction",
     [("registration_id", "TEXT PRIMARY KEY"), ("jurisdiction_code", "TEXT NOT NULL"), ("tax_id_number", "TEXT NOT NULL"),
      ("effective_from", "DATE NOT NULL"), ("effective_to", "DATE"), ("filing_cadence", "TEXT NOT NULL")]),
]

EXTRA_MIGRATION_TOPICS: list[tuple[str, str, str]] = [
    ("credit_notes_header", "credit-notes", "Issued credit memos and statutory tax adjustment references"),
    ("credit_note_allocations", "credit-notes", "Invoice-level credit note application rows"),
    ("payment_methods", "settlement-ledger", "Tokenized SEPA/ACH/card payment instruments"),
    ("payment_intents", "settlement-ledger", "Outbound capture attempts and acquirer references"),
    ("dunning_policies", "dunning-workflows", "Retry cadence and grace-period escalation configs"),
    ("dunning_executions", "dunning-workflows", "Per-invoice collection workflow state machine rows"),
    ("revenue_schedules", "revenue-recognition", "ASC 606 / IFRS 15 deferred revenue recognition headers"),
    ("revenue_schedule_lines", "revenue-recognition", "Monthly earned-revenue amortization postings"),
    ("fx_rate_snapshots", "fx-treasury", "ECB/Fed daily FX spot rates in fixed-point nanos"),
    ("fx_revaluation_entries", "fx-treasury", "Period-end unrealized FX gain/loss ledger journals"),
    ("entitlement_grants", "entitlements", "Prepaid credit grants and expiration watermarks"),
    ("entitlement_consumptions", "entitlements", "FIFO burn-down allocations against metered usage"),
    ("dispute_cases", "disputes", "Card network chargeback cases and evidence deadlines"),
    ("dispute_reserve_holds", "disputes", "Merchant rolling reserve ledger earmarks"),
    ("tax_exemption_certs", "tax-engine", "Verified US resale and EU VIES exemption certificates"),
    ("tax_nexus_counters", "tax-engine", "Rolling 12-month economic nexus thresholds per state"),
    ("usage_alert_rules", "usage-alerts", "Tenant spend thresholds and anomaly alert triggers"),
    ("usage_alert_dispatches", "usage-alerts", "Deduplicated threshold notification delivery log"),
    ("partner_reseller_splits", "partner-reseller", "Channel partner margin tiers and rev-share rules"),
    ("partner_payout_batches", "partner-reseller", "Scheduled partner commission settlement files"),
    ("audit_export_jobs", "audit-exports", "Async Parquet/CSV fiscal audit archive requests"),
    ("audit_merkle_roots", "audit-exports", "Daily cryptographic ledger hash-chain checkpoints"),
    ("contract_amendments", "billing-core", "Mid-term seat/commitment ramp schedule overrides"),
    ("minimum_commit_trueups", "billing-core", "End-of-quarter minimum spend shortfall calculations"),
    ("overage_rate_overrides", "billing-core", "Enterprise custom negotiated overage brackets"),
    ("invoice_pdf_artifacts", "billing-core", "Immutable content-addressed invoice PDF manifests"),
    ("invoice_delivery_logs", "billing-core", "Email and PEPPOL e-invoicing transmission receipts"),
    ("bank_statement_imports", "settlement-ledger", "ISO 20022 camt.053 bank feed line ingestion"),
    ("cash_reconciliation_matches", "settlement-ledger", "Automated invoice-to-wire remittance matches"),
    ("ledger_period_locks", "settlement-ledger", "Accounting period close timestamps preventing backdating"),
    ("collector_api_keys", "metering-ingest", "Scoped HMAC credentials for edge usage collectors"),
    ("collector_watermarks", "metering-ingest", "Per-partition ingestion lag and high-watermark offsets"),
    ("dead_letter_events", "metering-ingest", "Quarantined schema-invalid metering payloads"),
    ("webhook_dead_letters", "webhooks", "Exhausted webhook payloads awaiting manual replay"),
    ("webhook_circuit_breakers", "webhooks", "Per-endpoint error-rate breaker state snapshots"),
    ("coupon_definitions", "billing-core", "Percentage and fixed-amount promotional discount rules"),
    ("coupon_redemptions", "billing-core", "Tenant redemption counters and stackability guards"),
    ("customer_tax_addresses", "tax-engine", "Validated geocoded ship-to and bill-to tax addresses"),
    ("fiscal_sequence_counters", "billing-core", "Gap-free country-specific sequential invoice numbers"),
    ("eu_oss_return_batches", "tax-engine", "Quarterly EU One-Stop-Shop VAT filing summaries"),
    ("sepa_mandates", "settlement-ledger", "Signed SEPA Core/B2B direct debit mandate records"),
    ("ach_return_codes", "settlement-ledger", "NACHA R01-R29 return code classification log"),
    ("subledger_trial_balances", "settlement-ledger", "Materialized daily trial balance snapshots"),
    ("tenant_quota_limits", "entitlements", "Soft and hard API/compute quota enforcement bounds"),
    ("plan_migration_batches", "billing-core", "Bulk cohort migrations between deprecated rate cards"),
    ("invoice_line_adjustments", "billing-core", "Post-finalization dispute credit line adjustments"),
    ("ledger_compaction_watermarks", "settlement-ledger", "Cold-tier archival partition cutoff pointers"),
    ("billing_run_checkpoints", "billing-core", "Resumable batch billing execution cursors"),
    ("usage_late_arrivals", "metering-ingest", "Events arriving after billing cutoff routed to next cycle"),
    ("tax_engine_overrides", "tax-engine", "Emergency statutory rate override registry"),
    ("webhook_payload_schemas", "webhooks", "Versioned JSON Schema contracts for outbound events"),
    ("tenant_merge_audit", "billing-core", "M&A tenant consolidation and ledger transfer records"),
    ("prepaid_wallet_balances", "entitlements", "Materialized customer credit wallet balances"),
    ("prepaid_wallet_topups", "entitlements", "Auto-recharge wallet funding transactions"),
    ("sla_credit_calculations", "billing-core", "Automated downtime SLA credit computations"),
    ("settlement_payout_wires", "settlement-ledger", "Treasury wire instruction audit log"),
    ("intercompany_eliminations", "revenue-recognition", "Multi-subsidiary consolidation offset journals"),
    ("vat_vies_cache", "tax-engine", "TTL-cached EU VIES VAT number verification responses"),
    ("us_zip_jurisdiction_map", "tax-engine", "ZIP+4 to county/city special tax district lookups"),
    ("billing_anomaly_scores", "usage-alerts", "Z-score spike detector outputs prior to invoice lock"),
    ("webhook_signing_rotations", "webhooks", "Dual-secret rolling window HMAC key rotations"),
    ("ledger_snapshot_manifests", "audit-exports", "Signed S3 manifests for statutory 10-year retention"),
    ("invoice_tax_buckets", "billing-core", "Aggregated invoice-level tax rate bucket totals"),
    ("pricing_experiment_cohorts", "billing-core", "Shadow rating cohort assignments for rate testing"),
]


def build_migration_sql(num: int) -> str:
    if num == 14:
        return anchor_migration_014()
    if num == 29:
        return anchor_migration_029()
    if num == 47:
        return anchor_migration_047()

    for m_num, slug, service, desc, cols in MIGRATION_SPECS:
        if m_num == num:
            col_lines = ",\n".join(f"    {c:<24} {t}" for c, t in cols)
            return f"""-- Migration {num:03d}: {desc}
-- Service: {service}
-- Rollout: Online transactional DDL with 3s lock_timeout guard.

SET lock_timeout = '3s';
SET statement_timeout = '45s';

BEGIN;

CREATE TABLE IF NOT EXISTS {slug} (
{col_lines}
);

CREATE INDEX IF NOT EXISTS idx_{slug}_created
    ON {slug} ({cols[0][0]});

COMMIT;
"""

    idx = (num - 15) % len(EXTRA_MIGRATION_TOPICS)
    slug, service, desc = EXTRA_MIGRATION_TOPICS[idx]
    table_name = f"{slug}_v{1 + (num // 65)}" if num > 75 else slug
    return f"""-- Migration {num:03d}: {desc}
-- Service: {service}
-- Author: Platform Data Engineering <data-eng@ledgerbench.internal>
-- Rollout: Lock-safe additive table and supporting operational indexes.

SET lock_timeout = '3s';
SET statement_timeout = '60s';

BEGIN;

CREATE TABLE IF NOT EXISTS {table_name} (
    record_id           TEXT PRIMARY KEY,
    tenant_id           TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    reference_code      TEXT NOT NULL,
    state               TEXT NOT NULL CHECK (state IN ('pending', 'active', 'settled', 'archived', 'void')),
    currency            CHAR(3) NOT NULL DEFAULT 'USD',
    amount_minor        BIGINT NOT NULL DEFAULT 0,
    effective_at_utc    TIMESTAMP NOT NULL,
    metadata_json       TEXT NOT NULL DEFAULT '{{}}',
    created_at_utc      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at_utc      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_{table_name}_tenant_effective
    ON {table_name} (tenant_id, effective_at_utc DESC, record_id);

CREATE INDEX IF NOT EXISTS idx_{table_name}_state_updated
    ON {table_name} (state, updated_at_utc)
    WHERE state IN ('pending', 'active');

COMMENT ON TABLE {table_name} IS '{desc} (introduced in migration {num:03d}).';

COMMIT;
"""


OPENAPI_EXTRA_SERVICES: list[tuple[str, str, str, list[tuple[str, str, str]]]] = [
    (
        "tax_engine_v2.yaml",
        "LedgerBench Tax Engine API",
        "2.5.0",
        [
            ("/tax/quotes", "post", "Compute invoice-level tax buckets and line allocations"),
            ("/tax/vies/verify", "post", "Validate EU VAT registration numbers with fallback cache"),
            ("/tax/nexus/status", "get", "Query rolling 12-month economic nexus utilization per state"),
            ("/tax/jurisdictions/{code}", "get", "Retrieve statutory rates and rounding policy for jurisdiction"),
        ],
    ),
    (
        "webhooks_v2.yaml",
        "LedgerBench Webhook Dispatch API",
        "2.4.0",
        [
            ("/webhooks/endpoints", "post", "Register HMAC-SHA256 signed webhook receiver endpoint"),
            ("/webhooks/deliveries", "get", "List delivery attempts with composite cursor pagination"),
            ("/webhooks/deliveries/{delivery_id}/replay", "post", "Enqueue bounded single-delivery replay"),
            ("/webhooks/dead-letters", "get", "Inspect quarantined payloads past max retry budget"),
        ],
    ),
    (
        "credit_notes_v2.yaml",
        "LedgerBench Credit Notes API",
        "2.2.0",
        [
            ("/credit-notes", "post", "Issue fiscal credit note linked to finalized invoice"),
            ("/credit-notes/{credit_note_id}", "get", "Fetch immutable credit note and tax reversal lines"),
            ("/credit-notes/{credit_note_id}/allocate", "post", "Apply open credit balance to receivable invoice"),
        ],
    ),
    (
        "dunning_workflows_v2.yaml",
        "LedgerBench Dunning & Collections API",
        "2.1.0",
        [
            ("/dunning/policies", "post", "Define retry schedule and grace-period suspension thresholds"),
            ("/dunning/executions", "get", "Inspect active past-due invoice recovery state machines"),
            ("/dunning/executions/{id}/pause", "post", "Pause automated dunning during billing dispute"),
        ],
    ),
    (
        "revenue_recognition_v2.yaml",
        "LedgerBench ASC 606 Revenue Recognition API",
        "2.3.0",
        [
            ("/revrec/schedules", "get", "Query deferred and recognized revenue schedules by period"),
            ("/revrec/journals/export", "post", "Generate balanced monthly earned-revenue GL export"),
            ("/revrec/trueups", "post", "Record mid-term contract modification reallocation"),
        ],
    ),
    (
        "entitlements_v2.yaml",
        "LedgerBench Prepaid Entitlements & Quota API",
        "2.2.0",
        [
            ("/entitlements/grants", "post", "Provision prepaid usage credits with FIFO expiry"),
            ("/entitlements/balances/{tenant_id}", "get", "Read real-time remaining credit and quota headroom"),
            ("/entitlements/burns", "get", "Audit credit burn-down against rated usage windows"),
        ],
    ),
    (
        "disputes_chargebacks_v2.yaml",
        "LedgerBench Disputes & Reserve API",
        "2.0.0",
        [
            ("/disputes", "get", "List open card-network and ACH return dispute cases"),
            ("/disputes/{case_id}/evidence", "post", "Attach usage logs and signed invoice receipts"),
            ("/disputes/reserves/{tenant_id}", "get", "Inspect rolling reserve balance and release dates"),
        ],
    ),
    (
        "fx_treasury_v2.yaml",
        "LedgerBench FX & Treasury Settlement API",
        "2.1.0",
        [
            ("/fx/rates", "get", "Fetch fixed-point ECB and Federal Reserve daily spot rates"),
            ("/fx/revaluations", "post", "Run month-end unrealized currency revaluation batch"),
            ("/treasury/payouts", "post", "Submit batched SEPA/ACH settlement instructions"),
        ],
    ),
    (
        "partner_reseller_v2.yaml",
        "LedgerBench Partner & Reseller Billing API",
        "2.0.0",
        [
            ("/partners/{partner_id}/splits", "put", "Configure tiered wholesale margin and rev-share rules"),
            ("/partners/{partner_id}/statements", "get", "Retrieve consolidated sub-tenant usage statements"),
            ("/partners/payout-batches", "post", "Finalize monthly partner commission settlement"),
        ],
    ),
    (
        "usage_alerts_v2.yaml",
        "LedgerBench Usage Anomaly & Spend Alerts API",
        "2.1.0",
        [
            ("/alerts/rules", "post", "Create tenant spend-threshold or Z-score spike alert rule"),
            ("/alerts/events", "get", "Query triggered threshold evaluations and webhook notifications"),
            ("/alerts/rules/{rule_id}/silence", "post", "Temporarily mute rule during planned load tests"),
        ],
    ),
    (
        "audit_exports_v2.yaml",
        "LedgerBench Fiscal Audit & Merkle Export API",
        "2.2.0",
        [
            ("/audit/exports", "post", "Request signed Parquet/CSV double-entry fiscal export"),
            ("/audit/merkle-roots/{date}", "get", "Verify daily cryptographic ledger integrity root"),
            ("/audit/reconciliation-report", "get", "Compare invoice subledger against GL trial balance"),
        ],
    ),
]


def build_extra_openapi(spec: tuple[str, str, str, list[tuple[str, str, str]]]) -> str:
    filename, title, version, endpoints = spec
    slug = filename.replace(".yaml", "").replace("_", "-")
    lines = [
        "openapi: 3.1.0",
        "info:",
        f"  title: {title}",
        f"  version: {version}",
        "  description: >",
        f"    Internal service contract for {title}. Enforces tenant isolation,",
        "    integer minor-unit monetary representations, UTC RFC-3339 timestamps,",
        "    and composite cursor pagination across all collection endpoints.",
        "servers:",
        f"  - url: https://{slug}.ledgerbench.internal/v{version.split('.')[0]}",
        "    description: Production regional cluster",
        "paths:",
    ]
    for path, method, summary in endpoints:
        op_id = re.sub(r"[^a-zA-Z0-9]+", "_", f"{method}_{path}").strip("_")
        lines.extend([
            f"  {path}:",
            f"    {method}:",
            f"      operationId: {op_id}",
            f"      summary: {summary}",
            "      parameters:",
            "        - name: X-Tenant-ID",
            "          in: header",
            "          required: true",
            "          schema:",
            "            type: string",
            "        - name: X-Request-ID",
            "          in: header",
            "          required: false",
            "          schema:",
            "            type: string",
            "            format: uuid",
            "      responses:",
            "        '200':",
            "          description: Operation succeeded with deterministic payload envelope",
            "          content:",
            "            application/json:",
            "              schema:",
            "                $ref: '#/components/schemas/StandardEnvelope'",
            "        '400':",
            "          description: Request violated schema or monetary precision constraint",
            "        '403':",
            "          description: Caller credentials not authorized for target tenant_id",
            "        '429':",
            "          description: Per-tenant token bucket exhausted; respect Retry-After header",
        ])
    lines.extend([
        "components:",
        "  schemas:",
        "    StandardEnvelope:",
        "      type: object",
        "      required: [request_id, tenant_id, generated_at_utc, data]",
        "      properties:",
        "        request_id:",
        "          type: string",
        "        tenant_id:",
        "          type: string",
        "        generated_at_utc:",
        "          type: string",
        "          format: date-time",
        "        next_cursor:",
        "          type: [string, 'null']",
        "          description: Opaque composite (created_at_utc, record_id) cursor token",
        "        data:",
        "          type: object",
        "          additionalProperties: true",
        "    MoneyAmount:",
        "      type: object",
        "      required: [amount_minor, currency]",
        "      properties:",
        "        amount_minor:",
        "          type: integer",
        "          format: int64",
        "          description: Exact integer minor units (e.g. cents for USD/EUR)",
        "        currency:",
        "          type: string",
        "          pattern: '^[A-Z]{3}$'",
        "",
    ])
    return "\n".join(lines)


RFC_CATALOG: list[tuple[int, str, str, str, str]] = [
    (1, "double-entry-ledger", "Double-Entry Subledger Invariants and Checksum Verification", "Settlement Core", "settlement-ledger"),
    (5, "keyset-pagination-and-cursor-encoding", "Deterministic Keyset Pagination with Composite Tie-Breakers", "Query Platform", "settlement-ledger, billing-core"),
    (6, "webhook-delivery-backpressure", "Bounded Async Webhook Delivery, Circuit Breakers, and Retry Eviction", "Webhooks Team", "webhooks"),
    (7, "multi-tenant-row-isolation", "Defense-in-Depth Multi-Tenant SQL Predicate Isolation", "Security Engineering", "all services"),
    (8, "asc606-revenue-recognition-schedules", "ASC 606 / IFRS 15 Performance Obligation Amortization", "Finance Engineering", "revenue-recognition"),
    (9, "sepa-ach-settlement-reconciliation", "Automated ISO 20022 Bank Feed Matching and Exception Queues", "Treasury Systems", "settlement-ledger"),
    (10, "credit-note-reallocation-rules", "Credit Note Tax Reversal and Partial Invoice Allocation", "Tax & Ledger", "credit-notes"),
    (11, "tiered-overage-rating-engine", "Graduated vs Volume Usage Tier Evaluation in Exact Decimal", "Billing Core", "billing-core"),
    (12, "fx-triangulation-and-revaluation", "Multi-Currency Settlement FX Snapshots and Unrealized Revaluation", "Treasury Systems", "fx-treasury"),
    (13, "dead-letter-replay-governance", "Audited Dead-Letter Quarantine and Idempotent Replay Pipelines", "Ingestion Reliability", "metering-ingest, webhooks"),
    (14, "ledger-compaction-and-archival", "Cold Partition Archival Without Violating Trial Balance Continuity", "Data Infrastructure", "settlement-ledger"),
    (15, "cryptographic-audit-hash-chains", "Daily Merkle Root Checkpoints Over Immutable Ledger Postings", "Compliance Engineering", "audit-exports"),
    (16, "subscription-midcycle-amendments", "Atomic Plan Upgrades, Seat Reductions, and Proration Credit Generation", "Billing Core", "billing-core"),
    (17, "prepaid-credit-fifo-burndown", "Expiring Prepaid Grant Consumption Ordering and Race Prevention", "Entitlements Team", "entitlements"),
    (18, "dunning-state-machine-design", "Idempotent Payment Retry Cadence and Smart Acquirer Decline Routing", "Collections Team", "dunning-workflows"),
    (19, "chargeback-reserve-accounting", "Rolling Merchant Reserve Ledger Accounts and Dispute Reversals", "Risk & Disputes", "disputes"),
    (20, "us-economic-nexus-monitoring", "State-by-State Rolling 12-Month SaaS Tax Nexus Threshold Tracking", "Tax & Ledger", "tax-engine"),
    (21, "late-arriving-usage-events", "Grace Windows and Prior-Period Catch-Up Line Attribution", "Ingestion Reliability", "metering-ingest, billing-core"),
    (22, "gap-free-fiscal-invoice-numbering", "Per-Country Sequential Invoice Numbering Under High Concurrency", "Compliance Engineering", "billing-core"),
    (23, "batch-billing-checkpoint-recovery", "Crash-Resilient Tenant Batch Billing with Resumable Cursors", "Billing Core", "billing-core"),
    (24, "shadow-rating-canary-pipeline", "Zero-Impact Parity Testing of New Pricing Engines Against Production", "Billing Core", "billing-core"),
    (25, "peppol-einvoicing-ubl-mapping", "EN 16931 UBL 2.1 XML Generation and Validation Rules", "Compliance Engineering", "billing-core, tax-engine"),
    (26, "usage-spike-anomaly-gating", "Pre-Finalization Invoice Hold on Statistical Usage Spikes", "Billing Reliability", "usage-alerts, billing-core"),
    (27, "partner-wholesale-margin-ledger", "Multi-Tier Reseller Revenue Splits and Consolidated Billing", "Partner Systems", "partner-reseller"),
    (28, "hmac-webhook-secret-rotation", "Zero-Downtime Dual-Signature Webhook Secret Rollover Protocol", "Security Engineering", "webhooks"),
    (29, "sqlite-wal-and-postgres-parity", "Transaction Isolation Semantics Across Local SQLite and Production Postgres", "Data Infrastructure", "all services"),
    (30, "sla-downtime-credit-automation", "Automated Monthly Uptime Verification and Prorated SLA Credits", "Billing Core", "billing-core"),
    (31, "minimum-commit-trueup-engine", "Quarterly and Annual Committed-Spend Shortfall Assessment", "Billing Core", "billing-core"),
    (32, "tenant-consolidation-ledger-merge", "M&A Account Consolidation Preserving Historical Audit Trails", "Settlement Core", "settlement-ledger"),
]


def build_rfc_doc(entry: tuple[int, str, str, str, str]) -> str:
    num, slug, title, owner, services = entry
    effective = date(2025, 2, 1) + timedelta(days=num * 14)
    mig_ref = f"migrations/migration_{min(80, max(1, num * 2)):03d}.sql"
    return f"""# RFC-{num:03d}: {title}

| Field | Value |
| --- | --- |
| Status | Ratified |
| Owner | {owner} |
| Services | `{services}` |
| Related Schema | `{mig_ref}` |
| Effective | {effective.isoformat()} |

## 1. Architectural Context

As transaction throughput on the LedgerBench billing platform scaled beyond 18,000 metered
events per batch window across multi-currency enterprise tenants, ad-hoc application-layer
conventions around `{slug}` created measurable reconciliation variance and elevated tail
latency. This specification establishes the normative invariants, persistence contract,
and operational SLOs required across `{services}`.

## 2. Core Invariants

1. **Conservation of Monetary Value:** Every state transition producing financial impact
   must emit balanced debit and credit ledger postings in integer minor units (`BIGINT`).
   Floating-point intermediates are forbidden across calculation, serialization, and
   reconciliation checks.
2. **Tenant Isolation Boundary:** Every SQL query and cache lookup scoped to customer data
   must bind `tenant_id` as a mandatory top-level conjunction with explicit parenthesized
   grouping around any `OR` predicates (`WHERE tenant_id = ? AND ( ... )`).
3. **Deterministic Ordering and Replay:** Batch workers must order inputs by canonical
   composite keys `(effective_at_utc, record_id)` and persist idempotent checkpoints so
   re-running a failed batch produces byte-identical ledger checksums.
4. **Bounded Resource Consumption:** In-memory buffers, async task queues, and retry pools
   must enforce hard upper bounds (`max_queue_size`, `max_concurrency`, and `ttl_seconds`)
   with deterministic spillover to persistent dead-letter storage under downstream outage.

## 3. Protocol and Failure-Mode Analysis

| Failure Mode | Detection Signal | Mitigation & Recovery |
| --- | --- | --- |
| Partial batch crash mid-commit | Checksum mismatch against journal envelope | Roll back atomic transaction; resume from last committed tenant cursor |
| Downstream 429/503 saturation | Retry queue depth > 80% high-watermark | Trip per-endpoint circuit breaker; shed excess payloads to dead-letter table |
| Clock skew between edge collectors | `occurred_at_utc` outside `[now-72h, now+5m]` | Quarantine skewed batch; alert ingestion SLO channel without dropping events |
| Schema constraint violation | PostgreSQL/SQLite `CHECK` error on insert | Reject request with HTTP 422 and structured machine-readable diagnostic code |

## 4. Verification and Rollout Criteria

Before enabling `{slug}` in production cohorts, engineers must execute property-based
invariant tests covering empty inputs, single-cent boundary amounts, leap-year / DST
transitions, concurrent write contention across >= 8 threads, and 100% parity checks
against the golden reference ledger checksum.
"""


POSTMORTEM_TOPICS: list[tuple[str, str, str, str, str]] = [
    ("INC-2025-0114", "proration-rounding-drift", "SEV-2", "billing-core",
     "Binary float proration ratio introduced $0.01-$0.04 drift across 312 mid-cycle EU invoices."),
    ("INC-2025-0329", "eu-dst-cutoff-skew", "SEV-2", "settlement-ledger",
     "CET->CEST 23-hour spring transition shifted daily metering cap cutoff by 60 minutes for 19 tenants."),
    ("INC-2025-0507", "webhook-retry-oom", "SEV-1", "webhooks",
     "Unbounded in-memory retry buffer exhausted 8 GB worker heap during a 45-minute customer endpoint outage."),
    ("INC-2025-0618", "cursor-tie-drop-reconciliation", "SEV-2", "settlement-ledger",
     "Single-column created_at keyset pagination skipped 27 ledger entries sharing identical microsecond timestamps."),
    ("INC-2025-0722", "n-plus-one-billing-timeout", "SEV-2", "billing-core",
     "Missing composite index on usage_events(tenant_id, occurred_at_utc) caused month-end billing run to exceed 4h SLA."),
    ("INC-2025-0815", "subprocess-validator-exhaustion", "SEV-2", "billing-core",
     "Per-invoice Python subprocess spawning saturated worker CPU during enterprise cohort close."),
    ("INC-2025-1009", "vies-outage-tax-fallback", "SEV-3", "tax-engine",
     "Upstream EU VIES SOAP timeout rejected 48 valid B2B invoices instead of falling back to 24h verified cache."),
    ("INC-2025-1204", "tenant-query-precedence-leak", "SEV-1", "billing-core",
     "Unparenthesized OR predicate in multi-status invoice filter exposed cross-tenant metadata in staging audit."),
    ("INC-2026-0119", "prepaid-grant-double-burn", "SEV-2", "entitlements",
     "Concurrent usage rating workers consumed the same expiring prepaid credit grant without row-level locking."),
    ("INC-2026-0208", "ach-r01-duplicate-dunning", "SEV-3", "dunning-workflows",
     "Webhook replay of NACHA R01 return notification queued duplicate grace-period notices."),
    ("INC-2026-0314", "fx-nanos-truncation", "SEV-2", "fx-treasury",
     "Rounding JPY zero-decimal minor units through 2-decimal helper shifted Tokyo settlement wires by 100x in canary."),
    ("INC-2026-0402", "credit-note-over-allocation", "SEV-2", "credit-notes",
     "Simultaneous credit-note applications allowed remaining invoice balance to go negative by 150 cents."),
    ("INC-2026-0519", "sqlite-wal-checkpoint-stall", "SEV-3", "metering-ingest",
     "Long-running analytics read transaction blocked WAL autocheckpoint on regional collector node."),
    ("INC-2026-0627", "peppol-ubl-schema-reject", "SEV-3", "billing-core",
     "Tax category code mismatch rejected 14 German public-sector e-invoices at PEPPOL access point."),
    ("INC-2026-0711", "usage-spike-false-hold", "SEV-3", "usage-alerts",
     "Holiday traffic drop lowered rolling baseline, causing normal Monday traffic to trip anomaly hold."),
    ("INC-2026-0823", "reseller-split-rounding", "SEV-2", "partner-reseller",
     "Three-way partner commission split left 1-cent unallocated remainder on 19% of invoices."),
    ("INC-2026-0916", "fiscal-sequence-gap", "SEV-2", "billing-core",
     "Rolled-back transaction consumed PostgreSQL sequence value, creating audit gap in Italian invoice numbering."),
    ("INC-2026-1028", "merkle-export-checksum-drift", "SEV-3", "audit-exports",
     "Non-deterministic JSON key ordering in metadata_json broke reproducible daily Merkle leaf hashes."),
]


def build_postmortem_doc(entry: tuple[str, str, str, str, str]) -> str:
    inc_id, slug, sev, service, summary = entry
    inc_date = inc_id.replace("INC-", "")
    iso_date = f"{inc_date[:4]}-{inc_date[5:7]}-{inc_date[7:9]}"
    return f"""# Incident Postmortem: {inc_id} — {slug.replace('-', ' ').title()}

| Field | Value |
| --- | --- |
| Incident ID | {inc_id} |
| Severity | {sev} |
| Date | {iso_date} |
| Primary Service | `{service}` |
| Detection Source | Automated ledger reconciliation & p99 latency monitor |

## 1. Summary

{summary}

## 2. Timeline (UTC)

- **02:14 UTC:** Nightly settlement batch initiated for Cohort B (`1,420` active tenants).
- **02:29 UTC:** Continuous invariant verifier flagged divergence between subledger totals
  and expected double-entry checksums on `{service}`.
- **02:34 UTC:** On-call engineer paged; automatic invoice email dispatch paused via feature
  flag `invoice.dispatch.hold=true`.
- **03:08 UTC:** Root cause isolated via deterministic replay against local SQLite fixture
  dataset (`seed=42`).
- **03:52 UTC:** Hotfix deployed behind shadow-rating verifier; corrective adjustment journals
  posted and validated to zero residual variance.

## 3. Contributing Factors

1. Unit test coverage exercised only round-number, single-tenant, unique-timestamp happy
   paths and did not run property-based invariant checks.
2. Deployment pipeline lacked an automated regression gate verifying subledger conservation
   and bounded memory behavior under synthetic outage injection.

## 4. Follow-Up Action Items

- Add deterministic regression test to held-out invariant suite covering `{slug}`.
- Enforce explicit SQL query plan assertions (`EXPLAIN QUERY PLAN`) in CI for hot paths.
- Update operational runbook with one-command diagnostic SQL for `{service}`.
"""


RUNBOOK_TOPICS: list[tuple[str, str, str]] = [
    ("RB-001", "monthly-close-reconciliation", "Month-End Subledger-to-GL Reconciliation Runbook"),
    ("RB-002", "kafka-lag-and-idempotency-recovery", "Ingestion Partition Lag & Idempotency Replay Verification"),
    ("RB-003", "dst-transition-readiness", "Bi-Annual DST Transition Pre-Flight & Cutoff Audit"),
    ("RB-004", "webhook-outage-shedding", "Downstream Webhook Outage Mitigation & Dead-Letter Drain"),
    ("RB-005", "tax-rate-statutory-rollout", "Zero-Downtime Statutory VAT/Sales Tax Rate Rollout"),
    ("RB-006", "hot-sqlite-query-triage", "Diagnosing N+1 Queries & Missing Composite Indexes"),
    ("RB-007", "tenant-isolation-audit", "Cross-Tenant Access Control & SQL Predicate Audit"),
    ("RB-008", "credit-note-batch-correction", "Issuing Bulk Corrective Credit Notes After Rating Defects"),
    ("RB-009", "merkle-audit-verification", "Verifying Daily Cryptographic Ledger Integrity Checkpoints"),
    ("RB-010", "prepaid-wallet-rebalance", "Reconciling Prepaid Entitlement Grants After Concurrency Faults"),
]


def build_runbook_doc(entry: tuple[str, str, str]) -> str:
    rb_id, slug, title = entry
    return f"""# Operational Runbook {rb_id}: {title}

## 1. Pre-Conditions & Safety Guards

- Confirm read-replica lag is under `500 ms` before running diagnostic scans.
- Never issue manual `UPDATE` or `DELETE` statements against `ledger_entries`; all
  financial corrections must be posted as reversing double-entry journals.
- Capture a deterministic baseline checksum prior to executing any replay command.

## 2. Diagnostic Queries

```sql
-- Check debit/credit parity per tenant across recent journals
SELECT tenant_id,
       SUM(CASE WHEN direction = 'debit' THEN amount_minor ELSE 0 END) AS total_debits,
       SUM(CASE WHEN direction = 'credit' THEN amount_minor ELSE 0 END) AS total_credits
FROM ledger_entries
WHERE created_at_utc >= CURRENT_TIMESTAMP - INTERVAL '24 hours'
GROUP BY tenant_id
HAVING SUM(CASE WHEN direction = 'debit' THEN amount_minor ELSE -amount_minor END) != 0;
```

## 3. Escalation & Verification Procedure

1. Pause outbound webhook and invoice delivery workers if invariant drift exceeds `0` minor
   units on any tenant account.
2. Execute `python -m ledgerbench verify --strict` against the staging snapshot to confirm
   deterministic parity across all tenants.
3. Attach reconciliation checksum, affected tenant count, and corrective journal IDs to the
   incident ticket before clearing the `{slug}` maintenance hold.
"""


def build_us_state_tax_csv() -> str:
    states = [
        ("AL", "Alabama", "exempt", 400, 700, 250000, 0, "destination", "LINE_HALF_UP", "AL-Code-40-23"),
        ("AK", "Alaska", "local_only", 0, 750, 100000, 200, "destination", "INVOICE_HALF_UP", "ARSSTC-2025"),
        ("AZ", "Arizona", "taxable", 560, 530, 100000, 0, "destination", "INVOICE_HALF_UP", "ARS-42-5071"),
        ("AR", "Arkansas", "exempt", 650, 512, 100000, 200, "destination", "INVOICE_HALF_UP", "ACA-26-52-301"),
        ("CA", "California", "exempt", 725, 350, 500000, 0, "origin_hybrid", "INVOICE_HALF_UP", "CRTC-6010.9"),
        ("CO", "Colorado", "exempt_state_local_varies", 290, 830, 100000, 0, "destination", "INVOICE_HALF_UP", "CRS-39-26-102"),
        ("CT", "Connecticut", "taxable_b2b_reduced", 635, 0, 100000, 200, "destination", "INVOICE_HALF_UP", "CGS-12-407"),
        ("DE", "Delaware", "no_sales_tax", 0, 0, 0, 0, "none", "INVOICE_HALF_UP", "DE-Title30"),
        ("DC", "District of Columbia", "taxable", 600, 0, 100000, 200, "destination", "INVOICE_HALF_UP", "DC-47-2001"),
        ("FL", "Florida", "exempt", 600, 150, 100000, 0, "destination", "INVOICE_HALF_UP", "FS-212.05"),
        ("GA", "Georgia", "exempt", 400, 490, 100000, 200, "destination", "INVOICE_HALF_UP", "OCGA-48-8-30"),
        ("HI", "Hawaii", "taxable_get", 400, 50, 100000, 200, "destination", "INVOICE_HALF_UP", "HRS-237-13"),
        ("ID", "Idaho", "exempt", 600, 300, 100000, 0, "destination", "INVOICE_HALF_UP", "IC-63-3616"),
        ("IL", "Illinois", "exempt_except_chicago_lease", 625, 475, 100000, 200, "destination", "INVOICE_HALF_UP", "35-ILCS-120"),
        ("IN", "Indiana", "exempt", 700, 0, 100000, 0, "destination", "INVOICE_HALF_UP", "IC-6-2.5-4-16.7"),
        ("IA", "Iowa", "taxable_b2c_only", 600, 100, 100000, 0, "destination", "INVOICE_HALF_UP", "IC-423.2"),
        ("KS", "Kansas", "exempt", 650, 425, 100000, 0, "destination", "INVOICE_HALF_UP", "KSA-79-3603"),
        ("KY", "Kentucky", "taxable", 600, 0, 100000, 200, "destination", "INVOICE_HALF_UP", "KRS-139.200"),
        ("LA", "Louisiana", "taxable_b2c_only", 445, 700, 100000, 0, "destination", "INVOICE_HALF_UP", "LRS-47-301"),
        ("ME", "Maine", "exempt", 550, 0, 100000, 0, "destination", "INVOICE_HALF_UP", "36-MRSA-1752"),
        ("MD", "Maryland", "taxable", 600, 0, 100000, 200, "destination", "INVOICE_HALF_UP", "MD-Tax-11-101"),
        ("MA", "Massachusetts", "taxable", 625, 0, 100000, 0, "destination", "INVOICE_HALF_UP", "MGL-64H-1"),
        ("MI", "Michigan", "exempt", 600, 0, 100000, 200, "destination", "INVOICE_HALF_UP", "MCL-205.51a"),
        ("MN", "Minnesota", "exempt", 688, 200, 100000, 200, "destination", "INVOICE_HALF_UP", "MS-297A.61"),
        ("MS", "Mississippi", "taxable", 700, 100, 250000, 0, "destination", "INVOICE_HALF_UP", "MC-27-65-23"),
        ("MO", "Missouri", "exempt", 423, 575, 100000, 0, "origin", "INVOICE_HALF_UP", "RSMo-144.020"),
        ("MT", "Montana", "no_sales_tax", 0, 0, 0, 0, "none", "INVOICE_HALF_UP", "MCA-Title15"),
        ("NE", "Nebraska", "exempt", 550, 250, 100000, 200, "destination", "INVOICE_HALF_UP", "NRS-77-2703"),
        ("NV", "Nevada", "exempt", 685, 153, 100000, 200, "destination", "INVOICE_HALF_UP", "NRS-372.105"),
        ("NH", "New Hampshire", "no_sales_tax", 0, 0, 0, 0, "none", "INVOICE_HALF_UP", "NH-RSA-78"),
        ("NJ", "New Jersey", "exempt", 663, 0, 100000, 200, "destination", "INVOICE_HALF_UP", "NJSA-54-32B"),
        ("NM", "New Mexico", "taxable_grt", 488, 425, 100000, 0, "destination", "INVOICE_HALF_UP", "NMSA-7-9-3.5"),
        ("NY", "New York", "taxable", 400, 488, 500000, 100, "destination", "INVOICE_HALF_UP", "NY-Tax-1105"),
        ("NC", "North Carolina", "exempt", 475, 275, 100000, 0, "destination", "INVOICE_HALF_UP", "NCGS-105-164.4"),
        ("ND", "North Dakota", "exempt", 500, 350, 100000, 0, "destination", "INVOICE_HALF_UP", "NDCC-57-39.2"),
        ("OH", "Ohio", "taxable_b2b_only", 575, 225, 100000, 200, "destination", "INVOICE_HALF_UP", "ORC-5739.01"),
        ("OK", "Oklahoma", "exempt", 450, 700, 100000, 0, "destination", "INVOICE_HALF_UP", "68-OS-1354"),
        ("OR", "Oregon", "no_sales_tax", 0, 0, 0, 0, "none", "INVOICE_HALF_UP", "ORS-Ch317A"),
        ("PA", "Pennsylvania", "taxable", 600, 200, 100000, 0, "destination", "INVOICE_HALF_UP", "72-PS-7201"),
        ("RI", "Rhode Island", "taxable", 700, 0, 100000, 200, "destination", "INVOICE_HALF_UP", "RIGL-44-18-7"),
        ("SC", "South Carolina", "taxable", 600, 300, 100000, 0, "destination", "INVOICE_HALF_UP", "SC-12-36-910"),
        ("SD", "South Dakota", "taxable", 420, 450, 100000, 0, "destination", "INVOICE_HALF_UP", "SDCL-10-45-4"),
        ("TN", "Tennessee", "taxable", 700, 275, 100000, 0, "destination", "INVOICE_HALF_UP", "TCA-67-6-231"),
        ("TX", "Texas", "taxable_80pct_base", 625, 200, 500000, 0, "origin_local", "INVOICE_HALF_UP", "TX-Tax-151.351"),
        ("UT", "Utah", "taxable", 485, 420, 100000, 0, "origin", "INVOICE_HALF_UP", "UCA-59-12-103"),
        ("VT", "Vermont", "taxable", 600, 100, 100000, 200, "destination", "INVOICE_HALF_UP", "32-VSA-9771"),
        ("VA", "Virginia", "exempt", 430, 270, 100000, 200, "origin", "INVOICE_HALF_UP", "VA-58.1-609.5"),
        ("WA", "Washington", "taxable", 650, 410, 100000, 0, "destination", "INVOICE_HALF_UP", "RCW-82.04.050"),
        ("WV", "West Virginia", "taxable", 600, 100, 100000, 200, "destination", "INVOICE_HALF_UP", "WV-11-15-3"),
        ("WI", "Wisconsin", "exempt", 500, 290, 100000, 0, "destination", "INVOICE_HALF_UP", "WS-77.52"),
        ("WY", "Wyoming", "exempt", 400, 200, 100000, 0, "destination", "INVOICE_HALF_UP", "WS-39-15-103"),
    ]
    header = "state_code,state_name,saas_taxability,state_rate_bps,max_local_bps,nexus_revenue_usd,nexus_txns,sourcing_rule,rounding_policy,statutory_ref"
    rows = [header] + [",".join(str(x) for x in row) for row in states]
    return "\n".join(rows) + "\n"


def build_apac_emea_tax_csv() -> str:
    entries = [
        ("GB", "United Kingdom", "VAT", 2000, 0, "INVOICE_HALF_UP", "VATA-1994"),
        ("CH", "Switzerland", "VAT", 810, 0, "INVOICE_HALF_UP", "MWSTG-Art25"),
        ("NO", "Norway", "VAT", 2500, 0, "INVOICE_HALF_UP", "MVAL-s3-1"),
        ("CA-ON", "Canada (Ontario)", "HST", 1300, 0, "INVOICE_HALF_UP", "ETA-s165"),
        ("CA-QC", "Canada (Quebec)", "GST+QST", 1498, 0, "INVOICE_HALF_UP", "QSTA-s16"),
        ("CA-BC", "Canada (British Columbia)", "GST+PST", 1200, 0, "INVOICE_HALF_UP", "PSTA-s37"),
        ("CA-AB", "Canada (Alberta)", "GST", 500, 0, "INVOICE_HALF_UP", "ETA-s165"),
        ("AU", "Australia", "GST", 1000, 0, "INVOICE_HALF_UP", "GST-Act-1999"),
        ("NZ", "New Zealand", "GST", 1500, 0, "INVOICE_HALF_UP", "GSTA-1985"),
        ("JP", "Japan", "JCT", 1000, 0, "INVOICE_FLOOR", "CTA-Art29"),
        ("SG", "Singapore", "GST", 900, 0, "INVOICE_HALF_UP", "GSTA-s16"),
        ("KR", "South Korea", "VAT", 1000, 0, "INVOICE_HALF_UP", "VATA-Art30"),
        ("IN", "India", "IGST", 1800, 0, "INVOICE_HALF_UP", "IGST-2017-s5"),
        ("AE", "United Arab Emirates", "VAT", 500, 0, "INVOICE_HALF_UP", "FDL-8-2017"),
        ("SA", "Saudi Arabia", "VAT", 1500, 0, "INVOICE_HALF_UP", "ZATCA-VAT-2020"),
        ("ZA", "South Africa", "VAT", 1500, 0, "INVOICE_HALF_UP", "VATA-89-1991"),
        ("MX", "Mexico", "IVA", 1600, 0, "INVOICE_HALF_UP", "LIVA-Art1"),
        ("CL", "Chile", "IVA", 1900, 0, "INVOICE_HALF_UP", "DL-825-Art14"),
        ("CO", "Colombia", "IVA", 1900, 0, "INVOICE_HALF_UP", "ET-Art468"),
        ("IL", "Israel", "VAT", 1800, 0, "INVOICE_HALF_UP", "VAT-Law-5736"),
    ]
    header = "jurisdiction_code,jurisdiction_name,tax_type,standard_rate_bps,b2b_reverse_charge_bps,rounding_policy,statutory_ref"
    return "\n".join([header] + [",".join(str(x) for x in r) for r in entries]) + "\n"


def generate_district_schedule_rows(rng: random.Random, start_idx: int, count: int) -> list[str]:
    """Generate realistic US county/municipal SaaS tax district schedule rows."""
    jurisdictions = [
        ("NY", "New York", 400, [300, 375, 400, 425, 450, 488]),
        ("TX", "Texas", 625, [100, 125, 150, 175, 200]),
        ("WA", "Washington", 650, [140, 190, 240, 290, 360, 385]),
        ("PA", "Pennsylvania", 600, [0, 100, 200]),
        ("OH", "Ohio", 575, [75, 100, 125, 150, 175, 225]),
        ("UT", "Utah", 485, [140, 190, 225, 240, 300]),
        ("AZ", "Arizona", 560, [120, 170, 230, 270, 310]),
        ("SC", "South Carolina", 600, [100, 150, 200, 300]),
        ("TN", "Tennessee", 700, [225, 250, 275]),
        ("SD", "South Dakota", 420, [150, 200, 250]),
    ]
    municipalities = [
        "Metro Transit", "County General", "Hospital District", "Library Authority",
        "Municipal Utility", "Regional Rail", "Civic Infrastructure", "School Capital",
        "Port Authority", "Water Conservancy", "Emergency Services", "Airport Corridor",
    ]
    rows: list[str] = []
    for i in range(start_idx, start_idx + count):
        st_code, st_name, st_bps, local_choices = jurisdictions[i % len(jurisdictions)]
        local_bps = local_choices[(i // len(jurisdictions) + rng.randint(0, 3)) % len(local_choices)]
        muni = municipalities[(i * 7 + rng.randint(0, 5)) % len(municipalities)]
        fips = f"{10 + (i % 46):02d}{(101 + (i * 13) % 890):03d}"
        eff_year = 2024 + (i % 3)
        eff_month = 1 + ((i * 3) % 12)
        combined = st_bps + local_bps
        b2b_flag = "taxable_80pct" if st_code == "TX" else ("b2b_only" if st_code == "OH" else "taxable")
        rows.append(
            f"{st_code}-{fips},{st_name} {muni} District {i:04d},{st_bps},{local_bps},"
            f"{combined},{b2b_flag},{eff_year}-{eff_month:02d}-01,FIPS-{fips}"
        )
    return rows


def generate_audit_changelog_entries(rng: random.Random, start_idx: int, count: int) -> list[str]:
    """Generate realistic billing-platform release and schema audit log sections."""
    services = [
        "billing-core", "metering-ingest", "settlement-ledger", "tax-engine",
        "webhooks", "credit-notes", "dunning-workflows", "revenue-recognition",
        "entitlements", "fx-treasury", "audit-exports",
    ]
    changes = [
        ("query_plan", "Added covering composite index to eliminate sequential scan during monthly close"),
        ("precision", "Verified Decimal rounding parity across multi-currency minor-unit serializers"),
        ("resilience", "Tuned connection pool acquisition timeout and WAL autocheckpoint threshold"),
        ("compliance", "Updated statutory tax citation metadata and quarterly OSS export mapping"),
        ("observability", "Added p95/p99 histogram buckets for invoice generation and journal commit latency"),
        ("security", "Audited SQL parameter binding and tenant_id conjunction guards across read endpoints"),
        ("throughput", "Batched ledger journal inserts into 250-row transactional chunks reducing fsync calls"),
        ("reconciliation", "Added automated trial-balance parity verification to pre-settlement gate"),
    ]
    entries: list[str] = []
    base_day = date(2025, 1, 5)
    for i in range(start_idx, start_idx + count):
        svc = services[i % len(services)]
        cat, summary = changes[(i * 3 + rng.randint(0, 2)) % len(changes)]
        rel_date = base_day + timedelta(days=(i * 2) % 690)
        mig_num = 1 + (i % 80)
        p95_before = 180 + (i * 17) % 920
        p95_after = max(12, int(p95_before * (0.28 + (i % 5) * 0.08)))
        sha = hashlib.sha256(f"release-{i}-{svc}-{rel_date}".encode()).hexdigest()[:10]
        entries.append(
            f"### Release `{svc}@{rel_date.isoformat()}.{i % 9}` (commit `{sha}`)\n\n"
            f"- **Category:** `{cat}` | **Related Migration:** `migration_{mig_num:03d}.sql`\n"
            f"- **Change Summary:** {summary}.\n"
            f"- **Benchmark Verification:** Staging replay (`seed=42`, `60` tenants, `18,000` events) "
            f"recorded p95 latency `{p95_before} ms -> {p95_after} ms` with `0` minor-unit ledger drift.\n"
        )
    return entries


# ---------------------------------------------------------------------------
# Tier Assembly and Exact Token Calibration
# ---------------------------------------------------------------------------


@dataclass
class FileRecord:
    rel_path: str
    content: str
    chars: int
    bytes_len: int
    tokens_primary: int
    tokens_secondary: int | None
    sha256: str


def build_base_files_for_tier(tier_name: str, cfg: dict[str, int | str]) -> dict[str, str]:
    files: dict[str, str] = {}

    # 1. Migrations (always includes anchors 014, 029, 047)
    mig_max = int(cfg["migrations_max"])
    for m in range(1, mig_max + 1):
        files[f"migrations/migration_{m:03d}.sql"] = build_migration_sql(m)

    # 2. OpenAPI 3.1.0 specs (always includes all 3 anchor specs)
    files["openapi/billing_core_v3.yaml"] = anchor_openapi_billing_core()
    files["openapi/metering_ingest_v3.yaml"] = anchor_openapi_metering_ingest()
    files["openapi/settlement_ledger_v2.yaml"] = anchor_openapi_settlement_ledger()
    extra_openapi_needed = max(0, int(cfg["openapi_count"]) - 3)
    for spec in OPENAPI_EXTRA_SERVICES[:extra_openapi_needed]:
        files[f"openapi/{spec[0]}"] = build_extra_openapi(spec)

    # 3. Architecture RFCs (always includes anchors RFC-002, RFC-003, RFC-004)
    files["rfcs/RFC-002-idempotent-metering-pipeline.md"] = anchor_rfc_002()
    files["rfcs/RFC-003-eu-vat-proration-and-rounding.md"] = anchor_rfc_003()
    files["rfcs/RFC-004-dst-aware-billing-cutoffs.md"] = anchor_rfc_004()
    extra_rfcs_needed = max(0, int(cfg["rfcs_count"]) - 3)
    for rfc_entry in RFC_CATALOG[:extra_rfcs_needed]:
        num, slug = rfc_entry[0], rfc_entry[1]
        files[f"rfcs/RFC-{num:03d}-{slug}.md"] = build_rfc_doc(rfc_entry)

    # 4. Tax rule schedules (always includes anchor eu_vat_rules_2026.csv)
    files["tax_rules/eu_vat_rules_2026.csv"] = anchor_eu_vat_csv()
    files["tax_rules/us_state_saas_tax_2026.csv"] = build_us_state_tax_csv()
    files["tax_rules/apac_emea_indirect_tax_2026.csv"] = build_apac_emea_tax_csv()

    # 5. Incident postmortems (always includes both anchor postmortems)
    files["postmortems/INC-2025-0912-duplicate-billing-after-purge.md"] = anchor_postmortem_inc_0912()
    files["postmortems/INC-2025-1103-est-fallback-double-bill.md"] = anchor_postmortem_inc_1103()
    extra_pm_needed = max(0, int(cfg["postmortems_count"]) - 2)
    for pm_entry in POSTMORTEM_TOPICS[:extra_pm_needed]:
        files[f"postmortems/{pm_entry[0]}-{pm_entry[1]}.md"] = build_postmortem_doc(pm_entry)

    # 6. Operational runbooks
    for rb_entry in RUNBOOK_TOPICS[: int(cfg["runbooks_count"])]:
        files[f"runbooks/{rb_entry[0]}-{rb_entry[1]}.md"] = build_runbook_doc(rb_entry)

    return files


def calibrate_tier_files(
    tier_name: str,
    files: dict[str, str],
    target_tokens: int,
    tolerance: int,
    counter: TokenCounter,
    seed: int,
) -> dict[str, str]:
    """Scale realistic structured domain appendices to land accurately within target_tokens."""
    rng = random.Random(seed + sum(ord(c) for c in tier_name))
    current_tokens = sum(counter.count_primary(text) for text in files.values())

    if current_tokens > target_tokens + tolerance:
        raise RuntimeError(
            f"{tier_name} base files already exceed target ({current_tokens} > {target_tokens + tolerance}). "
            "Reduce base counts in TIERS."
        )

    deficit = target_tokens - current_tokens
    if deficit <= tolerance:
        return files

    # Allocate ~55% of remaining budget to structured municipal tax schedules and ~45% to release audit logs.
    # Place half of supplemental files in early/middle alphabetical prefixes (audit_logs/, tax_rules/)
    # and half in late prefixes (runbooks/) so anchor files stay well distributed across context depth.
    audit_budget = int(deficit * 0.45)
    tax_budget = deficit - audit_budget

    # Build release audit changelog parts (~25k tokens max per file for realistic file sizes)
    audit_part = 1
    audit_entry_idx = 1
    audit_tokens_added = 0
    while audit_tokens_added < audit_budget - 80:
        header = (
            f"# Billing Platform Production Release & Verification Log (Part {audit_part:02d})\n\n"
            "Chronological engineering audit log of schema migrations, query-plan benchmarks, "
            "and ledger parity sign-offs across LedgerBench services.\n\n"
        )
        part_lines = [header]
        part_tokens = counter.count_primary(header)
        max_part_tokens = min(22_000, audit_budget - audit_tokens_added)

        while part_tokens < max_part_tokens - 70:
            remaining_here = max_part_tokens - part_tokens
            batch_n = max(1, min(40, remaining_here // 95))
            entries = generate_audit_changelog_entries(rng, audit_entry_idx, batch_n)
            for entry in entries:
                etok = counter.count_primary(entry + "\n")
                if part_tokens + etok > max_part_tokens + 40:
                    break
                part_lines.append(entry + "\n")
                part_tokens += etok
                audit_entry_idx += 1
            else:
                continue
            break

        content = "".join(part_lines)
        # Split audit logs across early (`audit_logs/`) and late (`runbooks/changelog_`) paths
        if audit_part % 2 == 1:
            rel_path = f"audit_logs/release_verification_log_part_{audit_part:02d}.md"
        else:
            rel_path = f"runbooks/release_verification_log_part_{audit_part:02d}.md"
        files[rel_path] = content
        audit_tokens_added += counter.count_primary(content)
        audit_part += 1

    # Recompute exact remaining deficit and fill precisely with US municipal tax district CSV parts
    current_tokens = sum(counter.count_primary(text) for text in files.values())
    remaining = target_tokens - current_tokens
    tax_part = 1
    district_idx = 1
    csv_header = (
        "district_code,district_name,state_rate_bps,local_rate_bps,"
        "combined_rate_bps,saas_taxability,effective_date,fips_ref\n"
    )
    while remaining > tolerance:
        part_rows = [csv_header]
        part_tokens = counter.count_primary(csv_header)
        part_cap = min(28_000, remaining)

        while part_tokens < part_cap - 25:
            gap = part_cap - part_tokens
            batch_n = max(1, min(120, gap // 32))
            rows = generate_district_schedule_rows(rng, district_idx, batch_n)
            added_any = False
            for row in rows:
                line = row + "\n"
                rtok = counter.count_primary(line)
                if part_tokens + rtok > part_cap + 15:
                    break
                part_rows.append(line)
                part_tokens += rtok
                district_idx += 1
                added_any = True
            if not added_any:
                break

        content = "".join(part_rows)
        rel_path = f"tax_rules/us_municipal_rate_schedule_part_{tax_part:02d}.csv"
        files[rel_path] = content
        current_tokens = sum(counter.count_primary(text) for text in files.values())
        remaining = target_tokens - current_tokens
        tax_part += 1
        if tax_part > 40:
            break

    return files


def generate_tier(
    tier_name: str,
    output_dir: Path,
    counter: TokenCounter,
    seed: int,
) -> dict:
    cfg = TIERS[tier_name]
    target_tokens = int(cfg["target_tokens"])
    tolerance = int(cfg["tolerance"])

    files = build_base_files_for_tier(tier_name, cfg)
    files = calibrate_tier_files(tier_name, files, target_tokens, tolerance, counter, seed)

    tier_dir = output_dir / tier_name
    if tier_dir.exists():
        shutil.rmtree(tier_dir)
    tier_dir.mkdir(parents=True, exist_ok=True)

    records: list[FileRecord] = []
    anchor_paths = {
        "migrations/migration_014.sql",
        "migrations/migration_029.sql",
        "migrations/migration_047.sql",
        "openapi/billing_core_v3.yaml",
        "openapi/metering_ingest_v3.yaml",
        "openapi/settlement_ledger_v2.yaml",
        "rfcs/RFC-002-idempotent-metering-pipeline.md",
        "rfcs/RFC-003-eu-vat-proration-and-rounding.md",
        "rfcs/RFC-004-dst-aware-billing-cutoffs.md",
        "tax_rules/eu_vat_rules_2026.csv",
        "postmortems/INC-2025-0912-duplicate-billing-after-purge.md",
        "postmortems/INC-2025-1103-est-fallback-double-bill.md",
    }

    sorted_paths = sorted(files.keys())
    cumulative_tokens = 0
    anchor_positions: dict[str, dict[str, float | int]] = {}

    for rel_path in sorted_paths:
        content = files[rel_path]
        full_path = tier_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content, encoding="utf-8", newline="\n")

        b = content.encode("utf-8")
        tok_p = counter.count_primary(content)
        tok_s = counter.count_secondary(content)
        digest = hashlib.sha256(b).hexdigest()

        if rel_path in anchor_paths:
            anchor_positions[rel_path] = {
                "start_token_offset": cumulative_tokens,
                "file_tokens": tok_p,
            }
        cumulative_tokens += tok_p

        records.append(
            FileRecord(
                rel_path=rel_path,
                content=content,
                chars=len(content),
                bytes_len=len(b),
                tokens_primary=tok_p,
                tokens_secondary=tok_s,
                sha256=digest,
            )
        )

    total_chars = sum(r.chars for r in records)
    total_bytes = sum(r.bytes_len for r in records)
    total_primary = sum(r.tokens_primary for r in records)
    total_secondary = (
        sum(r.tokens_secondary for r in records if r.tokens_secondary is not None)
        if counter.exact and all(r.tokens_secondary is not None for r in records)
        else None
    )

    for info in anchor_positions.values():
        info["depth_pct"] = round((int(info["start_token_offset"]) / max(1, total_primary)) * 100.0, 2)

    corpus_digest = hashlib.sha256(
        "\n".join(f"{r.rel_path}:{r.sha256}" for r in records).encode("utf-8")
    ).hexdigest()

    return {
        "tier": tier_name,
        "description": str(cfg["description"]),
        "target_tokens": target_tokens,
        "file_count": len(records),
        "total_chars": total_chars,
        "total_bytes": total_bytes,
        "total_tokens_primary": total_primary,
        "total_tokens_cl100k_base": total_secondary,
        "delta_from_target": total_primary - target_tokens,
        "corpus_sha256": corpus_digest,
        "anchor_positions": anchor_positions,
        "files": [
            {
                "path": r.rel_path,
                "chars": r.chars,
                "bytes": r.bytes_len,
                "tokens_primary": r.tokens_primary,
                "tokens_cl100k_base": r.tokens_secondary,
                "sha256": r.sha256,
            }
            for r in records
        ],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate deterministic 50K / 120K / 300K billing-platform corpora for context-cliff evaluation."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Output root directory (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--tiers",
        nargs="+",
        choices=list(TIERS.keys()),
        default=list(TIERS.keys()),
        help="Subset of tiers to generate (default: all three tiers)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"Deterministic PRNG seed (default: {DEFAULT_SEED})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    counter = TokenCounter()
    output_dir: Path = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict = {
        "schema_version": "1.0.0",
        "seed": args.seed,
        "tokenizer": counter.method,
        "tokenizer_exact": counter.exact,
        "tokenizer_disclosure": counter.disclosure,
        "tiers": {},
    }

    for tier_name in args.tiers:
        summary = generate_tier(tier_name, output_dir, counter, args.seed)
        manifest["tiers"][tier_name] = summary
        cl100k_str = (
            f" | cl100k={summary['total_tokens_cl100k_base']:,}"
            if summary["total_tokens_cl100k_base"] is not None
            else ""
        )
        print(
            f"[ok] {tier_name:<9} files={summary['file_count']:>3} | "
            f"tokens={summary['total_tokens_primary']:>7,} (target {summary['target_tokens']:,}, "
            f"delta {summary['delta_from_target']:+d}){cl100k_str} | "
            f"bytes={summary['total_bytes']:>9,} | sha256={summary['corpus_sha256'][:12]}"
        )

    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"[ok] wrote manifest -> {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
