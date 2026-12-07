"""Command-line interface for LedgerBench."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ledgerbench.billing import run_billing_cycle
from ledgerbench.db import get_connection
from ledgerbench.seed import DEFAULT_PERIOD_END, DEFAULT_PERIOD_START, generate_dataset
from ledgerbench.validator import validate_invoice_payload


def verify_database(db_path: str | Path) -> dict[str, Any]:
    """Verify ledger double-entry conservation and finalized invoice checksums."""
    conn = get_connection(db_path)
    try:
        totals = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN entry_type = 'debit' THEN amount_cents ELSE 0 END), 0) AS debits,
                COALESCE(SUM(CASE WHEN entry_type = 'credit' THEN amount_cents ELSE 0 END), 0) AS credits
            FROM ledger_entries
            """
        ).fetchone()
        total_debits = int(totals["debits"])
        total_credits = int(totals["credits"])

        finalized_invoices = conn.execute(
            """
            SELECT id, tenant_id, period_start, period_end, currency, status,
                   subtotal_cents, tax_cents, prior_balance_cents, total_cents,
                   checksum, created_at
            FROM invoices
            WHERE status = 'finalized'
            ORDER BY id ASC
            """
        ).fetchall()

        verified_invoices = 0
        errors: list[str] = []

        if total_debits != total_credits:
            errors.append(
                f"Global ledger imbalance: debits={total_debits} != credits={total_credits}"
            )

        for inv in finalized_invoices:
            lines = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, invoice_id, tenant_id, metric_code, description,
                           quantity, unit_price_cents, amount_cents, tax_cents
                    FROM invoice_lines
                    WHERE invoice_id = ?
                    ORDER BY id ASC
                    """,
                    (inv["id"],),
                ).fetchall()
            ]
            entries = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT tenant_id, invoice_id, entry_type, account,
                           amount_cents, currency, reference_id, created_at
                    FROM ledger_entries
                    WHERE invoice_id = ?
                    ORDER BY id ASC
                    """,
                    (inv["id"],),
                ).fetchall()
            ]
            try:
                validate_invoice_payload(
                    {
                        "invoice": dict(inv),
                        "lines": lines,
                        "ledger_entries": entries,
                    }
                )
                verified_invoices += 1
            except ValueError as exc:
                errors.append(str(exc))

        return {
            "valid": len(errors) == 0,
            "verified_invoices": verified_invoices,
            "total_debits_cents": total_debits,
            "total_credits_cents": total_credits,
            "errors": errors,
        }
    finally:
        conn.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ledgerbench",
        description="Usage billing ledger and metered ingestion engine.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    seed_cmd = sub.add_parser("seed", help="Generate deterministic billing dataset and catalog.")
    seed_cmd.add_argument("--db", required=True, help="Output SQLite database path.")
    seed_cmd.add_argument("--catalog", required=True, help="Output pricing catalog JSON path.")
    seed_cmd.add_argument("--seed", type=int, default=42)
    seed_cmd.add_argument("--tenants", type=int, default=20)
    seed_cmd.add_argument("--events", type=int, default=6000)

    bill_cmd = sub.add_parser("bill", help="Run a billing cycle over a closed period.")
    bill_cmd.add_argument("--db", required=True, help="SQLite database path.")
    bill_cmd.add_argument("--catalog", required=True, help="Pricing catalog JSON path.")
    bill_cmd.add_argument("--period-start", default=DEFAULT_PERIOD_START)
    bill_cmd.add_argument("--period-end", default=DEFAULT_PERIOD_END)

    verify_cmd = sub.add_parser("verify", help="Verify ledger balance and invoice checksums.")
    verify_cmd.add_argument("--db", required=True, help="SQLite database path.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "seed":
        result = generate_dataset(
            db_path=args.db,
            catalog_path=args.catalog,
            seed=args.seed,
            num_tenants=args.tenants,
            num_events=args.events,
        )
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    if args.command == "bill":
        result = run_billing_cycle(
            db_path=args.db,
            catalog_path=args.catalog,
            period_start=args.period_start,
            period_end=args.period_end,
        )
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    if args.command == "verify":
        result = verify_database(args.db)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["valid"] else 1

    return 2
