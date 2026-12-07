"""Standalone invoice schema, accounting balance, and checksum validator."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

VALID_CURRENCIES = frozenset({"USD", "EUR", "GBP", "CAD", "JPY"})


def compute_invoice_checksum(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 checksum for an invoice and its lines."""
    invoice = payload["invoice"]
    lines = sorted(
        payload["lines"],
        key=lambda item: (item["metric_code"], item["description"], item["id"]),
    )
    canonical = {
        "invoice": {
            "id": invoice["id"],
            "tenant_id": invoice["tenant_id"],
            "period_start": invoice["period_start"],
            "period_end": invoice["period_end"],
            "currency": invoice["currency"],
            "subtotal_cents": int(invoice["subtotal_cents"]),
            "tax_cents": int(invoice["tax_cents"]),
            "prior_balance_cents": int(invoice["prior_balance_cents"]),
            "total_cents": int(invoice["total_cents"]),
        },
        "lines": [
            {
                "id": line["id"],
                "metric_code": line["metric_code"],
                "description": line["description"],
                "quantity": int(line["quantity"]),
                "unit_price_cents": str(line["unit_price_cents"]),
                "amount_cents": int(line["amount_cents"]),
                "tax_cents": int(line.get("tax_cents", 0)),
            }
            for line in lines
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_invoice_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate invoice schema, line-item totals, double-entry balance, and checksum."""
    if not isinstance(payload, dict):
        raise ValueError("Invoice payload must be a JSON object")

    for section in ("invoice", "lines", "ledger_entries"):
        if section not in payload:
            raise ValueError(f"Missing required payload section: {section}")

    invoice = payload["invoice"]
    lines = payload["lines"]
    ledger_entries = payload["ledger_entries"]

    required_invoice_fields = (
        "id",
        "tenant_id",
        "period_start",
        "period_end",
        "currency",
        "subtotal_cents",
        "tax_cents",
        "prior_balance_cents",
        "total_cents",
        "checksum",
    )
    for field_name in required_invoice_fields:
        if field_name not in invoice:
            raise ValueError(f"Invoice missing required field: {field_name}")

    currency = invoice["currency"]
    if currency not in VALID_CURRENCIES:
        raise ValueError(f"Unsupported invoice currency: {currency}")

    if not lines:
        raise ValueError(f"Invoice {invoice['id']} contains no line items")

    line_sum = 0
    for line in lines:
        amount = int(line["amount_cents"])
        if amount < 0:
            raise ValueError(f"Negative line item amount on invoice {invoice['id']}")
        line_sum += amount

    subtotal = int(invoice["subtotal_cents"])
    tax = int(invoice["tax_cents"])
    prior_balance = int(invoice["prior_balance_cents"])
    total = int(invoice["total_cents"])

    if line_sum != subtotal:
        raise ValueError(
            f"Line sum mismatch on {invoice['id']}: lines={line_sum} != subtotal={subtotal}"
        )

    expected_total = subtotal + tax + prior_balance
    if total != expected_total:
        raise ValueError(
            f"Invoice total mismatch on {invoice['id']}: total={total} != expected={expected_total}"
        )

    debit_total = 0
    credit_total = 0
    for entry in ledger_entries:
        amount = int(entry["amount_cents"])
        if amount < 0:
            raise ValueError(f"Negative ledger entry on invoice {invoice['id']}")
        if entry["entry_type"] == "debit":
            debit_total += amount
        elif entry["entry_type"] == "credit":
            credit_total += amount
        else:
            raise ValueError(f"Unknown ledger entry_type: {entry['entry_type']}")

    current_period_charge = subtotal + tax
    if debit_total != credit_total:
        raise ValueError(
            f"Unbalanced ledger entries on {invoice['id']}: debits={debit_total} != credits={credit_total}"
        )
    if debit_total != current_period_charge:
        raise ValueError(
            f"Ledger charge mismatch on {invoice['id']}: debits={debit_total} != charge={current_period_charge}"
        )

    expected_checksum = compute_invoice_checksum(payload)
    if invoice["checksum"] != expected_checksum:
        raise ValueError(
            f"Checksum mismatch on {invoice['id']}: got {invoice['checksum']}, expected {expected_checksum}"
        )

    return {
        "valid": True,
        "invoice_id": invoice["id"],
        "checksum": expected_checksum,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a serialized LedgerBench invoice payload.")
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Path to JSON payload file (reads from stdin if omitted).",
    )
    args = parser.parse_args(argv)

    try:
        raw = args.file.read_text(encoding="utf-8") if args.file else sys.stdin.read()
        payload = json.loads(raw)
        result = validate_invoice_payload(payload)
    except Exception as exc:
        print(json.dumps({"valid": False, "error": str(exc)}), file=sys.stderr)
        return 1

    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
