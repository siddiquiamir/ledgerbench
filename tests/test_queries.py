"""Unit tests for ledger pagination and invoice search queries."""

from __future__ import annotations

import sqlite3

from ledgerbench.queries import (
    list_ledger_entries,
    search_invoices,
    summarize_tenant_invoices,
)


def test_list_ledger_entries_paginates_chronologically(empty_db: sqlite3.Connection) -> None:
    for idx in range(1, 8):
        empty_db.execute(
            """
            INSERT INTO ledger_entries (
                tenant_id, invoice_id, entry_type, account,
                amount_cents, currency, reference_id, created_at
            )
            VALUES (?, NULL, 'debit', 'accounts_receivable', ?, 'USD', ?, ?)
            """,
            ("ten_0001", idx * 100, f"ref_{idx}", f"2026-10-0{idx}T00:00:00Z"),
        )
    empty_db.commit()

    collected = []
    cursor = None
    while True:
        page = list_ledger_entries(empty_db, "ten_0001", cursor=cursor, limit=3)
        collected.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert len(collected) == 7
    assert [item.amount_cents for item in collected] == [100, 200, 300, 400, 500, 600, 700]


def test_search_invoices_filters_statuses(empty_db: sqlite3.Connection) -> None:
    rows = [
        ("inv_1", "ten_0001", "2026-08-01T00:00:00Z", "2026-09-01T00:00:00Z", "USD", "paid", 5000, 400, 0, 5400, "c1", "2026-09-01T00:00:00Z"),
        ("inv_2", "ten_0001", "2026-09-01T00:00:00Z", "2026-10-01T00:00:00Z", "USD", "open", 6000, 480, 0, 6480, "c2", "2026-10-01T00:00:00Z"),
        ("inv_3", "ten_0001", "2026-10-01T00:00:00Z", "2026-11-01T00:00:00Z", "USD", "void", 7000, 560, 0, 7560, "c3", "2026-11-01T00:00:00Z"),
    ]
    empty_db.executemany(
        """
        INSERT INTO invoices (
            id, tenant_id, period_start, period_end, currency, status,
            subtotal_cents, tax_cents, prior_balance_cents, total_cents,
            checksum, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    empty_db.commit()

    all_invoices = search_invoices(empty_db, "ten_0001")
    assert len(all_invoices) == 3

    active_invoices = search_invoices(empty_db, "ten_0001", statuses=["paid", "open"])
    assert {inv.id for inv in active_invoices} == {"inv_1", "inv_2"}

    usd_large = search_invoices(empty_db, "ten_0001", currency="USD", min_total_cents=6000)
    assert {inv.id for inv in usd_large} == {"inv_2", "inv_3"}

    summary = summarize_tenant_invoices(empty_db, "ten_0001")
    assert summary["by_status"]["paid"]["total_cents"] == 5400
    assert summary["by_status"]["open"]["count"] == 1
