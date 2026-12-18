"""Leased queue with durable recipient attempts and conservative retry policy."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
import httpx
from datetime import datetime, timedelta, timezone

from shop.entities import Broadcast
from shop.repo.base import Repository
from shop.repo.factory import open_repo
from shop.telegram import send_broadcast_once

log = logging.getLogger("broadcast")
RATE_PER_SECOND = 25
MAX_RATE_PER_SECOND = 30
CONCURRENCY = 8
LEASE_SECONDS = 120
HEARTBEAT_SECONDS = 10
MAX_ATTEMPTS = 3


async def send_chunk(repo: Repository, broadcast: Broadcast, size: int) -> tuple[int, bool]:
    """Atomically claim before reading the current cursor, even for direct callers."""
    owner = uuid.uuid4().hex
    current = await repo.claim_broadcast(broadcast.id, owner, LEASE_SECONDS)
    if current is None:
        return 0, False
    lost = asyncio.Event()

    async def heartbeat():
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                async with open_repo() as lease_repo:
                    if not await lease_repo.heartbeat_broadcast(current.id, owner, LEASE_SECONDS):
                        lost.set()
                        return
            except Exception:
                lost.set()  # fail closed: no further network requests
                log.exception("Heartbeat розсилки %s не збережено", current.id)
                return

    task = asyncio.create_task(heartbeat())
    pending_at = []
    semaphore = asyncio.Semaphore(CONCURRENCY)
    client = None

    from shop import bots
    # Свіжий реєстр на кожну порцію: бот, доданий чи вимкнений у панелі щойно,
    # має врахуватись уже в цій розсилці, а не через TTL кешу процесу.
    await bots.refresh(force=True)
    bot_of: dict[int, int] = {}

    async def deliver(user_id, tg_id):
        async with semaphore:
            if lost.is_set():
                return
            async with open_repo() as delivery_repo:
                attempt = await delivery_repo.begin_broadcast_delivery(current.id, owner, user_id, tg_id)
            if attempt["action"] == "lost":
                lost.set()
                return
            if attempt["action"] == "wait":
                pending_at.append(attempt["next_attempt_at"])
                return
            if attempt["action"] != "send":
                return
            result = await deliver_via_bots(tg_id, current, client, bot_of.get(user_id))
            status = result.status
            next_at = None
            if status == "retry":
                if attempt["attempts"] >= MAX_ATTEMPTS:
                    status = "failed"
                else:
                    next_at = datetime.now(timezone.utc) + timedelta(seconds=result.retry_after)
            async with open_repo() as delivery_repo:
                saved = await delivery_repo.finish_broadcast_delivery(
                    current.id, owner, user_id, status, result.error, next_at)
            if not saved:
                lost.set()
            elif next_at:
                pending_at.append(next_at)

    try:
        if getattr(current, "shipping_promotion_id", None):
            from dataclasses import replace
            from shop.services.shipping_promotions import message_text
            try:
                from shop.services.broadcast_content import validate_content
                current = replace(current, text=await message_text(repo, current))
                # Terms can change after scheduling, including the length of a photo caption.
                validate_content(current.text, current.photo_url, current.text_format,
                                 current.button_text, current.button_url)
            except ValueError as exc:
                stopped = await repo.release_broadcast(current.id, owner, error=str(exc), failed=True)
                return 0, stopped
        client = httpx.AsyncClient(timeout=httpx.Timeout(15.0), follow_redirects=False,
                                  limits=httpx.Limits(max_connections=CONCURRENCY, max_keepalive_connections=CONCURRENCY))
        from shop.services.shop_settings import get_shop_settings
        shop = await get_shop_settings(repo)
        rate = min(max(int(shop.broadcast_rate_per_second or RATE_PER_SECOND), 1), MAX_RATE_PER_SECOND)
        size = max(1, min(int(size), 1000))
        recipients = await repo.segment_recipients(current.segment or {}, current.cursor_id, size)
        # Боти отримувачів читаємо завжди, а не лише коли реєстр не порожній:
        # якщо реєстр не завантажився (база, ключ шифрування), клієнти
        # додаткових ботів інакше мовчки йшли б основним і отримували
        # «chat not found». Так це видно в журналі.
        bot_of.update(await repo.user_bot_ids([uid for uid, _ in recipients]))
        unknown = {bot_id for bot_id in bot_of.values() if bots.profile_for_id(bot_id) is None}
        if unknown:
            log.warning("Розсилка %s: боти %s не знайдено серед увімкнених — їхнім клієнтам пишемо основним",
                        current.id, sorted(unknown),
                        extra={"event": "broadcast.bot_missing", "broadcastId": current.id,
                               "botIds": sorted(unknown)})
        # End the read transaction before other sessions start short write transactions.
        # Repository reads do not commit; a no-op heartbeat commits and fences ownership.
        if not await repo.heartbeat_broadcast(current.id, owner, LEASE_SECONDS):
            return 0, False
        for start in range(0, len(recipients), rate):
            if lost.is_set():
                return 0, False
            began = time.monotonic()
            # Wait for every task, including after one fails: none may outlive release.
            outcomes = await asyncio.gather(*(deliver(uid, tg) for uid, tg in recipients[start:start + rate]),
                                            return_exceptions=True)
            exceptions = [x for x in outcomes if isinstance(x, BaseException)]
            if exceptions:
                raise exceptions[0]
            await asyncio.sleep(max(0, 1.0 - (time.monotonic() - began)))
        if lost.is_set():
            return 0, False
        if pending_at:
            await repo.release_broadcast(current.id, owner, next_attempt_at=min(pending_at))
            return 0, False  # cursor stays before retry recipients; journal skips terminal results
        finished = len(recipients) < size
        ok = await repo.release_broadcast(current.id, owner,
            cursor_id=recipients[-1][0] if recipients else current.cursor_id, finished=finished)
        if not ok:
            return 0, False
        refreshed = await repo.get_broadcast(current.id)
        broadcast.cursor_id = refreshed.cursor_id
        broadcast.sent_count = refreshed.sent_count
        broadcast.failed_count = refreshed.failed_count
        broadcast.unknown_count = refreshed.unknown_count
        broadcast.status = refreshed.status
        return len(recipients), finished
    except asyncio.CancelledError:
        # Leave lease and in-flight journal intact for restart recovery.
        raise
    except Exception:
        # Unknown in-flight attempts are recovered only AFTER the lease expires.
        # Keeping the lease also prevents a tight scheduler retry loop during outage.
        log.exception("Виконавець розсилки %s зупинився; очікує recovery", current.id)
        try:
            async with open_repo() as error_repo:
                await error_repo.release_broadcast(current.id, owner,
                    error="Збій виконавця; автоматичне відновлення після завершення оренди",
                    next_attempt_at=datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS))
        except Exception:
            log.exception("Не вдалося зберегти стан recovery розсилки %s", current.id)
        return 0, False
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        if client is not None:
            await client.aclose()


def _bot_label(profile) -> str:
    return "основний бот" if profile is None or profile.primary else f"@{profile.name or profile.bot_id}"


async def deliver_via_bots(tg_id: int, broadcast, client, bot_id: int | None):
    """Одна спроба доставки ботом людини; якщо він писати не може — основним.

    Людині пишемо тим ботом, з яким у неї чат (``users.bot_id``). Якщо цей бот
    відповів остаточною відмовою — токен відкликано (401), бота заблоковано
    (403) чи чату немає (400 chat not found) — повідомлення точно не доставлено,
    тож друга спроба основним ботом не створить дубля. Помилка в журналі
    підписана ботом, щоб у панелі було видно, на якому боті збій.
    """
    from shop import bots
    profile = bots.profile_for_id(bot_id) if bot_id is not None else None
    send = lambda token: send_broadcast_once(  # noqa: E731
        tg_id, broadcast.text, broadcast.photo_url, broadcast.button_text, broadcast.button_url,
        text_format=broadcast.text_format, client=client, token=token)
    result = await send(bots.token_for_bot_id(bot_id))
    if profile is None or profile.primary or not result.no_chat:
        return _labelled(result, profile)
    log.info("Розсилка %s: @%s не може написати %s (%s) — пробуємо основним ботом",
             broadcast.id, profile.name or profile.bot_id, tg_id, result.code,
             extra={"event": "broadcast.fallback_primary", "broadcastId": broadcast.id, "botId": profile.bot_id})
    fallback = await send(bots.primary().token)
    if fallback.status == "sent":
        return fallback
    return _labelled(type(fallback)(fallback.status,
        f"{_bot_label(profile)}: {result.error}; основний бот: {fallback.error}",
        fallback.retry_after, fallback.code), None, prefix=False)


def _labelled(result, profile, *, prefix: bool = True):
    if not prefix or not result.error or result.status == "sent":
        return result
    from shop import bots
    if profile is None and not bots.extras():
        return result  # один бот: підпис нічого не додає
    return type(result)(result.status, f"{_bot_label(profile)}: {result.error}"[:500],
                        result.retry_after, result.code)


async def run_to_completion(broadcast_id: int, chunk: int = 100) -> bool:
    """Manual and scheduled jobs share the same durable claim/recovery path."""
    worked = False
    while True:
        async with open_repo() as repo:
            broadcast = await repo.get_broadcast(broadcast_id)
            if not broadcast:
                return worked
            count, finished = await send_chunk(repo, broadcast, chunk)
        worked |= count > 0 or finished
        if finished or count == 0:
            return worked
