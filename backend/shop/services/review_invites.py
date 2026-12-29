"""Запрошення залишити відгук: одне повідомлення в Telegram після отриманого замовлення.

Вхід у кабінет сайту — через Google, тож покупець із бота не побачив би там
свого замовлення. Тому кнопка веде на /review з особистим ключем: він відкриває
форму лише для товарів цього замовлення. Ключ стоїть після #, тобто не
потрапляє в журнали сервера; у базі зберігається тільки його відбиток.

Вимкнено, доки власник не ввімкне в панелі. За оцінку нічого не обіцяємо,
а на сайті відгук зʼявляється лише після перевірки.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError

from shop import models as m
from shop.services import storefront_growth as growth
from shop.services.stock_alerts import _telegram_chat

log = logging.getLogger(__name__)

# Покупцеві потрібен час спробувати товар, а давні замовлення не чіпаємо.
WAIT = timedelta(days=3)
WINDOW = timedelta(days=10)
# Хто купує щотижня, не отримує прохання щотижня.
PER_CUSTOMER = timedelta(days=30)
LINK_LIFETIME = timedelta(days=60)
# Години за часовою зоною магазину: [10:00, 20:00).
HOURS = (10, 20)
BATCH = 20

TEXT = ("⭐️ <b>Як вам покупка?</b>\n\n"
        "Оцініть товари із замовлення №{order_id}: ваш відгук допоможе іншим покупцям із вибором. "
        "На сайті він зʼявиться після перевірки.\n\n"
        "Про це замовлення більше не нагадуватимемо.")
BUTTON = "Залишити відгук"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def send_due(repo, *, send=None, now: datetime | None = None) -> dict:
    """Один прохід планувальника. ``send(tg_id, text, url, bot_id)`` -> bool — для тестів."""
    from shop.services.shop_settings import get_shop_settings
    session = repo.s
    now = now or datetime.now(timezone.utc)
    totals = {"orders": 0, "sent": 0}
    shop = await get_shop_settings(repo)
    if not shop.review_invites_enabled or not shop.site_origin:
        return totals
    if not HOURS[0] <= now.astimezone(shop.tz).hour < HOURS[1]:
        return totals
    # business_state_at — час отримання лише для продажу: у замовлення з CRM, яке ще «в роботі»,
    # це мить першої синхронізації, а після повернення чи відмови просити про відгук не можна.
    received_at = func.coalesce(case((m.Order.business_state == "sale", m.Order.business_state_at)), m.Order.completed_at)
    rows = (await session.execute(
        select(m.Order.id, m.Order.user_id)
        .where(growth.reviewable_clause(), m.Order.business_state != "refusal", received_at <= now - WAIT, received_at > now - WINDOW,
               ~select(m.ReviewInvite.id).where(m.ReviewInvite.order_id == m.Order.id).exists())
        .order_by(received_at, m.Order.id).limit(BATCH))).all()
    for order_id, user_id in rows:
        items = await growth.pending_for(session, [user_id], order_id=order_id, now=now)
        chat = await _telegram_chat(session, user_id) if items else None
        if chat and await session.scalar(select(m.ReviewInvite.id).where(
                m.ReviewInvite.tg_id == chat[0], m.ReviewInvite.created_at > now - PER_CUSTOMER).limit(1)):
            chat = None
        # Рядок — до відправки: збій мережі чи другий планувальник не дадуть повторного
        # повідомлення. Кому писати нікуди, теж закриваємо, щоб не перебирати щоразу.
        token = secrets.token_urlsafe(24)
        session.add(m.ReviewInvite(order_id=order_id, tg_id=chat[0] if chat else None,
                                   token_hash=_digest(token), created_at=now))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            continue
        totals["orders"] += 1
        if not chat:
            continue
        try:
            ok = bool(await (send or _send)(chat[0], TEXT.format(order_id=order_id),
                                            f"{shop.site_origin}/review#{token}", chat[1]))
        except Exception:
            ok = False
            log.warning("review_invite.failed", exc_info=True,
                        extra={"event": "review_invite.failed", "orderId": order_id})
        if ok:
            totals["sent"] += 1
            invite = await session.scalar(select(m.ReviewInvite).where(m.ReviewInvite.order_id == order_id))
            invite.delivered = True
            await session.commit()
    if totals["orders"]:
        log.info("review_invite.pass", extra={"event": "review_invite.pass", **totals})
    return totals


async def _send(tg_id: int, text: str, url: str, bot_id: int | None) -> bool:
    from shop import bots
    from shop.telegram import send_broadcast_message
    await bots.refresh()
    profile = bots.profile_for_id(bot_id) if bot_id is not None else None
    ok, _ = await send_broadcast_message(tg_id, text, None, BUTTON, url,
                                         token=getattr(profile or bots.primary(), "token", None))
    return ok


async def order_for(session, token: str, *, now: datetime | None = None):
    """Замовлення за ключем із посилання або None, якщо ключ невідомий чи застарів."""
    now = now or datetime.now(timezone.utc)
    return await session.scalar(
        select(m.Order).join(m.ReviewInvite, m.ReviewInvite.order_id == m.Order.id)
        .where(m.ReviewInvite.token_hash == _digest(token), m.ReviewInvite.created_at > now - LINK_LIFETIME))
