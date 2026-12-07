"""Unit tests for usage event ingestion."""

from __future__ import annotations

import sqlite3

import pytest

from ledgerbench.ingestion import ingest_event, ingest_event_idempotent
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


def test_ingest_event_idempotent_deduplicates_sequential_retries(empty_db: sqlite3.Connection) -> None:
    first_event = UsageEvent(
        id="",
        tenant_id="ten_0001",
        idempotency_key="idem_seq_retry_001",
        metric_code="compute.vcpu_sec",
        quantity=300,
        occurred_at="2026-10-08T15:00:00Z",
        region="us-east-1",
        metadata_json='{"source": "worker-1"}',
    )
    retry_event = UsageEvent(
        id="",
        tenant_id="ten_0001",
        idempotency_key="idem_seq_retry_001",
        metric_code="compute.vcpu_sec",
        quantity=300,
        occurred_at="2026-10-08T15:00:00Z",
        region="us-east-1",
        metadata_json='{"source": "worker-1"}',
    )

    first = ingest_event_idempotent(empty_db, first_event, charge_cents=1250, currency="USD")
    second = ingest_event_idempotent(empty_db, retry_event, charge_cents=1250, currency="USD")

    assert first["status"] == "inserted"
    assert first["charge_cents"] == 1250
    assert second["status"] == "duplicate"
    assert second["event_id"] == first["event_id"]
    assert second["charge_cents"] == 0

    debit_total = empty_db.execute(
        "SELECT SUM(amount_cents) FROM ledger_entries WHERE tenant_id = 'ten_0001' AND entry_type = 'debit'"
    ).fetchone()[0]
    assert debit_total == 1250
