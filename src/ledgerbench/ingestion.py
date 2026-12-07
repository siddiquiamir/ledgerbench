"""Metered usage event ingestion pipeline with v2 idempotent ledger posting."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from ledgerbench.models import UsageEvent


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_event_metadata(event: UsageEvent) -> tuple[str, str]:
    """Validate metadata JSON and return canonical JSON plus payload digest."""
    parsed = json.loads(event.metadata_json or "{}")
    if not isinstance(parsed, dict):
        raise ValueError("Usage event metadata_json must decode to a JSON object")

    normalized_dict = {str(k).strip(): v for k, v in sorted(parsed.items())}
    canonical_meta = json.dumps(normalized_dict, sort_keys=True, separators=(",", ":"))
    digest_input = (
        f"{event.tenant_id}:{event.idempotency_key}:{event.metric_code}:"
        f"{event.quantity}:{event.occurred_at}:{canonical_meta}"
    ).encode("utf-8")
    digest = hashlib.sha256(digest_input).hexdigest()
    normalized_dict["_digest"] = digest[:16]
    return json.dumps(normalized_dict, sort_keys=True, separators=(",", ":")), digest


def _verify_active_tenant(conn: sqlite3.Connection, tenant_id: str) -> str:
    """Confirm the tenant exists and is active, returning its default currency."""
    row = conn.execute(
        """
        SELECT t.status, t.currency, p.billing_interval
        FROM tenants t
        JOIN plans p ON p.id = t.plan_id
        WHERE t.id = ?
        """,
        (tenant_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown tenant_id: {tenant_id}")
    if row["status"] != "active":
        raise ValueError(f"Tenant {tenant_id} is not active (status={row['status']})")
    return str(row["currency"])


def ingest_event(conn: sqlite3.Connection, event: UsageEvent) -> str:
    """Validate and persist a single usage event in a clean transaction."""
    if event.quantity < 0:
        raise ValueError(f"Usage quantity must be non-negative, got {event.quantity}")
    if not event.tenant_id or not event.metric_code:
        raise ValueError("Usage event requires both tenant_id and metric_code")

    json.loads(event.metadata_json or "{}")

    event_id = event.id or f"evt_{uuid.uuid4().hex[:16]}"
    ingested_at = event.ingested_at or _utc_now_iso()

    with conn:
        conn.execute(
            """
            INSERT INTO usage_events (
                id, tenant_id, idempotency_key, metric_code, quantity,
                occurred_at, region, metadata_json, ingested_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                event.tenant_id,
                event.idempotency_key,
                event.metric_code,
                int(event.quantity),
                event.occurred_at,
                event.region,
                event.metadata_json or "{}",
                ingested_at,
            ),
        )

    return event_id


def ingest_event_idempotent(
    conn: sqlite3.Connection,
    event: UsageEvent,
    charge_cents: int = 0,
    currency: str = "USD",
) -> dict[str, Any]:
    """Ingest a metered event idempotently and post optional real-time ledger entries.

    Deduplicates requests by ``(tenant_id, idempotency_key)`` so client retries
    do not re-apply metered charges or credits.
    """
    if event.quantity < 0:
        raise ValueError(f"Usage quantity must be non-negative, got {event.quantity}")
    if not event.tenant_id or not event.metric_code:
        raise ValueError("Usage event requires both tenant_id and metric_code")
    if not event.idempotency_key:
        raise ValueError("Idempotent ingestion requires a non-empty idempotency_key")

    existing = conn.execute(
        """
        SELECT id FROM usage_events
        WHERE tenant_id = ? AND idempotency_key = ?
        """,
        (event.tenant_id, event.idempotency_key),
    ).fetchone()
    if existing is not None:
        return {
            "status": "duplicate",
            "event_id": str(existing["id"]),
            "charge_cents": 0,
        }

    tenant_currency = _verify_active_tenant(conn, event.tenant_id)
    effective_currency = currency or tenant_currency
    normalized_meta, _ = _normalize_event_metadata(event)
    event_id = event.id or f"evt_{uuid.uuid4().hex[:16]}"
    ingested_at = event.ingested_at or _utc_now_iso()

    conn.execute(
        """
        INSERT INTO usage_events (
            id, tenant_id, idempotency_key, metric_code, quantity,
            occurred_at, region, metadata_json, ingested_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            event.tenant_id,
            event.idempotency_key,
            event.metric_code,
            int(event.quantity),
            event.occurred_at,
            event.region,
            normalized_meta,
            ingested_at,
        ),
    )

    if charge_cents != 0:
        abs_amount = abs(int(charge_cents))
        ref_id = f"idem:{event.idempotency_key}"
        if charge_cents > 0:
            entries = [
                (
                    event.tenant_id,
                    None,
                    "debit",
                    "accounts_receivable",
                    abs_amount,
                    effective_currency,
                    ref_id,
                    ingested_at,
                ),
                (
                    event.tenant_id,
                    None,
                    "credit",
                    "usage_revenue",
                    abs_amount,
                    effective_currency,
                    ref_id,
                    ingested_at,
                ),
            ]
        else:
            entries = [
                (
                    event.tenant_id,
                    None,
                    "debit",
                    "usage_revenue",
                    abs_amount,
                    effective_currency,
                    ref_id,
                    ingested_at,
                ),
                (
                    event.tenant_id,
                    None,
                    "credit",
                    "accounts_receivable",
                    abs_amount,
                    effective_currency,
                    ref_id,
                    ingested_at,
                ),
            ]
        conn.executemany(
            """
            INSERT INTO ledger_entries (
                tenant_id, invoice_id, entry_type, account,
                amount_cents, currency, reference_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            entries,
        )

    conn.commit()
    return {
        "status": "inserted",
        "event_id": event_id,
        "charge_cents": int(charge_cents),
    }
