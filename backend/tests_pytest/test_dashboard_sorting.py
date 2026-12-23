"""Сортування списків панелі на сервері: замовлення й клієнти, з пагінацією."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.auth import Principal, require_staff
from api.routers import customers, orders
from shop import models as m
from shop.entities import OperatorRole as Role, OrderStatus as Status
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def api():
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([
            m.User(id=1, tg_id=11, referral_code='U1', orders_count=1, total_spent=Decimal('500'),
                   created_at=NOW - timedelta(days=30), last_seen_at=NOW - timedelta(days=1)),
            m.User(id=2, tg_id=12, referral_code='U2', orders_count=5, total_spent=Decimal('300'),
                   created_at=NOW - timedelta(days=10), last_seen_at=NOW - timedelta(days=5)),
            m.User(id=3, tg_id=13, referral_code='U3', orders_count=2, total_spent=Decimal('900'),
                   created_at=NOW - timedelta(days=20), last_seen_at=NOW),
        ])
        # Дві однакові суми: порядок між ними має бути стабільним (за id).
        for id, total, days in [(1, '250', 3), (2, '1200', 1), (3, '250', 2), (4, '80', 4)]:
            session.add(m.Order(id=id, user_id=1, status=Status.NEW, total=Decimal(total),
                                created_at=NOW - timedelta(days=days)))
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(orders.router, prefix='/api/orders')
        app.include_router(customers.router, prefix='/api/customers')
        app.dependency_overrides[get_repo] = lambda: repo
        app.dependency_overrides[require_staff] = lambda: Principal(login='owner', name='A', role=Role.SYSADMIN, operator_id=0)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://dashboard.example.test') as client:
            yield client
    await engine.dispose()


async def ids(client, path, **params):
    response = await client.get(path, params={'paginated': True, **params})
    assert response.status_code == 200, response.text
    return [row['id'] for row in response.json()['items']]


@pytest.mark.asyncio
@pytest.mark.parametrize('sort, expected', [
    ('', [2, 3, 1, 4]),             # як і раніше: новіші згори
    ('created-asc', [4, 1, 3, 2]),
    ('total-desc', [2, 3, 1, 4]),   # 1200, 250 (id 3), 250 (id 1), 80
    ('total-asc', [4, 1, 3, 2]),
])
async def test_orders_sort(api, sort, expected):
    assert await ids(api, '/api/orders', sort=sort) == expected


@pytest.mark.asyncio
async def test_orders_sort_is_applied_before_pagination(api):
    first = await ids(api, '/api/orders', sort='total-desc', limit=2, offset=0)
    second = await ids(api, '/api/orders', sort='total-desc', limit=2, offset=2)
    assert first + second == [2, 3, 1, 4]


@pytest.mark.asyncio
@pytest.mark.parametrize('sort, expected', [
    ('', [2, 3, 1]),
    ('created-asc', [1, 3, 2]),
    ('spent-desc', [3, 1, 2]),
    ('spent-asc', [2, 1, 3]),
    ('orders-desc', [2, 3, 1]),
    ('orders-asc', [1, 3, 2]),
    ('seen-desc', [3, 1, 2]),
])
async def test_customers_sort(api, sort, expected):
    assert await ids(api, '/api/customers', sort=sort) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize('path', ['/api/orders', '/api/customers'])
async def test_unknown_sort_is_rejected(api, path):
    for bad in ['id; drop table orders', 'total', 'created_at desc']:
        assert (await api.get(path, params={'sort': bad})).status_code == 422
