"""«Повідомити, коли зʼявиться» — підписка на надходження товару.

Сайт показує всі опубліковані позиції, зокрема з нульовим залишком: так
сторінка товару лишається в пошуку, а покупець не губить його. Замість
неактивної кнопки «Немає» він лишає запит. Коли залишок знову > 0
(вручну в панелі, імпортом чи з CRM — байдуже), планувальник:

* пише покупцю в Telegram, якщо його профіль сайту привʼязаний до Telegram;
* створює одну подію в центрі сповіщень панелі на товар — зі списком
  телефонів тих, кому менеджер має передзвонити або написати.

Опитування залишків, а не гачок у кожному місці зміни stock: залишок
змінюють панель, імпорт, SalesDrive і скасування замовлень, і пропустити
одне з цих місць було б легко.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from html import escape

from sqlalchemy import func, select, update

from shop import models as m

log = logging.getLogger(__name__)

# Один покупець не може «заспамити» базу підписками.
MAX_PENDING_PER_USER = 30
# Скільки товарів обробляє один тік планувальника.
BATCH_PRODUCTS = 20
# Запит, що чекає понад рік, уже нікому не потрібен.
EXPIRE_AFTER = timedelta(days=365)


class StockAlertError(ValueError):
    """Порушення правила, яке треба показати покупцеві."""


def normalize_phone(value: str | None) -> str | None:
    """Український номер у вигляді +380XXXXXXXXX або None, якщо номера немає."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not digits:
        return None
    if digits.startswith("380") and len(digits) == 12:
        body = digits[3:]
    elif digits.startswith("80") and len(digits) == 11:
        body = digits[2:]
    elif digits.startswith("0") and len(digits) == 10:
        body = digits[1:]
    elif len(digits) == 9:
        body = digits
    else:
        raise StockAlertError("Вкажіть український номер у форматі 0XX XXX XX XX")
    return "+380" + body


async def subscribe(session, *, product, user_id: int | None, phone: str | None,
                    telegram: bool, source: str = "site") -> dict:
    """Створює запит або повертає вже наявний (повторне натискання — не помилка)."""
    if int(product.stock or 0) > 0:
        raise StockAlertError("Товар уже є в наявності — його можна додати в кошик")
    phone = normalize_phone(phone)
    if not phone and not telegram:
        raise StockAlertError("Вкажіть телефон, щоб ми повідомили про надходження")
    pending = (m.StockAlert.notified_at.is_(None))
    existing = None
    if user_id is not None:
        existing = await session.scalar(select(m.StockAlert).where(
            pending, m.StockAlert.product_id == product.id, m.StockAlert.user_id == user_id))
        count = await session.scalar(select(func.count(m.StockAlert.id)).where(
            pending, m.StockAlert.user_id == user_id)) or 0
        if not existing and count >= MAX_PENDING_PER_USER:
            raise StockAlertError(f"Можна чекати не більше {MAX_PENDING_PER_USER} товарів одночасно")
    if existing:
        if phone and existing.contact_phone != phone:
            existing.contact_phone = phone
            await session.commit()
        return {"product_id": product.id, "created": False, "telegram": telegram, "phone": existing.contact_phone}
    session.add(m.StockAlert(product_id=product.id, user_id=user_id, contact_phone=phone, source=source[:16]))
    await session.commit()
    log.info("stock_alert.created", extra={"event": "stock_alert.created", "productId": product.id})
    return {"product_id": product.id, "created": True, "telegram": telegram, "phone": phone}


async def pending_for(session, user_ids: list[int]) -> list[int]:
    if not user_ids:
        return []
    rows = await session.scalars(select(m.StockAlert.product_id).where(
        m.StockAlert.notified_at.is_(None), m.StockAlert.user_id.in_(user_ids)).distinct())
    return sorted(rows)


async def cancel(session, *, product_id: int, user_ids: list[int]) -> int:
    if not user_ids:
        return 0
    result = await session.execute(m.StockAlert.__table__.delete().where(
        m.StockAlert.notified_at.is_(None), m.StockAlert.product_id == product_id,
        m.StockAlert.user_id.in_(user_ids)))
    await session.commit()
    return int(result.rowcount or 0)


async def _telegram_chat(session, user_id: int | None) -> tuple[int, int | None] | None:
    """(tg_id, bot_id) покупця, якому можна написати, або None."""
    if user_id is None:
        return None
    user = await session.get(m.User, user_id)
    if user and user.tg_id and user.tg_id > 0 and user.bot_reachable:
        return user.tg_id, user.bot_id
    account = await session.scalar(select(m.WebsiteAccount).where(m.WebsiteAccount.user_id == user_id))
    if account is None:
        owner = await session.scalar(select(m.WebsiteAccountUser).where(m.WebsiteAccountUser.user_id == user_id))
        account = await session.get(m.WebsiteAccount, owner.account_id) if owner else None
    if account and account.linked_telegram_user_id:
        linked = await session.get(m.User, account.linked_telegram_user_id)
        if linked and linked.tg_id and linked.tg_id > 0 and linked.bot_reachable:
            return linked.tg_id, linked.bot_id
    return None


def _message(product, url: str) -> str:
    price = f"{product.price:.2f}".rstrip("0").rstrip(".") if product.price is not None else ""
    lines = ["🔔 <b>Товар знову в наявності</b>", "", f"<b>{escape(product.name)}</b>"]
    if price:
        lines.append(f"Ціна: {escape(price)} грн")
    if url:
        lines += ["", f'<a href="{escape(url)}">Відкрити на сайті</a>']
    lines += ["", "Кількість обмежена — встигніть оформити замовлення."]
    return "\n".join(lines)


async def notify_restocked(repo, *, send=None, now: datetime | None = None) -> dict:
    """Один прохід: закриває запити на товари, що зʼявились, і сповіщає.

    ``send(tg_id, text, bot_id)`` -> bool — для тестів; за замовчуванням
    Bot API через бот покупця.
    """
    from shop.services import panel_notifications, seo
    from shop.services.shop_settings import get_shop_settings
    session = repo.s
    now = now or datetime.now(timezone.utc)
    # Прострочені запити просто закриваємо, без повідомлень.
    await session.execute(update(m.StockAlert).where(
        m.StockAlert.notified_at.is_(None), m.StockAlert.created_at < now - EXPIRE_AFTER).values(notified_at=now))
    product_ids = list(await session.scalars(
        select(m.StockAlert.product_id).join(m.Product, m.Product.id == m.StockAlert.product_id)
        .where(m.StockAlert.notified_at.is_(None), m.Product.stock > 0, m.Product.is_active.is_(True))
        .distinct().limit(BATCH_PRODUCTS)))
    await session.commit()
    if not product_ids:
        return {"products": 0, "alerts": 0, "telegram": 0, "phones": 0}
    if send is None:
        send = _send_telegram
    ctx = seo.Context(await get_shop_settings(repo))
    totals = {"products": 0, "alerts": 0, "telegram": 0, "phones": 0}
    for product_id in product_ids:
        product = await repo.get_product(product_id)
        if not product:
            continue
        # Закриваємо запити до відправки: збій мережі не має призвести до
        # повторних повідомлень на кожному тіку. Ціна — одне можливо втрачене.
        alerts = list(await session.scalars(select(m.StockAlert).where(
            m.StockAlert.notified_at.is_(None), m.StockAlert.product_id == product_id).with_for_update()))
        if not alerts:
            continue
        for alert in alerts:
            alert.notified_at = now
        await session.commit()
        url = ctx.url(seo.product_path(product)) if ctx.origin else ""
        text = _message(product, url)
        call_back: list[str] = []
        reached: set[int] = set()
        for alert in alerts:
            chat = await _telegram_chat(session, alert.user_id)
            ok = False
            if chat and chat[0] not in reached:
                try:
                    ok = bool(await send(chat[0], text, chat[1]))
                except Exception:
                    log.warning("stock_alert.telegram_failed", exc_info=True,
                                extra={"event": "stock_alert.telegram_failed", "productId": product_id})
                if ok:
                    reached.add(chat[0])
            elif chat:
                ok = True  # той самий чат уже отримав повідомлення
            alert.delivered = ok
            if not ok and alert.contact_phone:
                call_back.append(alert.contact_phone)
        await session.commit()
        phones = sorted(set(call_back))
        totals["products"] += 1
        totals["alerts"] += len(alerts)
        totals["telegram"] += len(reached)
        totals["phones"] += len(phones)
        body = f"Чекали: {len(alerts)}. Отримали повідомлення в Telegram: {len(reached)}."
        if phones:
            body += " Повідомте вручну: " + ", ".join(phones)
        await panel_notifications.safe_publish(
            repo, "stock.back", f"Знову в наявності: {product.name}", body,
            href=f"/catalog/products/{product.id}", entity_id=product.id)
    log.info("stock_alert.pass", extra={"event": "stock_alert.pass", **totals})
    return totals


async def _send_telegram(tg_id: int, text: str, bot_id: int | None) -> bool:
    from shop import bots
    from shop.telegram import notify_user
    await bots.refresh()
    profile = bots.profile_for_id(bot_id) if bot_id is not None else None
    token = getattr(profile or bots.primary(), "token", None)
    return await notify_user(tg_id, text, token=token)
