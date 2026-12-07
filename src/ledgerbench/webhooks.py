"""Asynchronous signed webhook delivery dispatcher with bounded retries."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections import deque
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
    """Delivers signed billing webhooks concurrently with bounded retry queues."""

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

        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._retry_buffer: deque[dict[str, Any]] = deque(maxlen=max_retry_queue)
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self.dropped_retries = 0

    def _evict_expired_retries(self, now: float) -> None:
        while self._retry_buffer and (now - self._retry_buffer[0]["enqueued_at"]) > self.retry_ttl_seconds:
            self._retry_buffer.popleft()
            self.dropped_retries += 1

    async def deliver(
        self,
        endpoint: WebhookEndpoint,
        delivery: WebhookDelivery,
    ) -> WebhookDelivery:
        """Sign and dispatch a single webhook delivery."""
        timestamp = str(int(time.time()))
        delivery.headers["Content-Type"] = "application/json"
        delivery.headers["X-LedgerBench-Event"] = delivery.event_type
        delivery.headers["X-LedgerBench-Signature"] = sign_webhook_payload(
            endpoint.secret, timestamp, delivery.payload
        )

        async with self._semaphore:
            delivery.attempts += 1
            status_code = await self._transport(endpoint, delivery)
            delivery.last_status_code = status_code

        if 200 <= status_code < 300:
            delivery.status = "delivered"
        elif status_code in RETRYABLE_STATUS_CODES and delivery.attempts <= self.max_retries:
            delivery.status = "retry_scheduled"
            now = time.monotonic()
            self._evict_expired_retries(now)
            if len(self._retry_buffer) >= self.max_retry_queue:
                self.dropped_retries += 1
            self._retry_buffer.append(
                {
                    "enqueued_at": now,
                    "endpoint_id": endpoint.id,
                    "delivery_id": delivery.id,
                    "attempt": delivery.attempts,
                }
            )
        else:
            delivery.status = "failed"

        return delivery

    async def dispatch_batch(
        self,
        endpoint: WebhookEndpoint,
        deliveries: list[WebhookDelivery],
    ) -> list[WebhookDelivery]:
        """Deliver a batch of webhooks under the configured concurrency limit."""
        if not endpoint.active or not deliveries:
            return []

        tasks = [asyncio.create_task(self.deliver(endpoint, item)) for item in deliveries]
        for task in tasks:
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)

        return list(await asyncio.gather(*tasks))

    def pending_retry_count(self) -> int:
        self._evict_expired_retries(time.monotonic())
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
