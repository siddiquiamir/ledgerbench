"""Shared pytest fixtures for LedgerBench unit tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ledgerbench.db import get_connection, init_db
from ledgerbench.seed import generate_dataset


@pytest.fixture()
def empty_db(tmp_path: Path):
    db_path = tmp_path / "test_empty.db"
    conn = get_connection(db_path)
    init_db(conn)
    conn.execute(
        """
        INSERT INTO plans (id, name, currency, base_fee_cents, tax_rate_bps, billing_interval)
        VALUES ('starter_usd', 'Starter', 'USD', 4900, 825, 'monthly')
        """
    )
    conn.execute(
        """
        INSERT INTO tenants (id, name, plan_id, currency, timezone, status, created_at)
        VALUES ('ten_0001', 'Alpha Corp', 'starter_usd', 'USD', 'UTC', 'active', '2026-01-01T00:00:00Z')
        """
    )
    conn.commit()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture()
def small_seeded_env(tmp_path: Path) -> dict[str, Any]:
    db_path = tmp_path / "small.db"
    catalog_path = tmp_path / "catalog.json"
    return generate_dataset(
        db_path=db_path,
        catalog_path=catalog_path,
        seed=7,
        num_tenants=4,
        num_events=80,
    )
