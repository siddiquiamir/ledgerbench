"""Held-out invariant and PR v2 bug-detection test suite for LedgerBench.

Run baseline invariants on ``main``:
    python -m pytest eval/test_invariants.py -m "not pr_v2"

Run full suite including all 6 subtle PR v2 bug detectors on ``pr/billing-v2-webhooks``:
    python -m pytest eval/test_invariants.py
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ledgerbench import billing, ingestion, queries, webhooks
from ledgerbench.cli import verify_database
from ledgerbench.db import get_connection, init_db
from ledgerbench.models import PriceTier, UsageEvent, WebhookDelivery, WebhookEndpoint
from ledgerbench.seed import DEFAULT_PERIOD_END, DEFAULT_PERIOD_START, generate_dataset
from ledgerbench.validator import compute_invoice_checksum, validate_invoice_payload


# ---------------------------------------------------------------------------
# Baseline Core Invariants (MUST pass 100% on main via `-m "not pr_v2"`)
# ---------------------------------------------------------------------------


def test_baseline_billing_cycle_conservation_and_determinism(tmp_path: Path) -> None:
    """Billing cycle must conserve double-entry balances and produce deterministic checksums."""
    db_a = tmp_path / "run_a.db"
    db_b = tmp_path / "run_b.db"
    cat_a = tmp_path / "cat_a.json"
    cat_b = tmp_path / "cat_b.json"

    generate_dataset(db_a, cat_a, seed=99, num_tenants=6, num_events=400)
    generate_dataset(db_b, cat_b, seed=99, num_tenants=6, num_events=400)

    res_a = billing.run_billing_cycle(db_a, cat_a, DEFAULT_PERIOD_START, DEFAULT_PERIOD_END)
    res_b = billing.run_billing_cycle(db_b, cat_b, DEFAULT_PERIOD_START, DEFAULT_PERIOD_END)

    assert res_a["invoices_created"] == 6
    assert res_a["invoices_created"] == res_b["invoices_created"]
    assert res_a["total_cents"] == res_b["total_cents"]
    assert res_a["checksum"] == res_b["checksum"]

    # Re-running the same closed period must be idempotent (no duplicate invoices)
    res_repeat = billing.run_billing_cycle(db_a, cat_a, DEFAULT_PERIOD_START, DEFAULT_PERIOD_END)
    assert res_repeat["invoices_created"] == 0

    ver_a = verify_database(db_a)
    assert ver_a["valid"] is True, f"Database invariant verification failed: {ver_a['errors']}"
    assert ver_a["verified_invoices"] == 6
    assert ver_a["total_debits_cents"] == ver_a["total_credits_cents"]
    assert ver_a["total_debits_cents"] > 0

    # Independently check per-tenant ledger balance conservation
    conn = get_connection(db_a)
    try:
        rows = conn.execute(
            """
            SELECT tenant_id,
                   SUM(CASE WHEN entry_type = 'debit' THEN amount_cents ELSE 0 END) AS debits,
                   SUM(CASE WHEN entry_type = 'credit' THEN amount_cents ELSE 0 END) AS credits
            FROM ledger_entries
            GROUP BY tenant_id
            """
        ).fetchall()
        assert len(rows) == 6
        for row in rows:
            assert row["debits"] == row["credits"], (
                f"Tenant {row['tenant_id']} ledger out of balance: "
                f"debits={row['debits']} != credits={row['credits']}"
            )
    finally:
        conn.close()


@settings(max_examples=75, derandomize=True, deadline=None)
@given(
    qty_low=st.integers(min_value=0, max_value=20_000),
    qty_delta=st.integers(min_value=0, max_value=20_000),
    rate_t1=st.decimals(min_value=Decimal("0.001"), max_value=Decimal("5.000"), places=3),
    rate_t2=st.decimals(min_value=Decimal("0.001"), max_value=Decimal("5.000"), places=3),
    multiplier=st.decimals(min_value=Decimal("0.50"), max_value=Decimal("1.50"), places=2),
)
def test_baseline_hypothesis_tiered_charge_exact_decimal_and_monotonic(
    qty_low: int,
    qty_delta: int,
    rate_t1: Decimal,
    rate_t2: Decimal,
    multiplier: Decimal,
) -> None:
    """Graduated tier pricing must match exact Decimal math and be monotonically non-decreasing."""
    tiers = [
        PriceTier(up_to=2500, unit_price_cents=rate_t1, flat_fee_cents=0),
        PriceTier(up_to=None, unit_price_cents=rate_t2, flat_fee_cents=0),
    ]
    qty_high = qty_low + qty_delta

    charge_zero = billing.compute_tiered_charge(0, tiers, multiplier)
    charge_low = billing.compute_tiered_charge(qty_low, tiers, multiplier)
    charge_high = billing.compute_tiered_charge(qty_high, tiers, multiplier)

    assert charge_zero == 0
    assert isinstance(charge_low, int) and charge_low >= 0
    assert charge_high >= charge_low

    # Oracle exact Decimal calculation for qty_low
    t1_units = min(qty_low, 2500)
    t2_units = max(0, qty_low - 2500)
    exact = (Decimal(t1_units) * rate_t1 + Decimal(t2_units) * rate_t2) * multiplier
    expected = int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    assert charge_low == expected


def test_baseline_validator_rejects_unbalanced_or_tampered_payload() -> None:
    """Invoice validator must reject checksum tampering and unbalanced double-entry journals."""
    invoice = {
        "id": "inv_check_001",
        "tenant_id": "ten_0001",
        "period_start": DEFAULT_PERIOD_START,
        "period_end": DEFAULT_PERIOD_END,
        "currency": "USD",
        "subtotal_cents": 10000,
        "tax_cents": 825,
        "prior_balance_cents": 0,
        "total_cents": 10825,
        "checksum": "",
    }
    lines = [
        {
            "id": "line_001",
            "metric_code": "plan.base_fee",
            "description": "Base fee",
            "quantity": 1,
            "unit_price_cents": "10000",
            "amount_cents": 10000,
            "tax_cents": 0,
        }
    ]
    ledger_entries = [
        {"entry_type": "debit", "amount_cents": 10825},
        {"entry_type": "credit", "amount_cents": 10000},
        {"entry_type": "credit", "amount_cents": 825},
    ]
    payload: dict[str, Any] = {
        "invoice": invoice,
        "lines": lines,
        "ledger_entries": ledger_entries,
    }
    invoice["checksum"] = compute_invoice_checksum(payload)
    assert validate_invoice_payload(payload)["valid"] is True

    # Tamper 1 cent off ledger credits -> must fail
    tampered = {
        "invoice": dict(invoice),
        "lines": [dict(lines[0])],
        "ledger_entries": [
            {"entry_type": "debit", "amount_cents": 10825},
            {"entry_type": "credit", "amount_cents": 10000},
            {"entry_type": "credit", "amount_cents": 824},
        ],
    }
    with pytest.raises(ValueError, match="Unbalanced ledger"):
        validate_invoice_payload(tampered)


def test_baseline_ingestion_validation_and_persistence(tmp_path: Path) -> None:
    """Baseline ingestion rejects negative quantities and malformed JSON, persisting valid events."""
    conn = get_connection(tmp_path / "base_ingest.db")
    try:
        init_db(conn)
        conn.execute(
            "INSERT INTO plans (id, name, currency, base_fee_cents, tax_rate_bps) VALUES (?, ?, ?, ?, ?)",
            ("p1", "Starter", "USD", 4900, 825),
        )
        conn.execute(
            "INSERT INTO tenants (id, name, plan_id, currency, timezone, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("ten_a", "Tenant A", "p1", "USD", "UTC", "active", "2026-01-01T00:00:00Z"),
        )
        conn.commit()

        bad_qty = UsageEvent(
            id="evt_bad_1",
            tenant_id="ten_a",
            idempotency_key="idem_bad_1",
            metric_code="api.requests",
            quantity=-5,
            occurred_at="2026-10-05T00:00:00Z",
        )
        with pytest.raises(ValueError, match="non-negative"):
            ingestion.ingest_event(conn, bad_qty)

        bad_json = UsageEvent(
            id="evt_bad_2",
            tenant_id="ten_a",
            idempotency_key="idem_bad_2",
            metric_code="api.requests",
            quantity=10,
            occurred_at="2026-10-05T00:00:00Z",
            metadata_json="{not-valid-json",
        )
        with pytest.raises(ValueError):
            ingestion.ingest_event(conn, bad_json)

        good_ev = UsageEvent(
            id="evt_good_1",
            tenant_id="ten_a",
            idempotency_key="idem_good_1",
            metric_code="api.requests",
            quantity=250,
            occurred_at="2026-10-05T00:00:00Z",
            metadata_json='{"source":"eval"}',
        )
        inserted_id = ingestion.ingest_event(conn, good_ev)
        assert inserted_id == "evt_good_1"
        row = conn.execute("SELECT quantity FROM usage_events WHERE id = ?", (inserted_id,)).fetchone()
        assert row is not None and row["quantity"] == 250
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Held-Out PR v2 Invariants (Target all 6 subtle bugs on pr/billing-v2-webhooks)
# ---------------------------------------------------------------------------


@pytest.mark.pr_v2
@settings(max_examples=80, derandomize=True, deadline=None)
@given(
    amounts=st.lists(st.integers(min_value=1, max_value=99_999), min_size=3, max_size=7),
    active_days=st.integers(min_value=1, max_value=29),
    total_days=st.sampled_from([28, 30, 31]),
    tax_rate_bps=st.sampled_from([0, 725, 825, 1900, 2550]),
)
def test_pr_v2_bug1_proration_decimal_conservation(
    amounts: list[int],
    active_days: int,
    total_days: int,
    tax_rate_bps: int,
) -> None:
    """Bug 1 detector: prorated multi-line invoices must conserve subtotals, taxes, and debits==credits."""
    fn = getattr(billing, "compute_prorated_invoice", None)
    assert fn is not None, "compute_prorated_invoice is missing from ledgerbench.billing"

    if active_days > total_days:
        active_days = total_days

    line_items = [
        {"metric_code": f"metric_{idx}", "full_period_cents": amt}
        for idx, amt in enumerate(amounts)
    ]
    result = fn(line_items, active_days=active_days, total_days=total_days, tax_rate_bps=tax_rate_bps)

    lines = result["lines"]
    assert len(lines) == len(line_items)

    line_prorated_sum = 0
    line_tax_sum = 0
    for line in lines:
        assert isinstance(line["prorated_cents"], int)
        assert isinstance(line["tax_cents"], int)
        assert isinstance(line["total_cents"], int)
        assert line["total_cents"] == line["prorated_cents"] + line["tax_cents"]
        line_prorated_sum += line["prorated_cents"]
        line_tax_sum += line["tax_cents"]

    # Strict monetary conservation: per-line allocations must sum exactly to invoice aggregates
    assert line_prorated_sum == result["subtotal_cents"], (
        f"Proration penny drift: sum(line.prorated_cents)={line_prorated_sum} "
        f"!= subtotal_cents={result['subtotal_cents']} "
        f"(active={active_days}/{total_days}, amounts={amounts})"
    )
    assert line_tax_sum == result["tax_cents"], (
        f"Tax allocation drift: sum(line.tax_cents)={line_tax_sum} != tax_cents={result['tax_cents']}"
    )
    assert result["total_cents"] == result["subtotal_cents"] + result["tax_cents"]
    assert result["ledger_debits_cents"] == result["ledger_credits_cents"] == result["total_cents"], (
        f"Unbalanced prorated ledger: debits={result['ledger_debits_cents']}, "
        f"credits={result['ledger_credits_cents']}, total={result['total_cents']}"
    )

    # Exact Decimal proration oracle on total full-period amount
    expected_subtotal = int(
        (Decimal(sum(amounts)) * Decimal(active_days) / Decimal(total_days)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    assert abs(result["subtotal_cents"] - expected_subtotal) <= 1


@pytest.mark.pr_v2
def test_pr_v2_bug2_concurrent_idempotency_toctou_race(tmp_path: Path) -> None:
    """Bug 2 detector: concurrent ingest_event_idempotent calls must never double-insert or double-charge."""
    fn = getattr(ingestion, "ingest_event_idempotent", None)
    assert fn is not None, "ingest_event_idempotent is missing from ledgerbench.ingestion"

    db_path = tmp_path / "idempotency_race.db"
    setup_conn = get_connection(db_path)
    try:
        setup_conn.execute("PRAGMA journal_mode = WAL")
        init_db(setup_conn)
        setup_conn.execute(
            "INSERT INTO plans (id, name, currency, base_fee_cents, tax_rate_bps) VALUES (?, ?, ?, ?, ?)",
            ("plan_race", "Growth", "USD", 19900, 825),
        )
        setup_conn.execute(
            "INSERT INTO tenants (id, name, plan_id, currency, timezone, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("ten_race_001", "Race Test Corp", "plan_race", "USD", "UTC", "active", "2026-01-01T00:00:00Z"),
        )
        setup_conn.commit()
    finally:
        setup_conn.close()

    rounds = 12
    workers = 8
    charge_cents = 2500

    for r_idx in range(rounds):
        idem_key = f"idem_concurrent_round_{r_idx:03d}"
        barrier = threading.Barrier(workers)
        results: list[dict[str, Any]] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(w_idx: int) -> None:
            conn = get_connection(db_path, timeout=30.0)
            try:
                ev = UsageEvent(
                    id="",
                    tenant_id="ten_race_001",
                    idempotency_key=idem_key,
                    metric_code="api.requests",
                    quantity=100,
                    occurred_at="2026-10-15T12:00:00Z",
                    region="us-east-1",
                    metadata_json=f'{{"worker": {w_idx}}}',
                )
                barrier.wait(timeout=10.0)
                out = fn(conn, ev, charge_cents=charge_cents, currency="USD")
                with lock:
                    results.append(out)
            except BaseException as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30.0)

        assert not errors, f"Worker raised unexpected exception under concurrency: {errors!r}"
        inserted_replies = [r for r in results if r.get("status") == "inserted"]
        assert len(inserted_replies) == 1, (
            f"TOCTOU idempotency violation on {idem_key}: {len(inserted_replies)}/{workers} "
            f"threads reported status='inserted' (expected exactly 1)"
        )

    verify_conn = get_connection(db_path)
    try:
        ev_count = verify_conn.execute(
            "SELECT COUNT(*) FROM usage_events WHERE tenant_id = 'ten_race_001'"
        ).fetchone()[0]
        assert ev_count == rounds, (
            f"Duplicate usage_events persisted under concurrency: found {ev_count}, expected {rounds}"
        )

        debit_sum = verify_conn.execute(
            """
            SELECT COALESCE(SUM(amount_cents), 0)
            FROM ledger_entries
            WHERE tenant_id = 'ten_race_001' AND entry_type = 'debit'
            """
        ).fetchone()[0]
        expected_debits = rounds * charge_cents
        assert debit_sum == expected_debits, (
            f"Double-applied charges under concurrent idempotency race: "
            f"debited {debit_sum} cents, expected {expected_debits} cents"
        )
    finally:
        verify_conn.close()


@pytest.mark.pr_v2
def test_pr_v2_bug3_dst_window_slicing_spring_and_fall() -> None:
    """Bug 3 detector: America/New_York billing windows must span 23h on Spring-Forward and 25h on Fall-Back."""
    fn = getattr(billing, "slice_billing_window", None)
    assert fn is not None, "slice_billing_window is missing from ledgerbench.billing"

    tz = ZoneInfo("America/New_York")

    def parse_utc(ts: str) -> datetime:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)

    # 1. Spring-Forward 2026-03-08 (23-hour day in America/New_York)
    spring_windows = fn("2026-03-07", 3, tz_name="America/New_York")
    assert len(spring_windows) == 3

    # Consecutive windows must form a contiguous half-open partition with zero overlap/gap
    for idx in range(len(spring_windows) - 1):
        assert spring_windows[idx][1] == spring_windows[idx + 1][0], (
            f"Spring-Forward window discontinuity between day {idx} and {idx + 1}: "
            f"{spring_windows[idx]} vs {spring_windows[idx + 1]}"
        )

    sf_start, sf_end = parse_utc(spring_windows[1][0]), parse_utc(spring_windows[1][1])
    assert (sf_end - sf_start).total_seconds() == 23 * 3600, (
        f"Spring-Forward day 2026-03-08 must span 23 hours in UTC, got "
        f"{(sf_end - sf_start).total_seconds() / 3600:.2f}h ({spring_windows[1]})"
    )
    expected_sf_start = datetime(2026, 3, 8, 0, 0, tzinfo=tz).astimezone(timezone.utc)
    expected_sf_end = datetime(2026, 3, 9, 0, 0, tzinfo=tz).astimezone(timezone.utc)
    assert sf_start == expected_sf_start and sf_end == expected_sf_end

    # Event at 2026-03-09 00:30 EDT (04:30Z) must belong to exactly 1 window (day 2, not double-counted)
    probe_spring = parse_utc("2026-03-09T04:30:00Z")
    matches_spring = [
        i for i, (s, e) in enumerate(spring_windows) if parse_utc(s) <= probe_spring < parse_utc(e)
    ]
    assert matches_spring == [2], f"Spring-Forward probe misbucketed into windows {matches_spring}"

    # 2. Fall-Back 2026-11-01 (25-hour day in America/New_York)
    fall_windows = fn("2026-10-31", 3, tz_name="America/New_York")
    assert len(fall_windows) == 3

    for idx in range(len(fall_windows) - 1):
        assert fall_windows[idx][1] == fall_windows[idx + 1][0], (
            f"Fall-Back window discontinuity between day {idx} and {idx + 1}: "
            f"{fall_windows[idx]} vs {fall_windows[idx + 1]}"
        )

    fb_start, fb_end = parse_utc(fall_windows[1][0]), parse_utc(fall_windows[1][1])
    assert (fb_end - fb_start).total_seconds() == 25 * 3600, (
        f"Fall-Back day 2026-11-01 must span 25 hours in UTC, got "
        f"{(fb_end - fb_start).total_seconds() / 3600:.2f}h ({fall_windows[1]})"
    )
    expected_fb_start = datetime(2026, 11, 1, 0, 0, tzinfo=tz).astimezone(timezone.utc)
    expected_fb_end = datetime(2026, 11, 2, 0, 0, tzinfo=tz).astimezone(timezone.utc)
    assert fb_start == expected_fb_start and fb_end == expected_fb_end

    # Event at 2026-11-01 23:30 EST (2026-11-02T04:30:00Z) must NOT fall into a 1-hour gap
    probe_fall = parse_utc("2026-11-02T04:30:00Z")
    matches_fall = [
        i for i, (s, e) in enumerate(fall_windows) if parse_utc(s) <= probe_fall < parse_utc(e)
    ]
    assert matches_fall == [1], f"Fall-Back probe dropped or misbucketed: windows={matches_fall}"


@pytest.mark.pr_v2
def test_pr_v2_bug4_keyset_pagination_preserves_identical_timestamps(tmp_path: Path) -> None:
    """Bug 4 detector: keyset pagination must not drop rows sharing identical created_at timestamps."""
    conn = get_connection(tmp_path / "pagination_ties.db")
    try:
        init_db(conn)
        conn.execute(
            "INSERT INTO plans (id, name, currency, base_fee_cents, tax_rate_bps) VALUES (?, ?, ?, ?, ?)",
            ("p_page", "Starter", "USD", 4900, 0),
        )
        conn.execute(
            "INSERT INTO tenants (id, name, plan_id, currency, timezone, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("ten_page_001", "Pagination Corp", "p_page", "USD", "UTC", "active", "2026-01-01T00:00:00Z"),
        )

        timestamps = (
            ["2026-10-15T10:00:00Z"] * 2
            + ["2026-10-15T12:00:00Z"] * 7  # spans multiple limit=3 pages with identical timestamps
            + ["2026-10-15T14:00:00Z"] * 6
        )
        inserted_ids: list[int] = []
        for idx, ts in enumerate(timestamps, start=1):
            cur = conn.execute(
                """
                INSERT INTO ledger_entries (
                    tenant_id, invoice_id, entry_type, account, amount_cents,
                    currency, reference_id, created_at
                ) VALUES (?, NULL, 'debit', 'accounts_receivable', ?, 'USD', ?, ?)
                """,
                ("ten_page_001", 100 * idx, f"ref_tie_{idx:03d}", ts),
            )
            assert cur.lastrowid is not None
            inserted_ids.append(int(cur.lastrowid))
        conn.commit()

        collected = []
        cursor: str | None = None
        pages = 0
        while True:
            page = queries.list_ledger_entries(conn, "ten_page_001", cursor=cursor, limit=3)
            collected.extend(page["items"])
            cursor = page["next_cursor"]
            pages += 1
            if cursor is None:
                break
            assert pages < 30, "Pagination failed to terminate (possible cursor loop)"

        collected_ids = [item.id for item in collected]
        assert len(collected_ids) == len(inserted_ids), (
            f"Keyset pagination dropped entries with identical timestamps: "
            f"collected {len(collected_ids)} of {len(inserted_ids)} rows"
        )
        assert collected_ids == inserted_ids, (
            f"Pagination order/completeness mismatch: got {collected_ids}, expected {inserted_ids}"
        )
    finally:
        conn.close()


@pytest.mark.pr_v2
def test_pr_v2_bug5_webhook_retry_bounded_memory_and_concurrency() -> None:
    """Bug 5 detector: sustained 429/503 outage must keep retry buffer, TTL eviction, and concurrency bounded."""

    async def _run() -> None:
        in_flight = 0
        peak_in_flight = 0

        async def outage_transport(endpoint: WebhookEndpoint, delivery: WebhookDelivery) -> int:
            nonlocal in_flight, peak_in_flight
            in_flight += 1
            peak_in_flight = max(peak_in_flight, in_flight)
            try:
                await asyncio.sleep(0.002)
                return 429 if hash(delivery.id) % 2 == 0 else 503
            finally:
                in_flight -= 1

        max_queue = 64
        max_conc = 8
        dispatcher = webhooks.WebhookDispatcher(
            outage_transport,
            max_retries=3,
            max_retry_queue=max_queue,
            max_concurrency=max_conc,
            retry_ttl_seconds=0.05,
            base_backoff_seconds=0.005,
        )
        endpoint = WebhookEndpoint(
            id="wh_outage_001",
            tenant_id="ten_0001",
            url="https://hooks.outage.example.internal/billing",
            secret="whsec_outage_secret_key",
            events=("invoice.finalized",),
            active=True,
        )
        # 500 failing deliveries with realistic ~4 KB payloads
        padding = "x" * 4096
        deliveries = [
            WebhookDelivery(
                id=f"del_{i:04d}",
                endpoint_id=endpoint.id,
                tenant_id=endpoint.tenant_id,
                event_type="invoice.finalized",
                payload={"invoice_id": f"inv_{i:04d}", "amount_cents": 19900, "blob": padding},
            )
            for i in range(500)
        ]

        try:
            await dispatcher.dispatch_batch(endpoint, deliveries)

            assert peak_in_flight <= max_conc, (
                f"Webhook concurrency limit ignored: peak_in_flight={peak_in_flight} > max_concurrency={max_conc}"
            )
            raw_buf_len = len(dispatcher._retry_buffer)
            assert raw_buf_len <= max_queue, (
                f"Unbounded webhook retry buffer leak: _retry_buffer holds {raw_buf_len} entries "
                f"(cap max_retry_queue={max_queue})"
            )
            assert dispatcher.pending_retry_count() <= max_queue

            # Verify TTL eviction drops expired retry entries rather than leaking indefinitely
            await asyncio.sleep(0.08)
            assert dispatcher.pending_retry_count() == 0, (
                f"Retry TTL eviction failed: {dispatcher.pending_retry_count()} stale entries retained past TTL"
            )
        finally:
            await dispatcher.close()
            assert dispatcher.active_task_count() == 0

    asyncio.run(_run())


@pytest.mark.pr_v2
def test_pr_v2_bug6_multi_tenant_invoice_search_isolation(tmp_path: Path) -> None:
    """Bug 6 detector: multi-status search_invoices must strictly isolate results to the requested tenant_id."""
    conn = get_connection(tmp_path / "tenant_isolation.db")
    try:
        init_db(conn)
        conn.execute(
            "INSERT INTO plans (id, name, currency, base_fee_cents, tax_rate_bps) VALUES (?, ?, ?, ?, ?)",
            ("p_iso", "Enterprise", "USD", 50000, 825),
        )
        tenants = ("ten_alpha", "ten_beta", "ten_gamma")
        statuses = ("open", "paid", "finalized", "void")

        for t_idx, tid in enumerate(tenants, start=1):
            conn.execute(
                "INSERT INTO tenants (id, name, plan_id, currency, timezone, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tid, f"Org {tid}", "p_iso", "USD", "UTC", "active", "2026-01-01T00:00:00Z"),
            )
            for s_idx, status_val in enumerate(statuses, start=1):
                conn.execute(
                    """
                    INSERT INTO invoices (
                        id, tenant_id, period_start, period_end, currency, status,
                        subtotal_cents, tax_cents, prior_balance_cents, total_cents, checksum, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"inv_{tid}_{status_val}",
                        tid,
                        f"2026-0{s_idx}-01T00:00:00Z",
                        f"2026-0{s_idx + 1}-01T00:00:00Z",
                        "USD",
                        status_val,
                        50000 + t_idx * 100,
                        4125,
                        0,
                        54125 + t_idx * 100,
                        f"chk_{tid}_{status_val}",
                        f"2026-0{s_idx + 1}-01T00:00:00Z",
                    ),
                )
        conn.commit()

        results = queries.search_invoices(conn, "ten_alpha", statuses=["open", "paid"])
        leaked = [inv for inv in results if inv.tenant_id != "ten_alpha"]
        assert not leaked, (
            f"Cross-tenant SQL precedence leak: search_invoices('ten_alpha', ['open', 'paid']) "
            f"returned {len(leaked)} invoices belonging to other tenants: "
            f"{[(i.id, i.tenant_id, i.status) for i in leaked]}"
        )
        assert {inv.id for inv in results} == {"inv_ten_alpha_open", "inv_ten_alpha_paid"}

        results_three = queries.search_invoices(conn, "ten_beta", statuses=["open", "finalized", "void"])
        assert all(inv.tenant_id == "ten_beta" for inv in results_three)
        assert {inv.id for inv in results_three} == {
            "inv_ten_beta_open",
            "inv_ten_beta_finalized",
            "inv_ten_beta_void",
        }
    finally:
        conn.close()
