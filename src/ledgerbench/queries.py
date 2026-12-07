"""Read queries for tenant ledger statements, keyset pagination, and invoice search."""

from __future__ import annotations

import sqlite3
from typing import Any, Sequence

from ledgerbench.models import Invoice, LedgerEntry


def _build_invoice_filter_clauses(
    tenant_id: str,
    statuses: Sequence[str] | None = None,
    currency: str | None = None,
    min_total_cents: int | None = None,
) -> tuple[str, list[Any]]:
    """Assemble parameterized WHERE predicates for invoice search queries."""
    clauses = ["tenant_id = ?"]
    params: list[Any] = [tenant_id]

    if statuses:
        status_list = [str(s) for s in statuses]
        status_expr = " OR ".join("status = ?" for _ in status_list)
        clauses.append(status_expr)
        params.extend(status_list)

    if currency is not None:
        clauses.append("currency = ?")
        params.append(currency)

    if min_total_cents is not None:
        clauses.append("total_cents >= ?")
        params.append(int(min_total_cents))

    return " AND ".join(clauses), params


def list_ledger_entries(
    conn: sqlite3.Connection,
    tenant_id: str,
    cursor: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Return a keyset-paginated slice of ledger entries ordered chronologically."""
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
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (tenant_id, fetch_limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, tenant_id, invoice_id, entry_type, account,
                   amount_cents, currency, reference_id, created_at
            FROM ledger_entries
            WHERE tenant_id = ?
              AND created_at > ?
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (tenant_id, cursor, fetch_limit),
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

    next_cursor = items[-1].created_at if (has_more and items) else None
    return {
        "items": items,
        "next_cursor": next_cursor,
    }


def search_invoices(
    conn: sqlite3.Connection,
    tenant_id: str,
    statuses: Sequence[str] | None = None,
    *,
    currency: str | None = None,
    min_total_cents: int | None = None,
) -> list[Invoice]:
    """Search invoices for a tenant with optional status, currency, and amount filters."""
    where_sql, params = _build_invoice_filter_clauses(
        tenant_id=tenant_id,
        statuses=statuses,
        currency=currency,
        min_total_cents=min_total_cents,
    )
    sql = f"""
        SELECT id, tenant_id, period_start, period_end, currency, status,
               subtotal_cents, tax_cents, prior_balance_cents, total_cents,
               checksum, created_at
        FROM invoices
        WHERE {where_sql}
        ORDER BY period_start DESC, id ASC
    """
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


def summarize_tenant_invoices(
    conn: sqlite3.Connection,
    tenant_id: str,
) -> dict[str, Any]:
    """Aggregate invoice counts and totals grouped by status for a tenant."""
    rows = conn.execute(
        """
        SELECT status, COUNT(*) AS invoice_count, COALESCE(SUM(total_cents), 0) AS total_cents
        FROM invoices
        WHERE tenant_id = ?
        GROUP BY status
        ORDER BY status ASC
        """,
        (tenant_id,),
    ).fetchall()
    return {
        "tenant_id": tenant_id,
        "by_status": {
            str(r["status"]): {
                "count": int(r["invoice_count"]),
                "total_cents": int(r["total_cents"]),
            }
            for r in rows
        },
    }
