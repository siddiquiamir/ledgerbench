"""Deterministic dataset and pricing catalog generator for LedgerBench."""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from ledgerbench.db import get_connection, init_db

DEFAULT_PERIOD_START = "2026-10-01T00:00:00Z"
DEFAULT_PERIOD_END = "2026-11-01T00:00:00Z"

PLANS_SPEC: list[dict[str, Any]] = [
    {
        "id": "starter_usd",
        "name": "Starter",
        "currency": "USD",
        "base_fee_cents": 4900,
        "tax_rate_bps": 825,
        "billing_interval": "monthly",
        "plan_multiplier": "1.00",
    },
    {
        "id": "growth_usd",
        "name": "Growth",
        "currency": "USD",
        "base_fee_cents": 19900,
        "tax_rate_bps": 825,
        "billing_interval": "monthly",
        "plan_multiplier": "0.95",
    },
    {
        "id": "scale_eur",
        "name": "Scale EU",
        "currency": "EUR",
        "base_fee_cents": 49900,
        "tax_rate_bps": 1900,
        "billing_interval": "monthly",
        "plan_multiplier": "0.90",
    },
    {
        "id": "enterprise_gbp",
        "name": "Enterprise UK",
        "currency": "GBP",
        "base_fee_cents": 125000,
        "tax_rate_bps": 2000,
        "billing_interval": "monthly",
        "plan_multiplier": "0.85",
    },
]

DEFAULT_CATALOG: dict[str, Any] = {
    "version": "2026.10",
    "plan_multipliers": {p["id"]: p["plan_multiplier"] for p in PLANS_SPEC},
    "metrics": {
        "api.requests": {
            "description": "API request volume",
            "tiers": [
                {"up_to": 5000, "unit_price_cents": "0.040", "flat_fee_cents": 0},
                {"up_to": 25000, "unit_price_cents": "0.025", "flat_fee_cents": 0},
                {"up_to": None, "unit_price_cents": "0.015", "flat_fee_cents": 0},
            ],
        },
        "compute.vcpu_sec": {
            "description": "Worker vCPU compute seconds",
            "tiers": [
                {"up_to": 2000, "unit_price_cents": "0.180", "flat_fee_cents": 0},
                {"up_to": 15000, "unit_price_cents": "0.120", "flat_fee_cents": 0},
                {"up_to": None, "unit_price_cents": "0.080", "flat_fee_cents": 0},
            ],
        },
        "storage.gb_hour": {
            "description": "Hot ledger object storage GB-hours",
            "tiers": [
                {"up_to": 500, "unit_price_cents": "0.350", "flat_fee_cents": 0},
                {"up_to": None, "unit_price_cents": "0.220", "flat_fee_cents": 0},
            ],
        },
        "egress.gb": {
            "description": "External network egress GB",
            "tiers": [
                {"up_to": 150, "unit_price_cents": "8.500", "flat_fee_cents": 0},
                {"up_to": 750, "unit_price_cents": "6.250", "flat_fee_cents": 0},
                {"up_to": None, "unit_price_cents": "4.000", "flat_fee_cents": 0},
            ],
        },
        "webhooks.delivered": {
            "description": "Outbound webhook deliveries",
            "tiers": [
                {"up_to": 1000, "unit_price_cents": "0.100", "flat_fee_cents": 0},
                {"up_to": None, "unit_price_cents": "0.050", "flat_fee_cents": 0},
            ],
        },
    },
    "classification_rules": [
        {
            "name": "eu_egress_surcharge",
            "metric_pattern": r"^egress\.gb$",
            "region_pattern": r"^eu-(central|west)-[0-9]+$",
            "billable_metric": "egress.gb",
            "region_multiplier": "1.12",
            "bucket_suffix": "eu",
        },
        {
            "name": "ap_compute_surcharge",
            "metric_pattern": r"^compute\.vcpu_sec$",
            "region_pattern": r"^ap-(northeast|southeast)-[0-9]+$",
            "billable_metric": "compute.vcpu_sec",
            "region_multiplier": "1.15",
            "bucket_suffix": "apac",
        },
        {
            "name": "api_gateway_variants",
            "metric_pattern": r"^api\.(requests|graphql|rest)$",
            "region_pattern": r".*",
            "billable_metric": "api.requests",
            "region_multiplier": "1.00",
            "bucket_suffix": "std",
        },
        {
            "name": "compute_standard",
            "metric_pattern": r"^compute\.vcpu_sec$",
            "region_pattern": r".*",
            "billable_metric": "compute.vcpu_sec",
            "region_multiplier": "1.00",
            "bucket_suffix": "std",
        },
        {
            "name": "storage_standard",
            "metric_pattern": r"^storage\.gb_hour$",
            "region_pattern": r".*",
            "billable_metric": "storage.gb_hour",
            "region_multiplier": "1.00",
            "bucket_suffix": "std",
        },
        {
            "name": "egress_standard",
            "metric_pattern": r"^egress\.gb$",
            "region_pattern": r".*",
            "billable_metric": "egress.gb",
            "region_multiplier": "1.00",
            "bucket_suffix": "std",
        },
        {
            "name": "webhooks_standard",
            "metric_pattern": r"^webhooks\.delivered$",
            "region_pattern": r".*",
            "billable_metric": "webhooks.delivered",
            "region_multiplier": "1.00",
            "bucket_suffix": "std",
        },
    ],
}

RAW_METRICS = [
    ("api.requests", (50, 1200)),
    ("api.graphql", (25, 650)),
    ("api.rest", (40, 900)),
    ("compute.vcpu_sec", (10, 400)),
    ("storage.gb_hour", (1, 45)),
    ("egress.gb", (1, 18)),
    ("webhooks.delivered", (5, 160)),
]

REGIONS = [
    "us-east-1",
    "us-west-2",
    "eu-central-1",
    "eu-west-1",
    "ap-northeast-1",
    "ap-southeast-1",
]

TIMEZONES = [
    "UTC",
    "America/New_York",
    "Europe/Berlin",
    "Europe/London",
    "Asia/Tokyo",
]


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_dataset(
    db_path: str | Path,
    catalog_path: str | Path,
    seed: int = 42,
    num_tenants: int = 20,
    num_events: int = 6000,
) -> dict[str, Any]:
    """Generate a deterministic SQLite billing dataset and JSON pricing catalog."""
    rng = random.Random(seed)
    db_file = Path(db_path)
    cat_file = Path(catalog_path)

    if str(db_path) != ":memory:" and db_file.exists():
        db_file.unlink()
    cat_file.parent.mkdir(parents=True, exist_ok=True)
    cat_file.write_text(json.dumps(DEFAULT_CATALOG, indent=2, sort_keys=True), encoding="utf-8")

    conn = get_connection(db_path)
    try:
        init_db(conn)

        plan_rows = [
            (
                p["id"],
                p["name"],
                p["currency"],
                p["base_fee_cents"],
                p["tax_rate_bps"],
                p["billing_interval"],
            )
            for p in PLANS_SPEC
        ]
        conn.executemany(
            """
            INSERT INTO plans (id, name, currency, base_fee_cents, tax_rate_bps, billing_interval)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            plan_rows,
        )

        tenant_rows: list[tuple[Any, ...]] = []
        endpoint_rows: list[tuple[Any, ...]] = []
        prior_invoice_rows: list[tuple[Any, ...]] = []
        prior_ledger_rows: list[tuple[Any, ...]] = []

        base_created = datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc)
        prior_months = [
            ("2026-06-01T00:00:00Z", "2026-07-01T00:00:00Z"),
            ("2026-07-01T00:00:00Z", "2026-08-01T00:00:00Z"),
            ("2026-08-01T00:00:00Z", "2026-09-01T00:00:00Z"),
            ("2026-09-01T00:00:00Z", "2026-10-01T00:00:00Z"),
        ]

        tenant_ids: list[str] = []
        for idx in range(1, num_tenants + 1):
            plan = PLANS_SPEC[(idx - 1) % len(PLANS_SPEC)]
            tenant_id = f"ten_{idx:04d}"
            tenant_ids.append(tenant_id)
            tz_name = TIMEZONES[(idx - 1) % len(TIMEZONES)]
            created_at = _iso_utc(base_created + timedelta(days=idx))
            tenant_rows.append(
                (
                    tenant_id,
                    f"Acme Cloud Division {idx:03d}",
                    plan["id"],
                    plan["currency"],
                    tz_name,
                    "active",
                    created_at,
                )
            )
            endpoint_rows.append(
                (
                    f"wh_{idx:04d}",
                    tenant_id,
                    f"https://hooks.tenant-{idx:04d}.example.internal/billing",
                    f"whsec_{rng.getrandbits(128):032x}",
                    json.dumps(["invoice.finalized", "payment.failed"]),
                    1,
                )
            )

            for m_idx, (p_start, p_end) in enumerate(prior_months, start=1):
                inv_id = f"inv_{tenant_id}_{p_start[:7]}"
                subtotal = plan["base_fee_cents"] + rng.randint(1500, 45000)
                tax = int(
                    (Decimal(subtotal) * Decimal(plan["tax_rate_bps"]) / Decimal(10000)).quantize(
                        Decimal("1"), rounding=ROUND_HALF_UP
                    )
                )
                total = subtotal + tax
                is_void = (idx % 17 == 0 and m_idx == 1)
                if is_void:
                    inv_status = "void"
                elif m_idx == len(prior_months) and idx % 4 == 0:
                    inv_status = "open"
                else:
                    inv_status = "paid"

                prior_invoice_rows.append(
                    (
                        inv_id,
                        tenant_id,
                        p_start,
                        p_end,
                        plan["currency"],
                        inv_status,
                        subtotal,
                        tax,
                        0,
                        total,
                        f"seed_{inv_id}",
                        p_end,
                    )
                )

                # Post balanced double-entry accounting entries for the prior invoice.
                prior_ledger_rows.append(
                    (
                        tenant_id,
                        inv_id,
                        "debit",
                        "accounts_receivable",
                        total,
                        plan["currency"],
                        f"ref_ar_{inv_id}",
                        p_end,
                    )
                )
                prior_ledger_rows.append(
                    (
                        tenant_id,
                        inv_id,
                        "credit",
                        "usage_revenue",
                        subtotal,
                        plan["currency"],
                        f"ref_rev_{inv_id}",
                        p_end,
                    )
                )
                if tax > 0:
                    prior_ledger_rows.append(
                        (
                            tenant_id,
                            inv_id,
                            "credit",
                            "tax_payable",
                            tax,
                            plan["currency"],
                            f"ref_tax_{inv_id}",
                            p_end,
                        )
                    )

                if inv_status == "paid":
                    settled_at = _iso_utc(
                        datetime.fromisoformat(p_end.replace("Z", "+00:00")) + timedelta(days=2)
                    )
                    prior_ledger_rows.append(
                        (
                            tenant_id,
                            inv_id,
                            "debit",
                            "cash_clearing",
                            total,
                            plan["currency"],
                            f"ref_cash_{inv_id}",
                            settled_at,
                        )
                    )
                    prior_ledger_rows.append(
                        (
                            tenant_id,
                            inv_id,
                            "credit",
                            "accounts_receivable",
                            total,
                            plan["currency"],
                            f"ref_pay_{inv_id}",
                            settled_at,
                        )
                    )
                elif inv_status == "open" and idx % 8 == 0:
                    # Partial payment leaves a real non-zero carry-forward balance.
                    partial = total // 2
                    settled_at = _iso_utc(
                        datetime.fromisoformat(p_end.replace("Z", "+00:00")) + timedelta(days=3)
                    )
                    prior_ledger_rows.append(
                        (
                            tenant_id,
                            inv_id,
                            "debit",
                            "cash_clearing",
                            partial,
                            plan["currency"],
                            f"ref_cash_partial_{inv_id}",
                            settled_at,
                        )
                    )
                    prior_ledger_rows.append(
                        (
                            tenant_id,
                            inv_id,
                            "credit",
                            "accounts_receivable",
                            partial,
                            plan["currency"],
                            f"ref_pay_partial_{inv_id}",
                            settled_at,
                        )
                    )

        conn.executemany(
            """
            INSERT INTO tenants (id, name, plan_id, currency, timezone, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            tenant_rows,
        )
        conn.executemany(
            """
            INSERT INTO webhook_endpoints (id, tenant_id, url, secret, events_json, active)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            endpoint_rows,
        )
        conn.executemany(
            """
            INSERT INTO invoices (
                id, tenant_id, period_start, period_end, currency, status,
                subtotal_cents, tax_cents, prior_balance_cents, total_cents,
                checksum, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            prior_invoice_rows,
        )
        conn.executemany(
            """
            INSERT INTO ledger_entries (
                tenant_id, invoice_id, entry_type, account, amount_cents,
                currency, reference_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            prior_ledger_rows,
        )

        # Generate metered usage events spanning September (prior), October (target), and November (next).
        period_start_dt = datetime.fromisoformat(DEFAULT_PERIOD_START.replace("Z", "+00:00"))
        period_end_dt = datetime.fromisoformat(DEFAULT_PERIOD_END.replace("Z", "+00:00"))
        window_seconds = int((period_end_dt - period_start_dt).total_seconds())

        event_rows: list[tuple[Any, ...]] = []
        for e_idx in range(1, num_events + 1):
            tenant_id = tenant_ids[(e_idx - 1) % len(tenant_ids)]
            metric_code, (qty_min, qty_max) = RAW_METRICS[rng.randrange(len(RAW_METRICS))]
            quantity = rng.randint(qty_min, qty_max)
            region = REGIONS[rng.randrange(len(REGIONS))]

            roll = rng.random()
            if roll < 0.85:
                offset = rng.randint(0, window_seconds - 1)
                occurred_dt = period_start_dt + timedelta(seconds=offset)
            elif roll < 0.95:
                offset = rng.randint(1, 20 * 86400)
                occurred_dt = period_start_dt - timedelta(seconds=offset)
            else:
                offset = rng.randint(0, 10 * 86400)
                occurred_dt = period_end_dt + timedelta(seconds=offset)

            occurred_at = _iso_utc(occurred_dt)
            ingested_at = _iso_utc(occurred_dt + timedelta(seconds=rng.randint(1, 30)))
            event_id = f"evt_{e_idx:07d}"
            idem_key = f"idem_{tenant_id}_{e_idx:07d}"
            metadata = json.dumps(
                {
                    "cluster": f"prod-{region}",
                    "source": "metering-agent-v3",
                    "batch": e_idx // 250,
                },
                sort_keys=True,
            )
            event_rows.append(
                (
                    event_id,
                    tenant_id,
                    idem_key,
                    metric_code,
                    quantity,
                    occurred_at,
                    region,
                    metadata,
                    ingested_at,
                )
            )

        conn.executemany(
            """
            INSERT INTO usage_events (
                id, tenant_id, idempotency_key, metric_code, quantity,
                occurred_at, region, metadata_json, ingested_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            event_rows,
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "db_path": str(db_path),
        "catalog_path": str(catalog_path),
        "seed": seed,
        "num_tenants": num_tenants,
        "num_events": num_events,
        "period_start": DEFAULT_PERIOD_START,
        "period_end": DEFAULT_PERIOD_END,
    }
