"""Легка внутрішня шина live-подій ELFAR.

Статуси замовлень і повідомлення підтримки змінюються з кількох процесів:
API приймає webhook
SalesDrive, bot виконує дії менеджера/покупця, scheduler страхує CRM read-side.
Оновлювати браузер лише polling-ом означає гарантовану затримку. Redis уже є
частиною production stack, тому використовуємо його як pub/sub без нового ENV.

Подія НЕ є джерелом даних і не містить приватних деталей замовлення. Вона лише
каже клієнту «замовлення N змінилось»; браузер після цього читає канонічний API.
Якщо Redis тимчасово недоступний, бізнес-операція не блокується, а звичайний
fallback polling наздожене стан.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, aclosing
from urllib.parse import quote

from shop.config import settings

log = logging.getLogger(__name__)

CHANNEL = "elfar:orders:realtime:v1"
HEARTBEAT_SECONDS = 15.0
RECONNECT_SECONDS = 30.0

# In-process fallback для локального запуску без Redis. У production основний
# канал Redis, бо API/bot/scheduler живуть у різних контейнерах.
_local_subscribers: set[asyncio.Queue] = set()


def _redis_url() -> str:
    configured = str(getattr(settings, "redis_url", "") or "").strip()
    if configured:
        return configured
    # Production compose уже має REDIS_PASSWORD. Якщо REDIS_URL випадково
    # прибрали зі старого .env, live-sync не повинен мовчки вимикатися.
    password = str(getattr(settings, "redis_password", "") or "").strip()
    if password and not getattr(settings, "serverless", False):
        return f"redis://:{quote(password, safe='')}@redis:6379/0"
    return ""


def _event(kind: str, order_id: int, user_id: int | None, fields) -> dict:
    return {
        "eventId": uuid.uuid4().hex,
        "kind": kind,
        "orderId": int(order_id),
        "userId": int(user_id) if user_id else None,
        "fields": sorted({str(x) for x in (fields or []) if str(x)}),
        "at": time.time(),
    }


async def _publish_local(payload: dict) -> None:
    stale = []
    for queue in tuple(_local_subscribers):
        try:
            if queue.full():
                # Live-події інвалідовують кеш, тому достатньо лишити
                # найсвіжіші. Не дозволяємо повільній вкладці рости без меж.
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(payload)
        except Exception:
            stale.append(queue)
    for queue in stale:
        _local_subscribers.discard(queue)


async def publish_support_changed(thread_id: int, *, direction: str = 'update') -> None:
    """Notify staff windows after a committed support change (no user data in payload)."""
    if not isinstance(thread_id, int) or thread_id <= 0:
        return
    payload = {
        "eventId": uuid.uuid4().hex,
        "kind": "support.changed",
        "threadId": thread_id,
        "direction": direction if direction in ("in", "out", "update") else "update",
        "at": time.time(),
    }
    await _publish_payload(payload)


def emit_support_changed(thread_id: int, *, direction: str = 'update') -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(publish_support_changed(int(thread_id), direction=direction))
    def done(future: asyncio.Task) -> None:
        try:
            future.result()
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("Could not publish support invalidation")
    task.add_done_callback(done)


async def _publish_payload(payload: dict) -> None:
    # Після збою підписник ще може слухати лише локальну чергу, навіть
    # коли Redis вже приймає публікації. Підписки взаємовиключні.
    await _publish_local(payload)
    url = _redis_url()
    if not url:
        return
    try:
        from shop.redis_dns import ensure_resolvable
        import redis.asyncio as redis
        from redis.asyncio.retry import Retry
        from redis.backoff import NoBackoff
        from redis import exceptions

        # Повторюємо лише інвалідацію з тим самим eventId, у межах
        # спільного бюджету для DNS, підключення і надсилання.
        client = redis.from_url(url, encoding="utf-8", decode_responses=True,
                                socket_connect_timeout=0.4, socket_timeout=0.6,
                                retry=Retry(NoBackoff(), 0))
        async with aclosing(client):
            async with asyncio.timeout(1.5):
                for attempt in range(2):
                    try:
                        await ensure_resolvable(url, 0.4)
                        await client.publish(CHANNEL, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
                        return
                    except exceptions.AuthenticationError:
                        raise
                    except (ConnectionError, exceptions.ConnectionError, exceptions.TimeoutError):
                        if attempt:
                            raise
                        await asyncio.sleep(0.05)
    except Exception as exc:
        log.warning(
            "Redis не прийняв live-подію %s: %s", payload["kind"], type(exc).__name__,
            extra={"event": "realtime.publish.failed", "orderId": payload.get("orderId"),
                   "errorType": type(exc).__name__},
        )


async def publish_order_changed(
    order_id: int,
    *,
    user_id: int | None = None,
    fields=(),
    created: bool = False,
) -> None:
    """Best-effort подія після успішного COMMIT замовлення."""
    payload = _event("order.created" if created else "order.changed", order_id, user_id, fields)
    await _publish_payload(payload)


def emit_order_changed(
    order_id: int,
    *,
    user_id: int | None = None,
    fields=(),
    created: bool = False,
) -> None:
    """Не блокує бізнес-транзакцію очікуванням pub/sub."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    task = loop.create_task(
        publish_order_changed(order_id, user_id=user_id, fields=fields, created=created)
    )

    def _done(future: asyncio.Task) -> None:
        try:
            future.result()
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception(
                "Необроблена помилка live-події замовлення %s",
                order_id,
                extra={"event": "realtime.publish.crashed", "orderId": order_id},
            )

    task.add_done_callback(_done)


async def _local_events() -> AsyncIterator[dict | None]:
    queue: asyncio.Queue = asyncio.Queue(maxsize=128)
    _local_subscribers.add(queue)
    try:
        while True:
            try:
                yield await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                yield None
    finally:
        _local_subscribers.discard(queue)


async def subscribe_order_events() -> AsyncIterator[dict | None]:
    """Події замовлень та підтримки; ``None`` — heartbeat.

    Назва функції збережена для старих клієнтів, які читали лише замовлення.
    """
    url = _redis_url()
    while True:
        if url:
            try:
                async with aclosing(_redis_events(url)) as stream:
                    async for item in stream:
                        yield item
            except Exception as exc:
                log.warning(
                    "Redis live-stream недоступний, використовую local fallback: %s",
                    type(exc).__name__, extra={"event": "realtime.subscribe.fallback"},
                )
        reconnect_at = time.monotonic() + RECONNECT_SECONDS
        async with aclosing(_local_events()) as local:
            async for item in local:
                yield item
                if url and time.monotonic() >= reconnect_at:
                    break


async def _redis_events(url: str) -> AsyncIterator[dict | None]:
    async with AsyncExitStack() as stack:
        from shop.redis_dns import ensure_resolvable
        await ensure_resolvable(url, 1.0)
        import redis.asyncio as redis

        client = redis.from_url(
            url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=None,
            health_check_interval=30,
        )
        stack.push_async_callback(client.aclose)
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        stack.push_async_callback(pubsub.aclose)
        await pubsub.subscribe(CHANNEL)
        while True:
            message = await pubsub.get_message(
                ignore_subscribe_messages=True,
                timeout=HEARTBEAT_SECONDS,
            )
            if not message:
                yield None
                continue
            raw = message.get("data")
            if not isinstance(raw, str):
                continue
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and (payload.get("orderId") or payload.get("threadId")):
                yield payload
