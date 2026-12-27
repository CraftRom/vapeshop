"""Розрахунок і запис замовлення можуть бачити різні версії даних."""
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from shop import models as m
from shop.entities import Order, OrderLine, OrderStatus
from shop.repo.sql import SqlRepository
from test_website import env, staff  # noqa: F401


async def change(session, model, **values):
    # Імітуємо запис іншого запиту без оновлення об'єктів у поточній сесії.
    await session.execute(update(model).where(model.id == 1).values(**values)
                          .execution_options(synchronize_session=False))
    await session.commit()


async def prepare(session, channel=m.WEBSITE_CHANNEL, bonus=0):
    repo = SqlRepository(session)
    await repo.replace_cart(1, [(1, 1)])
    draft = Order(id=0, user_id=1, subtotal=Decimal(600), bonus_used=Decimal(bonus),
                  total=Decimal(600 - bonus), attribution={"channel": channel})
    lines = [OrderLine("Рідина 30 мл", Decimal(600), 1, product_id=1)]
    return repo, draft, lines


@pytest.mark.asyncio
@pytest.mark.parametrize("channel,model,values", [
    (m.WEBSITE_CHANNEL, m.Category, {"show_on_site": False}),
    (m.WEBSITE_CHANNEL, m.Product, {"photo_url": None}),
    ("telegram_miniapp", m.Subcategory, {"show_in_miniapp": False}),
    ("telegram_bot", m.Category, {"show_in_miniapp": False}),
    (m.WEBSITE_CHANNEL, m.Product, {"name": "Інший товар"}),
])
async def test_checkout_rechecks_publication_and_name(env, channel, model, values):
    repo, draft, lines = await prepare(env.session, channel)
    await change(env.session, model, **values)
    order, status = await repo.create_checkout_order_atomic(draft, lines)
    assert order is None and status == 'cart'
    assert await env.session.scalar(select(m.Order.id)) is None
    assert await env.session.scalar(select(m.Product.stock).where(m.Product.id == 1)) == 5
    assert await env.session.scalar(select(m.CartItem.qty)) == 1


@pytest.mark.asyncio
async def test_cart_replacement_rejects_hidden_website_line(env):
    repo, _, _ = await prepare(env.session)
    await change(env.session, m.Category, show_on_site=False)
    with pytest.raises(ValueError):
        await repo.replace_cart(1, [(2, 1)])
    assert await env.session.scalar(select(m.CartItem.product_id)) == 1
    # Правило сайту не повинно вплинути на Telegram.
    assert await repo.change_cart_qty_atomic(1, 1, 1) == 2


@pytest.mark.asyncio
async def test_checkout_uses_current_bonus_balance(env):
    repo, draft, lines = await prepare(env.session, bonus=50)
    await change(env.session, m.User, bonus_balance=80)
    cached = await env.session.get(m.User, 1)
    await change(env.session, m.User, bonus_balance=10)
    assert cached.bonus_balance == 80
    assert await repo.create_checkout_order_atomic(draft, lines, bonus_used=50) == (None, "bonus")
    assert await env.session.scalar(select(m.User.bonus_balance)) == 10
    assert await env.session.scalar(select(m.BonusTx.id)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["cancel", "transition"])
async def test_changed_status_wins_over_cached_order(env, action):
    repo, draft, lines = await prepare(env.session)
    created, _ = await repo.create_checkout_order_atomic(draft, lines)
    cached = await env.session.get(m.Order, created.id)
    await change(env.session, m.Order, status=m.OrderStatus.SHIPPED)
    assert cached.status == m.OrderStatus.NEW
    if action == "cancel":
        order, current, changed = await repo.cancel_order_atomic(created.id, OrderStatus.NEW)
    else:
        order, current, changed = await repo.transition_order_status_atomic(
            created.id, OrderStatus.NEW, OrderStatus.ACCEPTED)
    assert not changed and order.status == current == OrderStatus.SHIPPED
    assert await env.session.scalar(select(m.Product.stock).where(m.Product.id == 1)) == 4


@pytest.mark.asyncio
async def test_cancel_adds_to_current_stock_and_balance_once(env):
    repo, draft, lines = await prepare(env.session, bonus=20)
    await change(env.session, m.User, bonus_balance=50)
    created, _ = await repo.create_checkout_order_atomic(draft, lines, bonus_used=20)
    cached = await env.session.get(m.Product, 1)
    await change(env.session, m.Product, stock=10)
    await change(env.session, m.User, bonus_balance=60)
    assert cached.stock == 4
    assert (await repo.cancel_order_atomic(created.id, OrderStatus.NEW))[2]
    assert not (await repo.cancel_order_atomic(created.id, OrderStatus.NEW))[2]
    assert await env.session.scalar(select(m.Product.stock).where(m.Product.id == 1)) == 11
    assert await env.session.scalar(select(m.User.bonus_balance)) == 80


@pytest.mark.asyncio
async def test_sales_totals_do_not_count_cached_order_twice(env):
    repo, draft, lines = await prepare(env.session)
    created, _ = await repo.create_checkout_order_atomic(draft, lines)
    cached = await env.session.get(m.Order, created.id)
    await change(env.session, m.Order, business_state="sale")
    await change(env.session, m.User, orders_count=1, total_spent=600)
    assert cached.business_state == "pending"
    await repo.set_order_business_state(created.id, "sale")
    assert await env.session.scalar(select(m.User.orders_count)) == 1
    assert await env.session.scalar(select(m.User.total_spent)) == 600


@pytest.mark.asyncio
async def test_cart_step_uses_latest_quantity_and_stock(env):
    repo, _, _ = await prepare(env.session)
    cached_line = await env.session.scalar(select(m.CartItem))
    cached_product = await env.session.get(m.Product, 1)
    await change(env.session, m.CartItem, qty=3)
    await change(env.session, m.Product, stock=3)
    assert (cached_line.qty, cached_product.stock) == (1, 5)
    assert await repo.change_cart_qty_atomic(1, 1, 1) == 3
    assert await env.session.scalar(select(m.CartItem.qty)) == 3


@pytest.mark.asyncio
async def test_manual_debit_and_block_use_one_current_balance(env, staff):
    from api.routers import customers

    env._transport.app.include_router(customers.router, prefix="/api/customers")
    await change(env.session, m.User, bonus_balance=100)
    cached = await env.session.get(m.User, 1)
    await change(env.session, m.User, bonus_balance=10)
    assert cached.bonus_balance == 100
    result = await env.patch("/api/customers/1", headers=staff,
                             json={"bonus_delta": -20, "is_blocked": True})
    assert result.status_code == 409
    assert await env.session.scalar(select(m.User.bonus_balance)) == 10
    assert not await env.session.scalar(select(m.User.is_blocked))
    assert await env.session.scalar(select(m.BonusTx.id)) is None


@pytest.mark.asyncio
async def test_bulk_bonus_overflow_rolls_back_whole_batch(env, staff):
    from api.routers import customers

    env._transport.app.include_router(customers.router, prefix="/api/customers")
    env.session.add(m.User(id=2, tg_id=222, referral_code="TG2",
                           bonus_balance=Decimal("9999999999.99")))
    await env.session.commit()
    result = await env.post("/api/customers/bulk", headers=staff,
                            json={"ids": [1, 2], "action": "bonus", "bonus_delta": 1})
    assert result.status_code == 409
    assert await env.session.scalar(select(m.User.bonus_balance).where(m.User.id == 1)) == 0
    assert await env.session.scalar(select(m.BonusTx.id)) is None
