"""Unit tests for usage event ingestion."""

from __future__ import annotations

import sqlite3

import pytest

from ledgerbench.ingestion import ingest_event
from ledgerbench.models import UsageEvent


def test_ingest_event_persists_record(empty_db: sqlite3.Connection) -> None:
    event = UsageEvent(
        id="evt_unit_001",
        tenant_id="ten_0001",
        idempotency_key="idem_unit_001",
        metric_code="api.requests",
        quantity=420,
        occurred_at="2026-10-05T12:00:00Z",
        region="us-east-1",
        metadata_json='{"source": "edge-gw"}',
    )

    stored_id = ingest_event(empty_db, event)
    assert stored_id == "evt_unit_001"

    row = empty_db.execute(
        "SELECT tenant_id, metric_code, quantity FROM usage_events WHERE id = ?",
        (stored_id,),
    ).fetchone()
    assert row is not None
    assert row["tenant_id"] == "ten_0001"
    assert row["metric_code"] == "api.requests"
    assert row["quantity"] == 420


def test_ingest_event_rejects_negative_quantity(empty_db: sqlite3.Connection) -> None:
    bad_event = UsageEvent(
        id="evt_bad_001",
        tenant_id="ten_0001",
        idempotency_key="idem_bad_001",
        metric_code="api.requests",
        quantity=-5,
        occurred_at="2026-10-05T12:00:00Z",
    )

    with pytest.raises(ValueError, match="non-negative"):
        ingest_event(empty_db, bad_event)
