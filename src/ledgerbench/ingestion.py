"""Metered usage event ingestion pipeline."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from ledgerbench.models import UsageEvent


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ingest_event(conn: sqlite3.Connection, event: UsageEvent) -> str:
    """Validate and persist a single usage event in a clean transaction."""
    if event.quantity < 0:
        raise ValueError(f"Usage quantity must be non-negative, got {event.quantity}")
    if not event.tenant_id or not event.metric_code:
        raise ValueError("Usage event requires both tenant_id and metric_code")

    # Verify metadata is well-formed JSON before persisting.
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
