"""Клієнти в панелі: імʼя й email з Google, пошук за ними, обʼєднана історія сайту й Telegram."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import auth
from api.routers import customers as customers_router
from shop import models as m
from shop.config import settings
from shop.entities import OperatorRole as Role, OrderStatus
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository


@pytest_asyncio.fixture
async def env(monkeypatch):
    monkeypatch.setattr(settings, 'jwt_secret', 'unit-test-secret-' * 4)
    monkeypatch.setattr(settings, 'dashboard_login', 'root')
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    now = datetime.now(timezone.utc)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([
            m.User(id=1, tg_id=-1, referral_code='WEB1'),                      # покупець сайту (Google)
            m.User(id=2, tg_id=555, referral_code='TG2', first_name='Тарас'),  # привʼязаний Telegram-профіль
            m.User(id=3, tg_id=-3, referral_code='WEB3'),                      # гість без Google
            m.User(id=4, tg_id=-4, referral_code='WEB4'),                      # гість, що увійшов через Google (його акаунт злито)
            m.Category(id=1, name='Рідини'), m.Category(id=2, name='Картриджі'),
        ])
        session.add_all([
            m.Product(id=1, sku='P1', name='Рідина 30 мл', name_lower='рідина 30 мл', category_id=1, price=Decimal('600'), stock=5),
            m.Product(id=2, sku='P2', name='Картридж 1 мл', name_lower='картридж 1 мл', category_id=2, price=Decimal('400'), stock=5),
            m.WebsiteAccount(id=1, user_id=1, google_sub='g-1', email='olena@example.com', display_name='Олена Коваль',
                             linked_telegram_user_id=2),
            m.WebsiteAccount(id=3, user_id=3),
        ])
        await session.flush()
        session.add(m.WebsiteAccountUser(account_id=1, user_id=4))
        session.add_all([
            m.Order(id=1, user_id=1, total=Decimal('1200'), business_state='sale', status=OrderStatus.DONE,
                    attribution={'channel': 'elfar_website'}, created_at=now - timedelta(days=30)),
            m.Order(id=2, user_id=2, total=Decimal('400'), business_state='sale', status=OrderStatus.DONE,
                    attribution={'channel': 'telegram_miniapp'}, created_at=now - timedelta(days=10)),
            m.Order(id=3, user_id=4, total=Decimal('999'), business_state='refusal', status=OrderStatus.CANCELLED,
                    attribution={'channel': 'elfar_website'}, created_at=now - timedelta(days=1)),
            m.Order(id=4, user_id=3, total=Decimal('50'), business_state='sale', status=OrderStatus.DONE),
        ])
        session.add_all([
            m.OrderItem(order_id=1, product_id=1, name='Рідина 30 мл', price=Decimal('600'), qty=2),
            m.OrderItem(order_id=2, product_id=2, name='Картридж 1 мл', price=Decimal('400'), qty=1),
            m.OrderItem(order_id=3, product_id=2, name='Картридж 1 мл', price=Decimal('999'), qty=9),
        ])
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(customers_router.router, prefix='/api/customers')
        app.dependency_overrides[get_repo] = lambda: repo
        from shop.db import get_session
        app.dependency_overrides[get_session] = lambda: session
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
            yield http
    await engine.dispose()


@pytest.fixture
def staff():
    return {'Authorization': 'Bearer ' + auth.create_token('root', Role.SYSADMIN, 0)}


@pytest.mark.asyncio
async def test_list_and_card_show_the_name_and_email_from_google(env, staff):
    rows = {r['id']: r for r in (await env.get('/api/customers', headers=staff)).json()}
    assert rows[1]['display_name'] == 'Олена Коваль' and rows[1]['email'] == 'olena@example.com'
    assert rows[1]['google_connected']
    assert rows[2]['display_name'] == 'Олена Коваль', 'привʼязаний Telegram-профіль показує імʼя акаунта'
    assert rows[3]['display_name'] is None and rows[3]['email'] is None and not rows[3]['google_connected']
    card = (await env.get('/api/customers/1', headers=staff)).json()
    assert card['email'] == 'olena@example.com' and card['google_connected']
    patched = (await env.patch('/api/customers/1', headers=staff, json={'is_blocked': True})).json()
    assert patched['is_blocked'] and patched['display_name'] == 'Олена Коваль'


@pytest.mark.asyncio
async def test_search_finds_website_buyers_by_google_name_and_email(env, staff):
    # lower() у SQLite лише для ASCII; PostgreSQL збігається з кирилицею в будь-якому регістрі.
    by_name = (await env.get('/api/customers', params={'search': 'Коваль'}, headers=staff)).json()
    by_email = (await env.get('/api/customers', params={'search': 'OLENA@'}, headers=staff)).json()
    assert {r['id'] for r in by_name} == {1, 2} and {r['id'] for r in by_email} == {1, 2}
    paged = (await env.get('/api/customers', params={'search': 'olena@', 'paginated': True}, headers=staff)).json()
    assert paged['total'] == 2


@pytest.mark.asyncio
async def test_summary_and_orders_cover_every_proven_identity(env, staff):
    data = (await env.get('/api/customers/1/summary', headers=staff)).json()
    stats = data['stats']
    assert data['user_ids'] == [1, 2, 4] and data['telegram_connected'] and data['google_connected']
    assert data['email'] == 'olena@example.com' and data['display_name'] == 'Олена Коваль'
    assert stats['orders'] == 3 and stats['sales'] == 2 and stats['lost'] == 1 and stats['revenue'] == '1600.00'
    assert {c['key']: c['orders'] for c in data['channels']} == {'website': 2, 'miniapp': 1}
    assert {c['key']: c['label'] for c in data['channels']}['website'] == 'Сайт'
    # З будь-якого запису — та сама обʼєднана історія.
    for customer_id in (1, 2, 4):
        page = (await env.get(f'/api/customers/{customer_id}/orders', params={'paginated': True}, headers=staff)).json()
        assert sorted(o['id'] for o in page['items']) == [1, 2, 3] and page['total'] == 3
    guest = (await env.get('/api/customers/3/summary', headers=staff)).json()
    assert guest['user_ids'] == [3] and guest['stats']['revenue'] == '50.00' and not guest['google_connected']
    assert [o['id'] for o in (await env.get('/api/customers/3/orders', headers=staff)).json()] == [4]


@pytest.mark.asyncio
async def test_identity_endpoint_lists_linked_records_only_for_proven_links(env, staff):
    linked = (await env.get('/api/customers/2/identity', headers=staff)).json()
    assert linked['linked'] and linked['user_ids'] == [1, 2, 4]
    assert linked['google_connected'] and linked['telegram_connected'] and linked['email'] == 'olena@example.com'
    guest = (await env.get('/api/customers/3/identity', headers=staff)).json()
    assert guest == {**guest, 'linked': True, 'user_ids': [3], 'google_connected': False, 'email': None}
    assert (await env.get('/api/customers/99/identity', headers=staff)).status_code == 404
    assert (await env.get('/api/customers/1/identity')).status_code in (401, 403)
