"""Сортування й групування списків панелі на сервері: замовлення, клієнти, каталог."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.auth import Principal, require_staff
from api.routers import catalog, customers, orders
from shop import models as m
from shop.entities import OperatorRole as Role, OrderStatus as Status
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
client_session = [None]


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
        app.include_router(catalog.router, prefix='/api/catalog')
        client_session[0] = session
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


@pytest.mark.asyncio
@pytest.mark.parametrize('segment, expected', [
    ('', [2, 3, 1, 4]),
    ('buyers', [2, 3, 1]),
    ('repeat', [2, 3]),
    ('no_orders', [4]),
    ('telegram', [2, 3, 1]),
    ('website', [4]),
    ('blocked', [3]),
])
async def test_customer_segments(api, segment, expected):
    session = client_session[0]
    session.add_all([m.User(id=4, tg_id=-40, referral_code='W4', orders_count=0, created_at=NOW - timedelta(days=40)),
                     m.WebsiteAccount(id=1, user_id=4)])
    user3 = await session.get(m.User, 3)
    user3.is_blocked = True
    await session.commit()
    response = await api.get('/api/customers', params={'paginated': True, 'segment': segment})
    assert response.status_code == 200, response.text
    data = response.json()
    assert [row['id'] for row in data['items']] == [i for i in [2, 3, 1, 4] if i in expected]
    assert data['total'] == len(expected)
    assert data['segments'] == {'buyers': 3, 'repeat': 2, 'no_orders': 1, 'website': 1, 'telegram': 3, 'blocked': 1}


@pytest.mark.asyncio
async def test_customer_segment_counts_follow_search_and_reject_unknown(api):
    data = (await api.get('/api/customers', params={'paginated': True, 'search': 'nobody-matches'})).json()
    assert data['total'] == 0 and set(data['segments'].values()) == {0}
    assert (await api.get('/api/customers', params={'segment': 'vip'})).status_code == 422


@pytest.mark.asyncio
async def test_catalog_category_order_groups_products(api):
    session = client_session[0]
    session.add_all([
        m.Category(id=1, name='Рідини', sort_order=2), m.Category(id=2, name='Картриджі', sort_order=1),
        m.Product(id=10, sku='A', name='Яблуко', price=100, stock=1, category_id=1),
        m.Product(id=11, sku='B', name='Без групи', price=100, stock=1),
        m.Product(id=12, sku='C', name='Картридж 1', price=100, stock=1, category_id=2),
        m.Product(id=13, sku='D', name='Абрикос', price=100, stock=1, category_id=1),
    ])
    await session.commit()
    first = (await api.get('/api/catalog/products', params={'paginated': True, 'sort': 'category-asc', 'limit': 2})).json()
    rest = (await api.get('/api/catalog/products', params={'paginated': True, 'sort': 'category-asc', 'limit': 2, 'offset': 2})).json()
    # Картриджі (порядок 1) → Рідини (порядок 2, за назвою) → без категорії в кінці.
    assert [row['id'] for row in first['items'] + rest['items']] == [12, 13, 10, 11]
