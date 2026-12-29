"""Продажі на сайті: «з цим купують», відгуки покупців і анонімна воронка.

Усе тут — допоміжні сигнали для покупця й власника. Ціни, наявність і право
купити й далі перевіряє оформлення замовлення (website_shop.py).
"""
from __future__ import annotations

import hashlib
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError

from shop import models as m
from shop.config import settings

UTC = timezone.utc

# ------------------------------------------------------------------ з цим купують

TOGETHER_DAYS = 365
TOGETHER_LIMIT = 4
# Пара має трапитися хоча б у двох різних замовленнях: одиничний збіг — шум,
# і він міг би натякнути, що саме купив конкретний покупець.
TOGETHER_MIN_ORDERS = 2
_TOGETHER_CACHE: dict[tuple[int, ...], tuple[float, list[int]]] = {}
_TOGETHER_TTL = 600
_TOGETHER_CACHE_ITEMS = 500


async def together_products(repo, product_ids: list[int]) -> list:
    """Товари блока «З цим купують»: ті з bought_together, що показані на сайті й є в наявності."""
    from api.routers.site import site_product
    found = []
    for product_id in await bought_together(repo.s, product_ids):
        product = await site_product(repo, product_id)
        if product and int(product.stock or 0) > 0:
            found.append(product)
        if len(found) >= TOGETHER_LIMIT:
            break
    return found


async def bought_together(session, product_ids: list[int]) -> list[int]:
    """Товари, які найчастіше були в тих самих замовленнях, що й product_ids.

    Беремо лише не скасовані замовлення за рік, без самих product_ids; чи
    продається товар зараз, перевіряє викликач.
    """
    key = tuple(sorted(set(product_ids)))[:20]
    if not key:
        return []
    cached = _TOGETHER_CACHE.get(key)
    now = time.monotonic()
    if cached and cached[0] > now:
        ranked = cached[1]
    else:
        since = datetime.now(UTC) - timedelta(days=TOGETHER_DAYS)
        orders = (select(m.OrderItem.order_id).join(m.Order, m.Order.id == m.OrderItem.order_id)
                  .where(m.OrderItem.product_id.in_(key), m.Order.created_at >= since,
                         m.Order.status != m.OrderStatus.CANCELLED)
                  .distinct().limit(2000).scalar_subquery())
        rows = (await session.execute(
            select(m.OrderItem.product_id, func.count(func.distinct(m.OrderItem.order_id)).label("orders"))
            .where(m.OrderItem.order_id.in_(orders), m.OrderItem.product_id.is_not(None),
                   m.OrderItem.product_id.not_in(key))
            .group_by(m.OrderItem.product_id)
            .having(func.count(func.distinct(m.OrderItem.order_id)) >= TOGETHER_MIN_ORDERS)
            .order_by(func.count(func.distinct(m.OrderItem.order_id)).desc(), m.OrderItem.product_id)
            .limit(40))).all()
        ranked = [int(r.product_id) for r in rows]
        if len(_TOGETHER_CACHE) >= _TOGETHER_CACHE_ITEMS:
            _TOGETHER_CACHE.clear()
        _TOGETHER_CACHE[key] = (now + _TOGETHER_TTL, ranked)
    return list(ranked)


def clear_together_cache() -> None:
    _TOGETHER_CACHE.clear()


# ------------------------------------------------------------------ відгуки

REVIEW_TEXT_LIMIT = 1500
REVIEW_REPLY_LIMIT = 1000
REVIEW_WINDOW_DAYS = 180
REVIEW_STATUSES = ("pending", "approved", "rejected")


def reviewable_clause():
    """Отримане замовлення: статус «Виконано» або продаж за CRM."""
    return and_(m.Order.status != m.OrderStatus.CANCELLED,
                or_(m.Order.status == m.OrderStatus.DONE, m.Order.business_state == "sale"))


def author_name(order) -> str:
    """«Тарас Ш.»: ім'я й перша літера прізвища, як у великих магазинах."""
    surname = (order.contact_surname or "").strip()
    full = (order.contact_name or "").strip()
    rest = full[len(surname):].strip() if surname and full.startswith(surname) else full
    first = rest.split()[0] if rest.split() else ""
    if not first and full:
        first = full.split()[0]
    initial = surname[:1].upper() + "." if surname and first else ""
    return (" ".join(filter(None, [first[:40], initial])) or "Покупець")[:64]


async def pending_for(session, user_ids, *, order_id: int | None = None, now=None) -> list[dict]:
    """Товари з отриманих замовлень покупця (чи одного order_id), про які він ще не написав."""
    if not user_ids:
        return []
    since = (now or datetime.now(UTC)) - timedelta(days=REVIEW_WINDOW_DAYS)
    reviewed = select(m.ProductReview.id).where(m.ProductReview.order_id == m.OrderItem.order_id,
                                                m.ProductReview.product_id == m.OrderItem.product_id).exists()
    rows = (await session.execute(
        select(m.OrderItem.order_id, m.OrderItem.product_id, m.Product.name, m.Product.photo_url,
               m.Product.photo_file_id, m.Order.created_at)
        .join(m.Order, m.Order.id == m.OrderItem.order_id)
        .join(m.Product, m.Product.id == m.OrderItem.product_id)
        .where(m.Order.user_id.in_(list(user_ids)), reviewable_clause(), m.Order.created_at >= since,
               m.Product.is_active.is_(True), ~reviewed,
               *([m.Order.id == order_id] if order_id else []))
        .order_by(m.Order.created_at.desc(), m.OrderItem.id)
        .limit(40))).all()
    seen, items = set(), []
    for r in rows:
        if r.product_id in seen:
            continue
        seen.add(r.product_id)
        photo = r.photo_url or (f"/api/public/products/{r.product_id}/photo" if r.photo_file_id else "")
        items.append({"order_id": r.order_id, "product_id": r.product_id, "name": r.name, "photo": photo})
    return items


async def create_review(session, user_ids, *, order_id: int, product_id: int, rating: int, text: str):
    """Новий відгук або None, якщо замовлення не покупця, не отримане чи відгук уже є."""
    order = await session.get(m.Order, order_id)
    if not order or order.user_id not in set(user_ids):
        return None, "Замовлення не знайдено"
    received = order.status != m.OrderStatus.CANCELLED and (
        order.status == m.OrderStatus.DONE or order.business_state == "sale")
    if not received:
        return None, "Відгук можна залишити після отримання замовлення"
    has_item = await session.scalar(select(m.OrderItem.id).where(
        m.OrderItem.order_id == order_id, m.OrderItem.product_id == product_id).limit(1))
    if not has_item:
        return None, "Цього товару немає в замовленні"
    row = m.ProductReview(product_id=product_id, order_id=order_id, user_id=order.user_id,
                          rating=rating, text=text.strip()[:REVIEW_TEXT_LIMIT], author=author_name(order),
                          status="pending", created_at=datetime.now(UTC))
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return None, "Ви вже залишили відгук на цей товар"
    await session.refresh(row)
    return row, ""


def public_review(r) -> dict:
    return {"id": r.id, "rating": r.rating, "text": r.text, "author": r.author,
            "created_at": r.created_at, "reply": r.reply or "", "verified": True}


async def rating_summary(session, product_id: int) -> dict:
    rows = (await session.execute(
        select(m.ProductReview.rating, func.count(m.ProductReview.id))
        .where(m.ProductReview.product_id == product_id, m.ProductReview.status == "approved")
        .group_by(m.ProductReview.rating))).all()
    distribution = {str(star): 0 for star in range(5, 0, -1)}
    total = points = 0
    for rating, count in rows:
        distribution[str(rating)] = int(count)
        total += int(count)
        points += int(rating) * int(count)
    return {"count": total, "average": round(points / total, 1) if total else None, "distribution": distribution}


async def approved_reviews(session, product_id: int, *, offset=0, limit=10) -> list:
    return list((await session.scalars(
        select(m.ProductReview)
        .where(m.ProductReview.product_id == product_id, m.ProductReview.status == "approved")
        .order_by(m.ProductReview.created_at.desc(), m.ProductReview.id.desc())
        .offset(offset).limit(limit))).all())


# ------------------------------------------------------------------ воронка

FUNNEL_STEPS = ("visit", "view_item", "add_to_cart", "begin_checkout", "purchase")
FUNNEL_LABELS = {"visit": "Відвідали", "view_item": "Переглянули товар", "add_to_cart": "Додали в кошик",
                 "begin_checkout": "Почали оформлення", "purchase": "Оформили замовлення"}
FUNNEL_CHANNELS = ("site", "miniapp")
# Помилка поля на оформленні: лише назва поля зі списку, ніколи не вміст.
# Назви спільні для сайту й Mini App, щоб звіт порівнював однакове.
FIELD_ERROR = "field_error"
CHECKOUT_FIELDS = {"surname": "Прізвище", "name": "Імʼя", "phone": "Телефон", "city": "Населений пункт",
                   "address": "Відділення або адреса", "street": "Вулиця", "house": "Будинок",
                   "age": "Підтвердження віку", "terms": "Згода з офертою"}
# Канал замовлення в attribution.channel → канал воронки.
ORDER_CHANNELS = {m.WEBSITE_CHANNEL: "site", "telegram_miniapp": "miniapp"}
PAYMENT_LABELS = {"cod": "Накладений платіж", "card": "Переказ на картку"}
_VISITOR = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_SOURCE = re.compile(r"^[a-z0-9._-]{1,40}$")


def visitor_key(raw: str, day: date) -> str | None:
    """Хеш id вкладки з секретом і датою: між днями візити не зіставити."""
    if not _VISITOR.fullmatch(raw or ""):
        return None
    secret = (settings.jwt_secret or "vapora-funnel").encode()
    return hashlib.sha256(secret + day.isoformat().encode() + b":" + raw.encode()).hexdigest()[:32]


def clean_source(raw: str) -> str:
    value = (raw or "").strip().lower()
    return value if _SOURCE.fullmatch(value) else ""


async def record_step(session, step: str, raw_visitor: str, source: str = "", *, day: date | None = None,
                      channel: str = "site", field: str = "") -> bool:
    """Записує крок воронки; повтор того самого кроку (і поля) за день ігнорується."""
    if channel not in FUNNEL_CHANNELS:
        return False
    if step == FIELD_ERROR:
        if field not in CHECKOUT_FIELDS:
            return False
    elif step not in FUNNEL_STEPS:
        return False
    else:
        field = ""
    day = day or datetime.now(UTC).date()
    visitor = visitor_key(raw_visitor, day)
    if not visitor:
        return False
    exists = await session.scalar(select(m.SiteFunnelEvent.id).where(
        m.SiteFunnelEvent.day == day, m.SiteFunnelEvent.channel == channel, m.SiteFunnelEvent.step == step,
        m.SiteFunnelEvent.visitor == visitor, m.SiteFunnelEvent.detail == field))
    if exists:
        return False
    session.add(m.SiteFunnelEvent(day=day, step=step, visitor=visitor, channel=channel, detail=field,
                                  source=clean_source(source) if step == "visit" else ""))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return False
    return True


async def funnel_report(session, since: date, until: date, channel: str = "site") -> dict:
    """Кроки з кількістю візитів, конверсією від першого кроку й від попереднього,
    джерела, дні й поля, на яких покупці отримували помилку."""
    scope = (m.SiteFunnelEvent.day >= since, m.SiteFunnelEvent.day <= until, m.SiteFunnelEvent.channel == channel)
    rows = (await session.execute(
        select(m.SiteFunnelEvent.day, m.SiteFunnelEvent.step, func.count(m.SiteFunnelEvent.id))
        .where(*scope, m.SiteFunnelEvent.step.in_(FUNNEL_STEPS))
        .group_by(m.SiteFunnelEvent.day, m.SiteFunnelEvent.step))).all()
    totals: Counter = Counter()
    days: dict[str, dict] = {}
    for day, step, count in rows:
        totals[step] += int(count)
        days.setdefault(day.isoformat(), {s: 0 for s in FUNNEL_STEPS})[step] = int(count)
    sources = (await session.execute(
        select(m.SiteFunnelEvent.source, func.count(m.SiteFunnelEvent.id))
        .where(*scope, m.SiteFunnelEvent.step == "visit")
        .group_by(m.SiteFunnelEvent.source)
        .order_by(func.count(m.SiteFunnelEvent.id).desc()).limit(12))).all()
    errors = (await session.execute(
        select(m.SiteFunnelEvent.detail, func.count(m.SiteFunnelEvent.id))
        .where(*scope, m.SiteFunnelEvent.step == FIELD_ERROR)
        .group_by(m.SiteFunnelEvent.detail)
        .order_by(func.count(m.SiteFunnelEvent.id).desc()))).all()
    first = totals[FUNNEL_STEPS[0]]
    started = totals["begin_checkout"]
    steps, previous = [], None
    for step in FUNNEL_STEPS:
        value = totals[step]
        steps.append({"step": step, "label": FUNNEL_LABELS[step], "visits": value,
                      "of_first": round(value * 100 / first, 1) if first else None,
                      "of_previous": round(value * 100 / previous, 1) if previous else None})
        previous = value
    return {"from": since.isoformat(), "to": until.isoformat(), "channel": channel, "steps": steps,
            "days": [{"day": d, **v} for d, v in sorted(days.items())],
            "sources": [{"source": s or "direct", "visits": int(c)} for s, c in sources],
            # Частка тих, хто почав оформлення й хоч раз отримав помилку цього поля.
            "field_errors": [{"field": f, "label": CHECKOUT_FIELDS.get(f, f), "visits": int(c),
                              "of_checkout": round(int(c) * 100 / started, 1) if started else None}
                             for f, c in errors]}


async def payment_report(session, since: datetime, until: datetime) -> list[dict]:
    """Замовлення за каналом і способом оплати: скільки оформили, скільки скасовано,
    скільки дійшло до оплати або відправлення. Відповідає на питання, який спосіб
    оплати частіше доводить до продажу (а не лише до натискання «Підтвердити»)."""
    channel = m.Order.attribution["channel"].as_string()
    done = (m.OrderStatus.PAID, m.OrderStatus.SHIPPED, m.OrderStatus.DONE)
    rows = (await session.execute(
        select(channel, m.Order.payment_method, m.Order.status, func.count(m.Order.id))
        .where(m.Order.created_at >= since, m.Order.created_at < until, channel.in_(ORDER_CHANNELS))
        .group_by(channel, m.Order.payment_method, m.Order.status))).all()
    table: dict[tuple, Counter] = {}
    for raw_channel, method, status, count in rows:
        key = (ORDER_CHANNELS[raw_channel], method or "")
        bucket = table.setdefault(key, Counter())
        bucket["orders"] += int(count)
        if status == m.OrderStatus.CANCELLED:
            bucket["cancelled"] += int(count)
        elif status in done:
            bucket["completed"] += int(count)
    result = []
    for (chan, method), c in sorted(table.items(), key=lambda kv: (FUNNEL_CHANNELS.index(kv[0][0]), -kv[1]["orders"])):
        closed = c["completed"] + c["cancelled"]
        result.append({"channel": chan, "payment_method": method, "label": PAYMENT_LABELS.get(method, method or "не вказано"),
                       "orders": c["orders"], "completed": c["completed"], "cancelled": c["cancelled"],
                       "in_progress": c["orders"] - closed,
                       # Частка доведених до продажу серед уже закритих (без тих, що ще в роботі).
                       "completion": round(c["completed"] * 100 / closed, 1) if closed else None})
    return result


# --------------------------------------------------- типовий спосіб оплати

# Без даних типовим лишається накладений платіж: його не треба робити
# заздалегідь, і так само стоїть на сайті. Переказ на картку — найважчий
# для покупця шлях (скопіювати картку, переказати, чекати підтвердження).
DEFAULT_PAYMENT = "cod"
# Скільки закритих замовлень кожного способу треба, щоб довіряти порівнянню.
PAYMENT_MIN_CLOSED = 20
PAYMENT_WINDOW_DAYS = 90
PAYMENT_CACHE_SECONDS = 3600
_payment_cache: dict[str, tuple[float, str]] = {}


async def preferred_payment(session, channel: str = "miniapp", *, now: datetime | None = None) -> str:
    """Типовий спосіб оплати каналу: той, що частіше доводить до продажу.

    Порівнюємо частку замовлень, доведених до оплати чи відправлення, серед
    закритих за останні 90 днів (звіт «Спосіб оплати» в панелі). Поки в
    одного зі способів менше ``PAYMENT_MIN_CLOSED`` закритих замовлень,
    висновку немає й лишається ``DEFAULT_PAYMENT``. Результат кешується на
    годину: конфіг вітрини запитують на кожне відкриття.
    """
    hit = _payment_cache.get(channel)
    if hit and time.monotonic() - hit[0] < PAYMENT_CACHE_SECONDS and now is None:
        return hit[1]
    until = now or datetime.now(timezone.utc)
    rows = {row["payment_method"]: row for row in await payment_report(
        session, until - timedelta(days=PAYMENT_WINDOW_DAYS), until) if row["channel"] == channel}
    choice = DEFAULT_PAYMENT
    closed = {k: r["completed"] + r["cancelled"] for k, r in rows.items()}
    if all(closed.get(k, 0) >= PAYMENT_MIN_CLOSED for k in ("cod", "card")):
        if rows["card"]["completion"] > rows["cod"]["completion"]:
            choice = "card"
    if now is None:
        _payment_cache[channel] = (time.monotonic(), choice)
    return choice


def reset_payment_cache() -> None:
    _payment_cache.clear()
