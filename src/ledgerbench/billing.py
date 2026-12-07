"""Metered billing cycle processor and graduated tier pricing engine."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ledgerbench.db import get_connection
from ledgerbench.models import PriceTier
from ledgerbench.validator import compute_invoice_checksum


def _format_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compute_prorated_invoice(
    line_items: list[dict[str, Any]],
    active_days: int,
    total_days: int,
    tax_rate_bps: int = 0,
) -> dict[str, Any]:
    """Compute a mid-cycle prorated invoice and tax breakdown across line items.

    Allocates prorated charges and line-level tax for subscription upgrades,
    seat changes, or partial-period cancellations.
    """
    if total_days <= 0:
        raise ValueError(f"total_days must be positive, got {total_days}")
    if active_days < 0 or active_days > total_days:
        raise ValueError(
            f"active_days must be within [0, {total_days}], got {active_days}"
        )
    if tax_rate_bps < 0:
        raise ValueError(f"tax_rate_bps must be non-negative, got {tax_rate_bps}")

    proration_ratio = active_days / total_days
    tax_rate = tax_rate_bps / 10000.0

    prorated_lines: list[dict[str, Any]] = []
    full_period_total_cents = 0
    line_credit_sum = 0

    for item in line_items:
        full_cents = int(item["full_period_cents"])
        if full_cents < 0:
            raise ValueError(f"Negative full_period_cents for {item['metric_code']}")
        full_period_total_cents += full_cents

        full_dollars = full_cents / 100.0
        prorated_dollars = round(full_dollars * proration_ratio, 2)
        tax_dollars = round(prorated_dollars * tax_rate, 2)

        prorated_cents = int(round(prorated_dollars * 100))
        line_tax_cents = int(round(tax_dollars * 100))
        line_total_cents = prorated_cents + line_tax_cents
        line_credit_sum += line_total_cents

        prorated_lines.append(
            {
                "metric_code": str(item["metric_code"]),
                "prorated_cents": prorated_cents,
                "tax_cents": line_tax_cents,
                "total_cents": line_total_cents,
            }
        )

    aggregate_full_dollars = full_period_total_cents / 100.0
    subtotal_dollars = round(aggregate_full_dollars * proration_ratio, 2)
    subtotal_cents = int(round(subtotal_dollars * 100))
    tax_cents = int(round(round(subtotal_dollars * tax_rate, 2) * 100))
    total_cents = subtotal_cents + tax_cents

    return {
        "lines": prorated_lines,
        "subtotal_cents": subtotal_cents,
        "tax_cents": tax_cents,
        "total_cents": total_cents,
        "ledger_debits_cents": total_cents,
        "ledger_credits_cents": line_credit_sum,
    }


def slice_billing_window(
    start_date: str,
    num_days: int,
    tz_name: str = "America/New_York",
) -> list[tuple[str, str]]:
    """Slice a multi-day tenant billing span into half-open UTC ISO-8601 daily windows."""
    if num_days <= 0:
        raise ValueError(f"num_days must be positive, got {num_days}")

    base_day = date.fromisoformat(start_date)
    tenant_tz = ZoneInfo(tz_name)
    windows: list[tuple[str, str]] = []

    for day_offset in range(num_days):
        current_day = base_day + timedelta(days=day_offset)
        local_midnight = datetime(
            current_day.year,
            current_day.month,
            current_day.day,
            0,
            0,
            0,
            tzinfo=tenant_tz,
        )
        window_start_utc = local_midnight.astimezone(timezone.utc)
        window_end_utc = window_start_utc + timedelta(days=1)
        windows.append((_format_utc_iso(window_start_utc), _format_utc_iso(window_end_utc)))

    return windows


def filter_events_in_windows(
    events: list[dict[str, Any]],
    windows: list[tuple[str, str]],
) -> dict[int, list[dict[str, Any]]]:
    """Bucket usage event records into half-open UTC billing windows."""
    bucketed: dict[int, list[dict[str, Any]]] = {idx: [] for idx in range(len(windows))}
    for ev in events:
        ts = str(ev["occurred_at"])
        for idx, (start_iso, end_iso) in enumerate(windows):
            if start_iso <= ts < end_iso:
                bucketed[idx].append(ev)
    return bucketed


def compute_tiered_charge(
    quantity: int,
    tiers: list[PriceTier],
    multiplier: Decimal = Decimal("1"),
) -> int:
    """Compute exact integer cent charge across graduated pricing tiers."""
    if quantity <= 0:
        return 0

    total = Decimal("0")
    lower_bound = 0
    for tier in tiers:
        if quantity <= lower_bound:
            break
        if tier.up_to is None:
            tier_units = quantity - lower_bound
        else:
            tier_units = min(quantity, tier.up_to) - lower_bound
        if tier_units > 0:
            total += Decimal(tier.flat_fee_cents)
            total += Decimal(tier_units) * tier.unit_price_cents * multiplier
        if tier.up_to is None:
            break
        lower_bound = tier.up_to

    return int(total.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _classify_usage_event(
    catalog_path: Path,
    plan_id: str,
    metric_code: str,
    region: str,
    metadata_json: str,
) -> tuple[str, str, Decimal, list[PriceTier], str]:
    """Classify a single usage event against the JSON pricing catalog on disk."""
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    _ = json.loads(metadata_json) if metadata_json else {}

    plan_multiplier = Decimal(str(catalog["plan_multipliers"].get(plan_id, "1.00")))

    matched_metric = metric_code
    region_multiplier = Decimal("1.00")
    bucket_suffix = "std"

    for rule in catalog["classification_rules"]:
        metric_re = re.compile(rule["metric_pattern"])
        region_re = re.compile(rule["region_pattern"])
        if metric_re.match(metric_code) and region_re.match(region):
            matched_metric = rule["billable_metric"]
            region_multiplier = Decimal(str(rule["region_multiplier"]))
            bucket_suffix = rule["bucket_suffix"]
            break

    metric_spec = catalog["metrics"][matched_metric]
    tiers = [
        PriceTier(
            up_to=t["up_to"],
            unit_price_cents=Decimal(str(t["unit_price_cents"])),
            flat_fee_cents=int(t.get("flat_fee_cents", 0)),
        )
        for t in metric_spec["tiers"]
    ]
    effective_multiplier = plan_multiplier * region_multiplier
    return matched_metric, bucket_suffix, effective_multiplier, tiers, metric_spec["description"]


def _compute_prior_balance(
    conn: sqlite3.Connection,
    tenant_id: str,
    period_start: str,
) -> int:
    """Compute a tenant's unpaid accounts-receivable balance prior to period_start."""
    rows = conn.execute(
        """
        SELECT id, tenant_id, invoice_id, entry_type, account, amount_cents, created_at
        FROM ledger_entries
        """
    ).fetchall()

    balance_cents = 0
    for row in rows:
        if row["tenant_id"] != tenant_id:
            continue
        if row["account"] != "accounts_receivable":
            continue
        if row["created_at"] >= period_start:
            continue

        invoice_id = row["invoice_id"]
        if invoice_id is not None:
            inv_row = conn.execute(
                "SELECT status FROM invoices WHERE id = ?",
                (invoice_id,),
            ).fetchone()
            if inv_row is not None and inv_row["status"] == "void":
                continue

        if row["entry_type"] == "debit":
            balance_cents += int(row["amount_cents"])
        else:
            balance_cents -= int(row["amount_cents"])

    return balance_cents


def _validate_invoice_subprocess(payload: dict[str, Any]) -> dict[str, Any]:
    """Run the standalone invoice validator in an isolated child process."""
    env = os.environ.copy()
    package_parent = str(Path(__file__).resolve().parent.parent)
    existing_pythonpath = env.get("PYTHONPATH", "")
    if existing_pythonpath:
        env["PYTHONPATH"] = f"{package_parent}{os.pathsep}{existing_pythonpath}"
    else:
        env["PYTHONPATH"] = package_parent

    completed = subprocess.run(
        [sys.executable, "-m", "ledgerbench.validator"],
        input=json.dumps(payload, sort_keys=True),
        text=True,
        capture_output=True,
        check=True,
        env=env,
    )
    return json.loads(completed.stdout)


def run_billing_cycle(
    db_path: str | Path,
    catalog_path: str | Path,
    period_start: str,
    period_end: str,
) -> dict[str, Any]:
    """Execute a full billing cycle for all active tenants in [period_start, period_end)."""
    cat_path = Path(catalog_path)
    conn = get_connection(db_path)

    invoices_created = 0
    cycle_total_cents = 0
    subprocess_spawns = 0
    invoice_checksums: list[str] = []

    try:
        tenant_id_rows = conn.execute(
            "SELECT id FROM tenants WHERE status = 'active' ORDER BY id ASC"
        ).fetchall()

        period_tag = period_start[:10]

        for tenant_id_row in tenant_id_rows:
            tenant_id = str(tenant_id_row["id"])
            tenant = conn.execute(
                "SELECT id, name, plan_id, currency, timezone, status FROM tenants WHERE id = ?",
                (tenant_id,),
            ).fetchone()
            if tenant is None:
                continue

            plan = conn.execute(
                """
                SELECT id, name, currency, base_fee_cents, tax_rate_bps, billing_interval
                FROM plans
                WHERE id = ?
                """,
                (tenant["plan_id"],),
            ).fetchone()
            if plan is None:
                raise ValueError(f"Unknown plan {tenant['plan_id']} for tenant {tenant_id}")

            existing = conn.execute(
                """
                SELECT id FROM invoices
                WHERE tenant_id = ? AND period_start = ? AND period_end = ?
                """,
                (tenant_id, period_start, period_end),
            ).fetchone()
            if existing is not None:
                continue

            event_id_rows = conn.execute(
                """
                SELECT id FROM usage_events
                WHERE tenant_id = ? AND occurred_at >= ? AND occurred_at < ?
                ORDER BY occurred_at ASC, id ASC
                """,
                (tenant_id, period_start, period_end),
            ).fetchall()

            usage_buckets: dict[tuple[str, str], dict[str, Any]] = {}
            for ev_id_row in event_id_rows:
                ev = conn.execute(
                    """
                    SELECT id, tenant_id, metric_code, quantity, occurred_at, region, metadata_json
                    FROM usage_events
                    WHERE id = ?
                    """,
                    (ev_id_row["id"],),
                ).fetchone()
                if ev is None:
                    continue

                billable_metric, bucket_suffix, multiplier, tiers, desc = _classify_usage_event(
                    cat_path,
                    str(plan["id"]),
                    str(ev["metric_code"]),
                    str(ev["region"]),
                    str(ev["metadata_json"]),
                )
                bucket_key = (billable_metric, bucket_suffix)
                if bucket_key not in usage_buckets:
                    usage_buckets[bucket_key] = {
                        "quantity": 0,
                        "multiplier": multiplier,
                        "tiers": tiers,
                        "description": f"{desc} ({bucket_suffix})",
                    }
                usage_buckets[bucket_key]["quantity"] += int(ev["quantity"])

            invoice_id = f"inv_{tenant_id}_{period_tag}"
            lines: list[dict[str, Any]] = [
                {
                    "id": f"line_{tenant_id}_{period_tag}_000",
                    "invoice_id": invoice_id,
                    "tenant_id": tenant_id,
                    "metric_code": "plan.base_fee",
                    "description": f"{plan['name']} monthly subscription",
                    "quantity": 1,
                    "unit_price_cents": str(int(plan["base_fee_cents"])),
                    "amount_cents": int(plan["base_fee_cents"]),
                    "tax_cents": 0,
                }
            ]

            for line_idx, (billable_metric, bucket_suffix) in enumerate(
                sorted(usage_buckets.keys()),
                start=1,
            ):
                bucket = usage_buckets[(billable_metric, bucket_suffix)]
                quantity = int(bucket["quantity"])
                amount_cents = compute_tiered_charge(
                    quantity=quantity,
                    tiers=bucket["tiers"],
                    multiplier=bucket["multiplier"],
                )
                effective_rate = (
                    (Decimal(amount_cents) / Decimal(quantity)).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    if quantity > 0
                    else Decimal("0.0000")
                )
                lines.append(
                    {
                        "id": f"line_{tenant_id}_{period_tag}_{line_idx:03d}",
                        "invoice_id": invoice_id,
                        "tenant_id": tenant_id,
                        "metric_code": f"{billable_metric}:{bucket_suffix}",
                        "description": bucket["description"],
                        "quantity": quantity,
                        "unit_price_cents": str(effective_rate),
                        "amount_cents": amount_cents,
                        "tax_cents": 0,
                    }
                )

            subtotal_cents = sum(int(line["amount_cents"]) for line in lines)
            tax_cents = int(
                (Decimal(subtotal_cents) * Decimal(int(plan["tax_rate_bps"])) / Decimal(10000)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            prior_balance_cents = _compute_prior_balance(conn, tenant_id, period_start)
            total_cents = subtotal_cents + tax_cents + prior_balance_cents

            current_charge = subtotal_cents + tax_cents
            ledger_entries: list[dict[str, Any]] = [
                {
                    "tenant_id": tenant_id,
                    "invoice_id": invoice_id,
                    "entry_type": "debit",
                    "account": "accounts_receivable",
                    "amount_cents": current_charge,
                    "currency": str(plan["currency"]),
                    "reference_id": f"ref_ar_{invoice_id}",
                    "created_at": period_end,
                },
                {
                    "tenant_id": tenant_id,
                    "invoice_id": invoice_id,
                    "entry_type": "credit",
                    "account": "usage_revenue",
                    "amount_cents": subtotal_cents,
                    "currency": str(plan["currency"]),
                    "reference_id": f"ref_rev_{invoice_id}",
                    "created_at": period_end,
                },
            ]
            if tax_cents > 0:
                ledger_entries.append(
                    {
                        "tenant_id": tenant_id,
                        "invoice_id": invoice_id,
                        "entry_type": "credit",
                        "account": "tax_payable",
                        "amount_cents": tax_cents,
                        "currency": str(plan["currency"]),
                        "reference_id": f"ref_tax_{invoice_id}",
                        "created_at": period_end,
                    }
                )

            invoice_record: dict[str, Any] = {
                "id": invoice_id,
                "tenant_id": tenant_id,
                "period_start": period_start,
                "period_end": period_end,
                "currency": str(plan["currency"]),
                "status": "finalized",
                "subtotal_cents": subtotal_cents,
                "tax_cents": tax_cents,
                "prior_balance_cents": prior_balance_cents,
                "total_cents": total_cents,
                "checksum": "",
                "created_at": period_end,
            }
            payload = {
                "invoice": invoice_record,
                "lines": lines,
                "ledger_entries": ledger_entries,
            }
            invoice_record["checksum"] = compute_invoice_checksum(payload)

            _validate_invoice_subprocess(payload)
            subprocess_spawns += 1

            conn.execute(
                """
                INSERT INTO invoices (
                    id, tenant_id, period_start, period_end, currency, status,
                    subtotal_cents, tax_cents, prior_balance_cents, total_cents,
                    checksum, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    invoice_record["id"],
                    invoice_record["tenant_id"],
                    invoice_record["period_start"],
                    invoice_record["period_end"],
                    invoice_record["currency"],
                    invoice_record["status"],
                    invoice_record["subtotal_cents"],
                    invoice_record["tax_cents"],
                    invoice_record["prior_balance_cents"],
                    invoice_record["total_cents"],
                    invoice_record["checksum"],
                    invoice_record["created_at"],
                ),
            )
            conn.commit()

            for line in lines:
                conn.execute(
                    """
                    INSERT INTO invoice_lines (
                        id, invoice_id, tenant_id, metric_code, description,
                        quantity, unit_price_cents, amount_cents, tax_cents
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        line["id"],
                        line["invoice_id"],
                        line["tenant_id"],
                        line["metric_code"],
                        line["description"],
                        line["quantity"],
                        line["unit_price_cents"],
                        line["amount_cents"],
                        line["tax_cents"],
                    ),
                )
                conn.commit()

            for entry in ledger_entries:
                conn.execute(
                    """
                    INSERT INTO ledger_entries (
                        tenant_id, invoice_id, entry_type, account,
                        amount_cents, currency, reference_id, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry["tenant_id"],
                        entry["invoice_id"],
                        entry["entry_type"],
                        entry["account"],
                        entry["amount_cents"],
                        entry["currency"],
                        entry["reference_id"],
                        entry["created_at"],
                    ),
                )
                conn.commit()

            invoices_created += 1
            cycle_total_cents += total_cents
            invoice_checksums.append(f"{tenant_id}:{invoice_record['checksum']}")
    finally:
        conn.close()

    digest = hashlib.sha256("\n".join(invoice_checksums).encode("utf-8")).hexdigest()
    return {
        "invoices_created": invoices_created,
        "total_cents": cycle_total_cents,
        "checksum": digest,
        "subprocess_spawns": subprocess_spawns,
    }
