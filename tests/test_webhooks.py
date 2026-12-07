"""Unit tests for outbound webhook signing and dispatch."""

from __future__ import annotations

import asyncio

from ledgerbench.models import WebhookDelivery, WebhookEndpoint
from ledgerbench.webhooks import WebhookDispatcher, sign_webhook_payload


def test_webhook_signature_is_deterministic() -> None:
    sig_a = sign_webhook_payload("whsec_abc", "1760000000", {"invoice_id": "inv_1", "total": 5400})
    sig_b = sign_webhook_payload("whsec_abc", "1760000000", {"total": 5400, "invoice_id": "inv_1"})
    assert sig_a == sig_b
    assert sig_a.startswith("t=1760000000,v1=")


def test_dispatch_batch_handles_success_and_retryable_status() -> None:
    endpoint = WebhookEndpoint(
        id="wh_0001",
        tenant_id="ten_0001",
        url="https://hooks.example.internal/billing",
        secret="whsec_test_secret",
        events=("invoice.finalized",),
    )

    async def fake_transport(_ep: WebhookEndpoint, delivery: WebhookDelivery) -> int:
        if delivery.id == "del_ok":
            return 200
        return 503

    async def _run() -> None:
        dispatcher = WebhookDispatcher(fake_transport, max_retries=3, max_retry_queue=16)
        deliveries = [
            WebhookDelivery(
                id="del_ok",
                endpoint_id=endpoint.id,
                tenant_id=endpoint.tenant_id,
                event_type="invoice.finalized",
                payload={"invoice_id": "inv_1"},
            ),
            WebhookDelivery(
                id="del_retry",
                endpoint_id=endpoint.id,
                tenant_id=endpoint.tenant_id,
                event_type="invoice.finalized",
                payload={"invoice_id": "inv_2"},
            ),
        ]
        results = await dispatcher.dispatch_batch(endpoint, deliveries)
        assert results[0].status == "delivered"
        assert results[0].headers["X-LedgerBench-Signature"].startswith("t=")
        assert results[1].status == "retry_scheduled"
        assert dispatcher.pending_retry_count() == 1
        await dispatcher.close()

    asyncio.run(_run())
