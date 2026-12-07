"""Happy-path unit tests for tiered pricing, billing cycle execution, and validation."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ledgerbench.billing import (
    compute_prorated_invoice,
    compute_tiered_charge,
    filter_events_in_windows,
    run_billing_cycle,
    slice_billing_window,
)
from ledgerbench.cli import verify_database
from ledgerbench.models import PriceTier
from ledgerbench.validator import compute_invoice_checksum, validate_invoice_payload


def test_compute_tiered_charge_graduated() -> None:
    tiers = [
        PriceTier(up_to=100, unit_price_cents=Decimal("1.00")),
        PriceTier(up_to=500, unit_price_cents=Decimal("0.50")),
        PriceTier(up_to=None, unit_price_cents=Decimal("0.25")),
    ]
    assert compute_tiered_charge(0, tiers) == 0
    assert compute_tiered_charge(50, tiers) == 50
    assert compute_tiered_charge(200, tiers) == 150
    assert compute_tiered_charge(600, tiers) == 325


def test_run_billing_cycle_and_verify(small_seeded_env: dict[str, Any]) -> None:
    summary = run_billing_cycle(
        db_path=small_seeded_env["db_path"],
        catalog_path=small_seeded_env["catalog_path"],
        period_start=small_seeded_env["period_start"],
        period_end=small_seeded_env["period_end"],
    )

    assert summary["invoices_created"] == 4
    assert summary["total_cents"] > 0
    assert len(summary["checksum"]) == 64
    assert summary["subprocess_spawns"] == 4

    verification = verify_database(small_seeded_env["db_path"])
    assert verification["valid"] is True
    assert verification["verified_invoices"] == 4
    assert verification["total_debits_cents"] == verification["total_credits_cents"]

    # Re-running the same billing period should not create duplicate invoices.
    second_run = run_billing_cycle(
        db_path=small_seeded_env["db_path"],
        catalog_path=small_seeded_env["catalog_path"],
        period_start=small_seeded_env["period_start"],
        period_end=small_seeded_env["period_end"],
    )
    assert second_run["invoices_created"] == 0


def test_validator_rejects_unbalanced_ledger() -> None:
    payload: dict[str, Any] = {
        "invoice": {
            "id": "inv_test_01",
            "tenant_id": "ten_0001",
            "period_start": "2026-10-01T00:00:00Z",
            "period_end": "2026-11-01T00:00:00Z",
            "currency": "USD",
            "subtotal_cents": 1000,
            "tax_cents": 80,
            "prior_balance_cents": 0,
            "total_cents": 1080,
            "checksum": "",
        },
        "lines": [
            {
                "id": "line_1",
                "metric_code": "plan.base_fee",
                "description": "Base plan",
                "quantity": 1,
                "unit_price_cents": "1000",
                "amount_cents": 1000,
                "tax_cents": 0,
            }
        ],
        "ledger_entries": [
            {"entry_type": "debit", "account": "accounts_receivable", "amount_cents": 1080},
            {"entry_type": "credit", "account": "usage_revenue", "amount_cents": 1000},
            {"entry_type": "credit", "account": "tax_payable", "amount_cents": 80},
        ],
    }
    payload["invoice"]["checksum"] = compute_invoice_checksum(payload)

    valid_res = validate_invoice_payload(payload)
    assert valid_res["valid"] is True

    payload["ledger_entries"][-1]["amount_cents"] = 79
    try:
        validate_invoice_payload(payload)
        raise AssertionError("Expected ValueError for unbalanced ledger")
    except ValueError as exc:
        assert "Unbalanced ledger" in str(exc)


def test_compute_prorated_invoice_mid_cycle() -> None:
    items = [
        {"metric_code": "plan.base_fee", "full_period_cents": 10000},
        {"metric_code": "seats.addon", "full_period_cents": 5000},
    ]
    result = compute_prorated_invoice(items, active_days=15, total_days=30, tax_rate_bps=1000)

    assert result["subtotal_cents"] == 7500
    assert result["tax_cents"] == 750
    assert result["total_cents"] == 8250
    assert result["ledger_debits_cents"] == result["ledger_credits_cents"] == 8250
    assert [line["prorated_cents"] for line in result["lines"]] == [5000, 2500]


def test_slice_billing_window_standard_summer_days() -> None:
    windows = slice_billing_window("2026-06-15", 3, tz_name="America/New_York")
    assert windows == [
        ("2026-06-15T04:00:00Z", "2026-06-16T04:00:00Z"),
        ("2026-06-16T04:00:00Z", "2026-06-17T04:00:00Z"),
        ("2026-06-17T04:00:00Z", "2026-06-18T04:00:00Z"),
    ]

    events = [
        {"id": "e1", "occurred_at": "2026-06-15T12:00:00Z"},
        {"id": "e2", "occurred_at": "2026-06-16T18:30:00Z"},
    ]
    bucketed = filter_events_in_windows(events, windows)
    assert [e["id"] for e in bucketed[0]] == ["e1"]
    assert [e["id"] for e in bucketed[1]] == ["e2"]
    assert bucketed[2] == []
