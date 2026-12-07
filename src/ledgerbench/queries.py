"""Read queries for tenant ledger statements and invoice search."""

from __future__ import annotations

import sqlite3
from typing import Any, Sequence

from ledgerbench.models import Invoice, LedgerEntry


def _encode_cursor(created_at: str, entry_id: int) -> str:
    return f"{created_at}|{entry_id}"


def _decode_cursor(cursor: str) -> tuple[str, int]:
    if "|" not in cursor:
        raise ValueError(f"Invalid ledger cursor format: {cursor!r}")
    created_at, raw_id = cursor.rsplit("|", 1)
    return created_at, int(raw_id)


def list_ledger_entries(
    conn: sqlite3.Connection,
    tenant_id: str,
    cursor: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Return a paginated slice of ledger entries for a tenant ordered by (created_at, id)."""
    if limit <= 0:
        raise ValueError(f"limit must be positive, got {limit}")

    fetch_limit = limit + 1
    if cursor is None:
        rows = conn.execute(
            """
            SELECT id, tenant_id, invoice_id, entry_type, account,
                   amount_cents, currency, reference_id, created_at
            FROM ledger_entries
            WHERE tenant_id = ?
            ORDER BY created_at ASC, id ASC
            LIMIT ?
            """,
            (tenant_id, fetch_limit),
        ).fetchall()
    else:
        cursor_ts, cursor_id = _decode_cursor(cursor)
        rows = conn.execute(
            """
            SELECT id, tenant_id, invoice_id, entry_type, account,
                   amount_cents, currency, reference_id, created_at
            FROM ledger_entries
            WHERE tenant_id = ?
              AND (created_at > ? OR (created_at = ? AND id > ?))
            ORDER BY created_at ASC, id ASC
            LIMIT ?
            """,
            (tenant_id, cursor_ts, cursor_ts, cursor_id, fetch_limit),
        ).fetchall()

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [
        LedgerEntry(
            id=int(row["id"]),
            tenant_id=str(row["tenant_id"]),
            invoice_id=row["invoice_id"],
            entry_type=str(row["entry_type"]),
            account=str(row["account"]),
            amount_cents=int(row["amount_cents"]),
            currency=str(row["currency"]),
            reference_id=str(row["reference_id"]),
            created_at=str(row["created_at"]),
        )
        for row in page_rows
    ]

    next_cursor: str | None = None
    if has_more and items:
        last = items[-1]
        assert last.id is not None
        next_cursor = _encode_cursor(last.created_at, last.id)

    return {
        "items": items,
        "next_cursor": next_cursor,
    }


def search_invoices(
    conn: sqlite3.Connection,
    tenant_id: str,
    statuses: Sequence[str] | None = None,
) -> list[Invoice]:
    """Search invoices strictly scoped to a single tenant and optional status filter."""
    sql = """
        SELECT id, tenant_id, period_start, period_end, currency, status,
               subtotal_cents, tax_cents, prior_balance_cents, total_cents,
               checksum, created_at
        FROM invoices
        WHERE tenant_id = ?
    """
    params: list[Any] = [tenant_id]

    if statuses:
        status_list = list(statuses)
        placeholders = ", ".join("?" for _ in status_list)
        sql += f" AND status IN ({placeholders})"
        params.extend(status_list)

    sql += " ORDER BY period_start DESC, id ASC"
    rows = conn.execute(sql, params).fetchall()

    return [
        Invoice(
            id=str(row["id"]),
            tenant_id=str(row["tenant_id"]),
            period_start=str(row["period_start"]),
            period_end=str(row["period_end"]),
            currency=str(row["currency"]),
            status=str(row["status"]),
            subtotal_cents=int(row["subtotal_cents"]),
            tax_cents=int(row["tax_cents"]),
            prior_balance_cents=int(row["prior_balance_cents"]),
            total_cents=int(row["total_cents"]),
            checksum=str(row["checksum"]),
            created_at=str(row["created_at"]),
        )
        for row in rows
    ]
