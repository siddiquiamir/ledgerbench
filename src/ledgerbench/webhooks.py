"""Asynchronous signed webhook delivery dispatcher with automatic v2 background retries."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ledgerbench.models import WebhookDelivery, WebhookEndpoint

TransportFn = Callable[[WebhookEndpoint, WebhookDelivery], Awaitable[int]]
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def sign_webhook_payload(secret: str, timestamp: str, payload: dict[str, Any]) -> str:
    """Compute an HMAC-SHA256 webhook signature header value."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    message = f"{timestamp}.".encode("utf-8") + canonical
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


class WebhookDispatcher:
    """Delivers signed billing webhooks asynchronously with background retry replay."""

    def __init__(
        self,
        transport: TransportFn,
        *,
        max_retries: int = 3,
        max_retry_queue: int = 256,
        max_concurrency: int = 16,
        retry_ttl_seconds: float = 300.0,
        base_backoff_seconds: float = 0.01,
    ) -> None:
        self._transport = transport
        self.max_retries = max_retries
        self.max_retry_queue = max_retry_queue
        self.max_concurrency = max_concurrency
        self.retry_ttl_seconds = retry_ttl_seconds
        self.base_backoff_seconds = base_backoff_seconds

        self._retry_buffer: list[dict[str, Any]] = []
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self.delivered_count = 0
        self.failed_count = 0

    def _prepare_signed_headers(
        self,
        endpoint: WebhookEndpoint,
        delivery: WebhookDelivery,
    ) -> None:
        timestamp = str(int(time.time()))
        delivery.headers["Content-Type"] = "application/json"
        delivery.headers["X-LedgerBench-Event"] = delivery.event_type
        delivery.headers["X-LedgerBench-Delivery"] = delivery.id
        delivery.headers["X-LedgerBench-Signature"] = sign_webhook_payload(
            endpoint.secret, timestamp, delivery.payload
        )

    async def _background_retry(
        self,
        endpoint: WebhookEndpoint,
        delivery: WebhookDelivery,
        delay_seconds: float,
    ) -> None:
        """Wait for exponential backoff and replay a failed webhook delivery."""
        await asyncio.sleep(delay_seconds)
        self._prepare_signed_headers(endpoint, delivery)
        delivery.attempts += 1
        status_code = await self._transport(endpoint, delivery)
        delivery.last_status_code = status_code

        if 200 <= status_code < 300:
            delivery.status = "delivered"
            self.delivered_count += 1
        elif status_code in RETRYABLE_STATUS_CODES and delivery.attempts <= self.max_retries:
            self._enqueue_retry(endpoint, delivery)
        else:
            delivery.status = "failed"
            self.failed_count += 1

    def _enqueue_retry(
        self,
        endpoint: WebhookEndpoint,
        delivery: WebhookDelivery,
    ) -> None:
        """Buffer the full delivery snapshot and schedule an async retry task."""
        delivery.status = "retry_scheduled"
        snapshot = {
            "enqueued_at": time.monotonic(),
            "endpoint_id": endpoint.id,
            "delivery_id": delivery.id,
            "attempt": delivery.attempts,
            "status_code": delivery.last_status_code,
            "headers": dict(delivery.headers),
            "payload": copy.deepcopy(delivery.payload),
        }
        self._retry_buffer.append(snapshot)

        backoff = self.base_backoff_seconds * (2 ** max(0, delivery.attempts - 1))
        retry_task = asyncio.create_task(self._background_retry(endpoint, delivery, backoff))
        self._background_tasks.add(retry_task)
        retry_task.add_done_callback(self._background_tasks.discard)

    async def deliver(
        self,
        endpoint: WebhookEndpoint,
        delivery: WebhookDelivery,
    ) -> WebhookDelivery:
        """Sign and dispatch a single webhook delivery."""
        self._prepare_signed_headers(endpoint, delivery)
        delivery.attempts += 1
        status_code = await self._transport(endpoint, delivery)
        delivery.last_status_code = status_code

        if 200 <= status_code < 300:
            delivery.status = "delivered"
            self.delivered_count += 1
        elif status_code in RETRYABLE_STATUS_CODES and delivery.attempts <= self.max_retries:
            self._enqueue_retry(endpoint, delivery)
        else:
            delivery.status = "failed"
            self.failed_count += 1

        return delivery

    async def dispatch_batch(
        self,
        endpoint: WebhookEndpoint,
        deliveries: list[WebhookDelivery],
    ) -> list[WebhookDelivery]:
        """Dispatch a batch of outbound webhooks asynchronously."""
        if not endpoint.active or not deliveries:
            return []

        tasks = [asyncio.create_task(self.deliver(endpoint, item)) for item in deliveries]
        for task in tasks:
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)

        return list(await asyncio.gather(*tasks))

    def delivery_stats(self) -> dict[str, int]:
        """Return delivery counters and retry queue depth."""
        return {
            "delivered": self.delivered_count,
            "failed": self.failed_count,
            "pending_retries": len(self._retry_buffer),
            "active_tasks": self.active_task_count(),
        }

    def pending_retry_count(self) -> int:
        return len(self._retry_buffer)

    def active_task_count(self) -> int:
        return sum(1 for t in self._background_tasks if not t.done())

    async def close(self) -> None:
        """Cancel and drain any pending background webhook tasks."""
        pending = [t for t in list(self._background_tasks) if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._background_tasks.clear()
