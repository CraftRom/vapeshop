"""Бізнес-логіка магазину.

Працює тільки з інтерфейсом Repository, тому однаково виконується і на
Postgres, і на Firestore. Тут живуть усі правила — знижки, бонуси, залишки —
і саме цей модуль покривають тести.
"""
from __future__ import annotations

import logging
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from shop.config import settings
from shop.services import shipping_promotions as shipping
from shop.formatting import money as format_money
from shop.services.shop_settings import get_shop_settings
from shop.services.identity import safe_telegram_first_name
from shop.services.promo_rules import eligible_subtotal, promo_discount
from shop.entities import (
    STATUS_LABELS, Order, OrderLine, OrderStatus, Promo, User,
)
from shop.repo.base import Repository

log = logging.getLogger(__name__)


class OrderStateConflict(RuntimeError):
    """Замовлення змінилось між читанням і транзакційною дією."""


# ---------------------------------------------------------------- користувачі

async def get_or_create_user(
    repo: Repository, tg_id: int, username=None, first_name=None, referral_code=None
) -> tuple[User, bool]:
    # Telegram handle не є ім'ям. Старі payload-и/помилкові інтеграції могли
    # передати @_username_ у first_name, після чого checkout формував
    # «Прізвище @handle По батькові». Не даємо цьому значенню потрапити в БД.
    first_name = safe_telegram_first_name(first_name, username)
    user = await repo.get_user_by_tg(tg_id)
    if user:
        await repo.touch_user(user, username, first_name)
        return user, False

    referrer_id = None
    if referral_code:
        referrer = await repo.get_user_by_referral_code(referral_code.strip())
        if referrer:
            referrer_id = referrer.id

    return await repo.create_user(tg_id, username, first_name, referrer_id), True


# ------------------------------------------------------------------ промокоди

@dataclass
class PromoResult:
    ok: bool
    discount: Decimal = Decimal(0)
    promo: Promo | None = None
    error: str | None = None


async def check_promo(
    repo: Repository, code: str, user_id: int, subtotal: Decimal, *, lines=None
) -> PromoResult:
    promo = await repo.get_promo_by_code(code)

    if not promo or not promo.is_active:
        return PromoResult(False, error="Такого промокоду немає")

    if promo.expires_at:
        expires = promo.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < datetime.now(timezone.utc):
            return PromoResult(False, error="Термін дії промокоду вичерпано")

    if promo.max_uses is not None and promo.used_count >= promo.max_uses:
        return PromoResult(False, error="Ліміт використань вичерпано")

    if subtotal < promo.min_order:
        shop = await get_shop_settings(repo)
        return PromoResult(
            False,
            error=f"Мінімальна сума замовлення — {format_money(promo.min_order)} {shop.currency}",
        )

    if await repo.promo_uses_by_user(promo.id, user_id) >= promo.per_user_limit:
        return PromoResult(False, error="Ви вже використали цей промокод")

    base = subtotal
    if promo.category_ids:
        if lines is None:
            lines = await repo.get_cart(user_id)
        parents = {s.id: s.category_id for s in await repo.list_subcategories()}
        base = eligible_subtotal(lines, promo.category_ids, parents)
        if base <= 0:
            return PromoResult(False, error="У кошику немає товарів з категорій цього промокоду")

    return PromoResult(True, discount=promo_discount(promo, base), promo=promo)


# ---------------------------------------------------------------------- кошик

async def add_to_cart(repo: Repository, user_id: int, product_id: int, delta: int):
    atomic = getattr(repo, "change_cart_qty_atomic", None)
    if callable(atomic):
        result = await atomic(user_id, product_id, delta)
        return result or None

    # Сумісний fallback для тестових/несQL repository.
    product = await repo.get_product(product_id)
    if delta >= 0 and (not product or not product.published_in("miniapp")):
        return None

    current = next(
        (line.qty for line in await repo.get_cart(user_id) if line.product_id == product_id), 0
    )
    new_qty = max(current + delta, 0)
    if product and product.published_in("miniapp"):
        new_qty = min(new_qty, max(product.stock, 0))
    if new_qty <= 0:
        await repo.set_cart_qty(user_id, product_id, 0)
        return None

    await repo.set_cart_qty(user_id, product_id, new_qty)
    return new_qty


async def cart_subtotal(repo: Repository, user_id: int) -> Decimal:
    return sum((line.line_total for line in await repo.get_cart(user_id)), Decimal(0))


async def validate_cart(repo: Repository, user_id: int, channel: str | None = None) -> list[str]:
    return cart_problems(await repo.get_cart(user_id), channel)


def cart_problems(lines, channel: str | None = None) -> list[str]:
    """channel: "site" — сайт Vapora, "miniapp" — бот і Mini App, None — лише загальна публікація."""
    problems = []
    for line in lines:
        product = line.product
        if not product or not product.published_in(channel):
            problems.append(f"«{product.name if product else 'товар'}» більше недоступний")
        elif product.stock < line.qty:
            problems.append(f"«{product.name}»: в наявності {product.stock} шт, у кошику {line.qty}")
    return problems


# ------------------------------------------------------------------ замовлення

def max_bonus_for(subtotal: Decimal, balance: Decimal, percent=None) -> Decimal:
    """percent=None — беремо дефолт із .env (для викликів без доступу до бази)."""
    if percent is None:
        percent = settings.bonus_max_percent
    cap = (subtotal * Decimal(str(percent)) / Decimal(100)).quantize(Decimal("0.01"))
    return max(Decimal(0), min(cap, balance))


async def max_bonus_for_repo(repo, subtotal: Decimal, balance: Decimal) -> Decimal:
    shop = await get_shop_settings(repo)
    if not shop.bonus_enabled:
        return Decimal(0)
    return max_bonus_for(subtotal, balance, shop.bonus_max_percent)


CHECKOUT_CHANGED = "Кошик або сума змінилися. Перевірте оновлений підсумок і підтвердьте ще раз"


class CheckoutQuoteError(ValueError):
    def __init__(self, message, kind="cart"):
        super().__init__(message)
        self.kind = kind


@dataclass
class CheckoutQuote:
    lines: list
    subtotal: Decimal
    discount: Decimal
    discount_source: str | None
    promo_id: int | None
    bonus_available: Decimal
    bonus_used: Decimal
    total: Decimal
    currency: str
    token: str
    shipping_offers: list[dict]

    def payload(self) -> dict:
        # Decimal strings keep cents intact all the way to the browser.
        return {
            "subtotal": f"{self.subtotal:.2f}", "discount": f"{self.discount:.2f}",
            "discount_source": self.discount_source,
            "bonus_available": f"{self.bonus_available:.2f}",
            "bonus_used": f"{self.bonus_used:.2f}", "total": f"{self.total:.2f}",
            "shipping_offers": self.shipping_offers,
            "currency": self.currency, "quote_token": self.token,
        }


async def checkout_quote(repo: Repository, user: User, *, promo_code=None,
                         use_bonus=False, lines=None, shop=None, channel: str | None = None) -> CheckoutQuote:
    """One calculation for preview and checkout; a quote reserves nothing."""
    if lines is None:
        lines = await repo.get_cart(user.id)
    if not lines:
        raise CheckoutQuoteError("Кошик порожній")
    problems = cart_problems(lines, channel)
    if problems:
        raise CheckoutQuoteError("Змінилася наявність:\n• " + "\n• ".join(problems))
    shop = shop or await get_shop_settings(repo)
    subtotal = sum((line.line_total for line in lines), Decimal(0))
    promo_discount, promo_id = Decimal(0), None
    if promo_code:
        result = await check_promo(repo, promo_code, user.id, subtotal, lines=lines)
        if not result.ok:
            raise CheckoutQuoteError(result.error, "promo")
        promo_discount, promo_id = result.discount, result.promo.id
    volume_discount = shop.volume_discount_for(subtotal)
    discount = max(promo_discount, volume_discount)
    source = "promo" if promo_id and promo_discount >= volume_discount else "volume"
    if source != "promo":
        promo_id = None
    if not discount:
        source = None
    # A bot middleware / API caller may hold an older User snapshot.
    get_user = getattr(repo, "get_user", None)
    fresh = await get_user(user.id) if callable(get_user) else None
    balance = fresh.bonus_balance if fresh else user.bonus_balance
    user.bonus_balance = balance
    available = max_bonus_for(subtotal - discount, balance, shop.bonus_max_percent) \
        if shop.bonus_enabled else Decimal(0)
    bonus = available if use_bonus else Decimal(0)
    total = max(Decimal(0), subtotal - discount - bonus)
    snapshot = {
        "user": user.id, "currency": shop.currency,
        "lines": sorted((line.product_id, line.qty, f"{line.product.price:.2f}",
                         line.product.name) for line in lines),
        "subtotal": f"{subtotal:.2f}", "discount": f"{discount:.2f}",
        "source": source, "promo": promo_id, "bonus": f"{bonus:.2f}",
        "total": f"{total:.2f}",
    }
    offers = await shipping.progress(repo, lines)
    if benefit := shipping.awarded(offers):
        snapshot["shipping_promotion"] = benefit
    token = hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
                           .encode()).hexdigest()
    return CheckoutQuote(lines, subtotal, discount, source, promo_id,
                         available, bonus, total, shop.currency, token, offers)


async def _checkout_replay(repo, user_id, checkout_key):
    lookup = getattr(repo, "get_order_by_checkout_key", None)
    if checkout_key and callable(lookup):
        existing = await lookup(checkout_key)
        if existing:
            if existing.user_id != user_id:
                return None, "Ключ оформлення вже використано"
            existing.checkout_replayed = True
            return existing, None
    return None


async def create_order(
    repo: Repository, user: User, *, contact_name: str, contact_phone: str,
    city: str, address: str, payment_method: str, comment: str | None = None,
    promo_code: str | None = None, use_bonus: bool = False,
    contact_surname: str | None = None, contact_patronymic: str | None = None,
    delivery_method: str | None = None, delivery_city_ref: str | None = None,
    delivery_warehouse_ref: str | None = None, checkout_key: str | None = None,
    attribution: dict | None = None,
    expected_quote: str | None = None,
) -> tuple[Order | None, str | None]:
    checkout_key = (checkout_key or "").strip() or None
    replay = await _checkout_replay(repo, user.id, checkout_key)
    if replay:
        return replay
    lines = await repo.get_cart(user.id)
    shop = await get_shop_settings(repo)
    # Сайт і Telegram мають власні правила показу (Category.show_on_site / show_in_miniapp).
    from shop.models import WEBSITE_CHANNEL
    channel = "site" if (attribution or {}).get("channel") == WEBSITE_CHANNEL else "miniapp"
    try:
        quote = await checkout_quote(repo, user, promo_code=promo_code,
                                     use_bonus=use_bonus, lines=lines, shop=shop, channel=channel)
    except CheckoutQuoteError as exc:
        # The first request can commit between the initial lookup and cart read.
        return await _checkout_replay(repo, user.id, checkout_key) or (None, str(exc))
    if expected_quote and expected_quote != quote.token:
        return await _checkout_replay(repo, user.id, checkout_key) or (None, CHECKOUT_CHANGED)
    subtotal, discount, promo_id = quote.subtotal, quote.discount, quote.promo_id
    bonus_used, total = quote.bonus_used, quote.total

    # Повний ПІБ одним рядком: на нього спираються пошук менеджера,
    # сповіщення і вся наявна історія замовлень
    full_name = " ".join(
        part for part in (
            (contact_surname or "").strip(),
            (contact_name or "").strip(),
            (contact_patronymic or "").strip(),
        ) if part
    ) or contact_name

    from shop.bots import current_bot_id as _current_bot_id

    draft = Order(
        id=0, user_id=user.id, subtotal=subtotal, discount=discount,
        bonus_used=bonus_used, total=total, promo_code_id=promo_id,
        shipping_promotion=shipping.awarded(quote.shipping_offers),
        attribution=attribution or {"source": "telegram_bot", "medium": "bot", "channel":"telegram_bot"},
        payment_method=payment_method, checkout_key=(checkout_key or "").strip() or None,
        # Бот, через якого оформлено (contextvar ставить middleware бота або
        # автентифікація Mini App). None — основний.
        bot_id=_current_bot_id(),
        # CRM queue-state записується разом із самим замовленням. Інакше
        # crash після COMMIT order, але до окремого UPDATE crm_state лишав
        # валідне замовлення назавжди поза синхронізацією.
        crm_state="pending" if shop.salesdrive_ready else "",
        contact_name=full_name,
        contact_surname=(contact_surname or "").strip() or None,
        contact_patronymic=(contact_patronymic or "").strip() or None,
        contact_phone=contact_phone, delivery_city=city,
        delivery_address=address, comment=comment,
        # Коди можуть не прийти зовсім: якщо довідник недоступний,
        # вітрина дає вписати адресу руками. Прийняти замовлення без
        # кодів і уточнити в чаті дешевше, ніж втратити покупця.
        delivery_method=delivery_method or None,
        delivery_city_ref=(delivery_city_ref or "").strip() or None,
        delivery_warehouse_ref=(delivery_warehouse_ref or "").strip() or None,
    )
    order_lines = [
        OrderLine(product_id=line.product_id, name=line.product.name,
                  price=line.product.price, qty=line.qty)
        for line in lines
    ]

    # SQL-репозиторій проводить reserve + order + promo + bonus + clear cart
    # одним commit. Це прибирає crash-window між окремими операціями.
    atomic = getattr(repo, "create_checkout_order_atomic", None)
    atomic_result = (
        await atomic(draft, order_lines, promo_id=promo_id, bonus_used=bonus_used)
        if callable(atomic) else None
    )

    if atomic_result is not None:
        order, atomic_status = atomic_result
        if atomic_status == "shipping":
            return None, CHECKOUT_CHANGED
        if atomic_status == "stock":
            return None, "Змінилася наявність: товар уже забрав інший покупець"
        if atomic_status == "cart":
            return None, "Кошик змінився в іншій вкладці. Перевірте його й повторіть оформлення"
        if atomic_status == "promo":
            return None, "Промокод уже недоступний або вичерпав ліміт"
        if atomic_status == "bonus":
            return None, "Бонусний баланс змінився. Оновіть оформлення й спробуйте ще раз"
        if atomic_status == "duplicate_conflict":
            return None, "Ключ оформлення вже використано"
        if not order:
            return None, "Не вдалося створити замовлення"
        order.checkout_replayed = atomic_status == "duplicate"
        if atomic_status == "created" and bonus_used > 0:
            user.bonus_balance -= bonus_used
    else:
        # Сумісний fallback для тестових/несQL репозиторіїв.
        # Резервуємо залишки ДО створення замовлення. validate_cart() — лише
        # моментальний знімок; між ним і записом інший покупець міг забрати
        # останню одиницю. SQL-репозиторій робить умовний UPDATE stock >= qty,
        # тому тільки один із конкурентних checkout отримає товар.
        reserved: list[tuple[int, int]] = []
        for line in lines:
            updated = await repo.adjust_stock(line.product_id, -line.qty)
            if updated is None:
                for product_id, qty in reversed(reserved):
                    await repo.adjust_stock(product_id, qty)
                fresh_problems = await validate_cart(repo, user.id, channel)
                detail = "\n• ".join(fresh_problems) if fresh_problems else "товар уже забрав інший покупець"
                return None, "Змінилася наявність:\n• " + detail
            reserved.append((line.product_id, line.qty))

        try:
            order = await repo.create_order(draft, order_lines)
        except Exception:
            for product_id, qty in reversed(reserved):
                try:
                    await repo.adjust_stock(product_id, qty)
                except Exception:
                    log.exception("Не вдалося повернути резерв товару %s", product_id)

            if checkout_key:
                try:
                    existing = await repo.get_order_by_checkout_key(checkout_key)
                except Exception:
                    existing = None
                if existing and existing.user_id == user.id:
                    existing.checkout_replayed = True
                    return existing, None
            raise
        order.checkout_replayed = False

        if promo_id:
            await repo.register_promo_use(promo_id, user.id, order.id)
        if bonus_used > 0:
            await repo.add_bonus(user.id, -bonus_used, "spend", order.id)
            user.bonus_balance -= bonus_used
        await repo.clear_cart(user.id)

    # Запамʼятовуємо номер із успішного checkout. Наступне оформлення
    # підставить його одразу, навіть без повторного requestContact. Помилка
    # профільного оновлення не скасовує вже створене замовлення.
    try:
        set_phone = getattr(repo, "set_user_phone", None)
        saved_user = await set_phone(user.id, contact_phone) if callable(set_phone) else None
        if saved_user:
            user.phone = saved_user.phone
    except Exception:
        log.warning("Замовлення №%s створено, але телефон профілю не оновлено",
                    order.id, exc_info=True)

    # У SalesDrive потрапляють ЛИШЕ замовлення, створені коли інтеграція вже
    # активна. Старі замовлення навмисно залишаються з порожнім crm_state:
    # увімкнення/переналаштування CRM ніколи не робить історичний backfill.
    if shop.salesdrive_ready and not getattr(order, "checkout_replayed", False):
        # pending уже лежить у тому самому COMMIT, що й order. Тут лише
        # прискорюємо доставку; навіть якщо процес упаде, scheduler підхопить
        # pending із БД і замовлення не загубиться для CRM.
        _push_to_crm_soon(order.id)

    return order, None


# Куди можна перейти з кожного статусу.
#
# Перевірка потрібна не заради формальності: перехід одразу у «Виконано»
# нараховує реферальну винагороду й списує залишки повз оплату, а зворотний
# шлях із закритого замовлення повернув би бонуси й товар удруге.
# Маршрут статусів залежить від способу оплати.
#
# При оплаті карткою «Оплачене» — окремий стан: гроші приходять до
# відправки, і менеджер має бачити, чи вони вже надійшли. При накладеному
# платежі такого стану не існує взагалі: клієнт платить у відділенні при
# отриманні, тобто оплата й виконання — та сама подія. Пропонувати
# «Оплачене» в цьому випадку означало б просити менеджера відзначати те,
# чого він не бачить.
#
# «Прийняте» ставиться саме, коли менеджер відкриває замовлення в панелі:
# факт того, що його побачили, і є прийняттям. Окремої кнопки «підтвердити»
# більше немає — вона вимагала натискання, яке нічого не означало, крім
# «я подивився».
#
# «Виконане» поки ставлять руками — автоматичним воно стане, коли
# підключимо стеження за посилками.
_CARD_ROUTE: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.NEW: {OrderStatus.ACCEPTED, OrderStatus.CANCELLED},
    OrderStatus.ACCEPTED: {OrderStatus.PAID, OrderStatus.CANCELLED},
    OrderStatus.PAID: {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
    OrderStatus.SHIPPED: {OrderStatus.DONE, OrderStatus.CANCELLED},
    OrderStatus.DONE: set(),
    OrderStatus.CANCELLED: set(),
}

_COD_ROUTE: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.NEW: {OrderStatus.ACCEPTED, OrderStatus.CANCELLED},
    OrderStatus.ACCEPTED: {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
    OrderStatus.SHIPPED: {OrderStatus.DONE, OrderStatus.CANCELLED},
    OrderStatus.DONE: set(),
    OrderStatus.CANCELLED: set(),
}

# Спадок. Обидва стани прибрані з маршрутів, але лишились у базі:
# «Підтверджене» — крок, якого більше немає, «Оплачене» при накладеному
# платежі — залишок від часів спільного маршруту. Міграція переводить
# перше в «Прийняте», проте вихід уперед лишаємо обом: якщо якийсь рядок
# міграцію не зачепить, він має рухатись далі, а не застрягти назавжди.
for _route in (_CARD_ROUTE, _COD_ROUTE):
    _route[OrderStatus.CONFIRMED] = {OrderStatus.ACCEPTED, OrderStatus.CANCELLED}
_COD_ROUTE[OrderStatus.PAID] = {OrderStatus.SHIPPED, OrderStatus.CANCELLED}

# Кроки доріжки в панелі — саме ті, що менеджер бачить і може натиснути.
# Спадкові стани сюди не входять: показувати «Підтверджене» на нових
# замовленнях означало б повернути крок, який ми щойно прибрали.
_CARD_STAGES = (
    OrderStatus.NEW, OrderStatus.ACCEPTED, OrderStatus.PAID,
    OrderStatus.SHIPPED, OrderStatus.DONE,
)
_COD_STAGES = (
    OrderStatus.NEW, OrderStatus.ACCEPTED, OrderStatus.SHIPPED, OrderStatus.DONE,
)


def route_for(payment_method: str | None) -> dict[OrderStatus, set[OrderStatus]]:
    """Дозволені переходи для конкретного способу оплати."""
    return _COD_ROUTE if payment_method == "cod" else _CARD_ROUTE


def stages_for(payment_method: str | None) -> tuple[OrderStatus, ...]:
    """Послідовність кроків доріжки для цього способу оплати.

    При накладеному платежі «Оплачене» відсутнє: клієнт платить у
    відділенні при отриманні, тож оплата й виконання — та сама подія,
    і відзначати її окремо менеджеру нема з чого.
    """
    return _COD_STAGES if payment_method == "cod" else _CARD_STAGES


def next_statuses(order) -> list[OrderStatus]:
    """Куди можна перевести це замовлення просто зараз."""
    allowed = route_for(getattr(order, "payment_method", None)).get(order.status, set())
    return [s for s in OrderStatus if s in allowed]


# Сумісність: код, який не знає про спосіб оплати, працює за маршрутом
# картки — він ширший, тож нічого не заборонить помилково.
ALLOWED_TRANSITIONS = _CARD_ROUTE


def transition_error(
    current: OrderStatus,
    target: OrderStatus,
    payment_method: str | None = None,
) -> str | None:
    """Пояснення, чому перехід неможливий. None — якщо дозволений.

    payment_method потрібен, бо маршрут різний: при накладеному платежі
    стану «Оплачене» не існує, і пропонувати його менеджеру безглуздо.
    """
    if current == target:
        return None
    allowed = route_for(payment_method).get(current, set())
    if target in allowed:
        return None

    if not allowed:
        return (
            f"Замовлення вже {STATUS_LABELS[current].lower()} — змінити статус не можна."
        )
    names = ", ".join(f"«{STATUS_LABELS[s]}»" for s in
                      sorted(allowed, key=lambda x: x.value))
    return (
        f"Зі статусу «{STATUS_LABELS[current]}» можна перейти лише в {names}."
    )


async def change_order_status(
    repo: Repository, order: Order, status: OrderStatus, *, origin: str = "shop",
) -> Decimal | None:
    """Змінює статус. Повертає нараховану реферальну винагороду, якщо була.

    Єдина точка зміни статусу для всіх джерел: панелі, бота, скасування
    покупцем і SalesDrive. Тому й позначка для CRM ставиться тут, тим самим
    записом, що й статус: зміна, яка оминула б черговість синхронізації,
    просто неможлива. Виняток — зміна, що прийшла із самої CRM.
    """
    previous = order.status
    if previous == status:
        return None

    # Скасування має побічні зміни (склад, бонуси, денормалізовані totals).
    # У SQL вони проходять однією транзакцією під order lock; інакше два
    # одночасні cancel могли двічі повернути залишок/бонуси, а crash між
    # commit статусу і refund лишав дані напіввідкоченими.
    if status == OrderStatus.CANCELLED:
        atomic_cancel = getattr(repo, "cancel_order_atomic", None)
        if callable(atomic_cancel):
            result = await atomic_cancel(
                order.id, previous, mark_crm_pending=(origin != "salesdrive"),
            )
            if result is not None:
                fresh, actual_previous, changed = result
                if fresh is not None:
                    order.status = fresh.status
                    order.crm_state = fresh.crm_state
                if not changed:
                    if fresh is not None and fresh.status == OrderStatus.CANCELLED:
                        return None
                    raise OrderStateConflict(
                        "Статус замовлення вже змінився. Оновіть дані й повторіть дію."
                    )
                if origin != "salesdrive" and fresh and (fresh.crm_id or fresh.crm_state):
                    _push_to_crm_soon(order.id)
                return None

    patch: dict = {"status": status}
    # Локальна зміна синхронізується лише для замовлення, яке вже було
    # включене в SalesDrive при створенні. Порожній crm_state + crm_id —
    # історичне замовлення: його ніколи не створюємо в CRM заднім числом.
    from shop.services import order_business as business_state_service
    crm_linked = business_state_service.has_crm_authority(order)
    if origin != "salesdrive" and crm_linked:
        patch["crm_state"] = "pending"
    if not crm_linked:
        # Для legacy status і business_state комітяться разом. ACCEPTED,
        # PAID і SHIPPED дадуть pending; тільки DONE є історичним sale.
        from shop.services.order_business import state_from_legacy_status
        patch["business_state"] = state_from_legacy_status(status)
        patch["business_state_at"] = datetime.now(timezone.utc)
    atomic_transition = getattr(repo, "transition_order_status_atomic", None)
    if callable(atomic_transition):
        result = await atomic_transition(order.id, previous, status, patch)
    else:
        result = None

    if result is not None:
        fresh, actual_previous, changed = result
        if not changed:
            if fresh is not None and fresh.status == status:
                # Інший writer уже виконав той самий перехід. Це успішний
                # idempotent replay, а не конфлікт.
                order.status = fresh.status
                order.crm_state = fresh.crm_state
                order.business_state = fresh.business_state
                return None
            raise OrderStateConflict(
                "Статус замовлення вже змінився. Оновіть дані й повторіть дію."
            )
        if fresh is not None:
            order.status = fresh.status
            order.crm_state = fresh.crm_state
            order.business_state = fresh.business_state
    else:
        # Legacy/test repository compatibility. SQL production path above is
        # compare-and-set and therefore protected from stale concurrent writes.
        await repo.update_order(order.id, patch)
        order.status = status

    if origin != "salesdrive" and crm_linked:
        _push_to_crm_soon(order.id)

    if status == OrderStatus.DONE:
        return await _pay_referral(repo, order)

    if status == OrderStatus.CANCELLED and previous != OrderStatus.CANCELLED:
        for line in order.items:
            if line.product_id:
                await repo.adjust_stock(line.product_id, line.qty)
        if order.bonus_used > 0:
            await repo.add_bonus(order.user_id, order.bonus_used, "refund", order.id)

    return None



def _push_to_crm_soon(order_id: int) -> None:
    """Відправка в SalesDrive у фоні. Збій тут не має зачепити замовлення:
    позначка pending уже в базі, і планувальник дожене її."""
    try:
        from shop.services import salesdrive
        salesdrive.push_soon(order_id)
    except Exception:
        log.exception("Не вдалося запланувати синхронізацію замовлення %s", order_id)


async def _pay_referral(repo: Repository, order: Order) -> Decimal | None:
    if order.referral_paid:
        return None

    user = await repo.get_user(order.user_id)
    await repo.update_order(order.id, {"referral_paid": True})
    order.referral_paid = True

    if not user or not user.referrer_id:
        return None

    shop = await get_shop_settings(repo)
    if not shop.referral_enabled or not shop.bonus_enabled:
        # Винагорода нараховується бонусами, тож вимкнені бонуси вимикають
        # і реферальну програму — інакше нарахування нікуди не подінеться
        return None
    reward = (order.total * shop.referral_percent / Decimal(100)).quantize(Decimal("0.01"))
    if reward > 0:
        await repo.add_bonus(user.referrer_id, reward, "referral", order.id)
    return reward
