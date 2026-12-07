"""Domain models for metered billing, double-entry ledger, and webhook delivery."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass(frozen=True, slots=True)
class PriceTier:
    """Graduated usage pricing tier.

    ``up_to`` is the inclusive upper cumulative quantity bound for this tier,
    or ``None`` for the final unbounded tier.
    """

    up_to: int | None
    unit_price_cents: Decimal
    flat_fee_cents: int = 0


@dataclass(frozen=True, slots=True)
class Plan:
    """Subscription plan metadata."""

    id: str
    name: str
    currency: str
    base_fee_cents: int
    tax_rate_bps: int
    billing_interval: str = "monthly"


@dataclass(frozen=True, slots=True)
class Tenant:
    """Billed customer organization."""

    id: str
    name: str
    plan_id: str
    currency: str
    timezone: str = "UTC"
    status: str = "active"
    created_at: str = ""


@dataclass(frozen=True, slots=True)
class UsageEvent:
    """Single metered usage record reported by a product service."""

    id: str
    tenant_id: str
    idempotency_key: str
    metric_code: str
    quantity: int
    occurred_at: str
    region: str = "us-east-1"
    metadata_json: str = "{}"
    ingested_at: str | None = None


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    """Individual line item attached to a finalized or draft invoice."""

    id: str
    invoice_id: str
    tenant_id: str
    metric_code: str
    description: str
    quantity: int
    unit_price_cents: Decimal
    amount_cents: int
    tax_cents: int = 0


@dataclass(frozen=True, slots=True)
class Invoice:
    """Tenant billing statement for a closed period."""

    id: str
    tenant_id: str
    period_start: str
    period_end: str
    currency: str
    status: str
    subtotal_cents: int
    tax_cents: int
    prior_balance_cents: int
    total_cents: int
    checksum: str
    created_at: str


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """Immutable double-entry accounting line."""

    id: int | None
    tenant_id: str
    invoice_id: str | None
    entry_type: str
    account: str
    amount_cents: int
    currency: str
    reference_id: str
    created_at: str


@dataclass(frozen=True, slots=True)
class WebhookEndpoint:
    """Customer-registered destination for billing lifecycle webhooks."""

    id: str
    tenant_id: str
    url: str
    secret: str
    events: tuple[str, ...]
    active: bool = True


@dataclass(slots=True)
class WebhookDelivery:
    """Outbound webhook delivery attempt state."""

    id: str
    endpoint_id: str
    tenant_id: str
    event_type: str
    payload: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)
    status: str = "pending"
    attempts: int = 0
    last_status_code: int | None = None
    created_at: str = ""
