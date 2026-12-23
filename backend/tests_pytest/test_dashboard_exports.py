"""CSV-експорт замовлень і клієнтів: фільтри, формат для Excel, захист від формул, лише адміністратор."""
import csv
import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.auth import Principal, require_admin, require_staff
from api.csv_export import cell
from api.routers import customers, orders
from shop import models as m
from shop.entities import OperatorRole as Role, OrderStatus as Status
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
role = [Role.ADMIN]


def admin_only():
    if role[0] not in (Role.SYSADMIN, Role.ADMIN):
        raise HTTPException(403, "Дія доступна лише адміністратору")
    return Principal(login='owner', name='A', role=role[0], operator_id=0)


@pytest_asyncio.fixture
async def api():
    role[0] = Role.ADMIN
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([
            m.User(id=1, tg_id=11, referral_code='U1', first_name='=HYPERLINK("x")', phone='+380671234567',
                   orders_count=2, total_spent=Decimal('1234.5'), created_at=NOW),
            m.User(id=2, tg_id=12, referral_code='U2', first_name='Олена', orders_count=0, is_blocked=True, created_at=NOW),
        ])
        session.add(m.Order(id=1, user_id=1, status=Status.NEW, total=Decimal('250'), contact_name='Іван',
                            contact_phone='+380671234567', created_at=NOW - timedelta(days=1)))
        session.add(m.Order(id=2, user_id=1, status=Status.DONE, total=Decimal('1200.5'), contact_name='Петро',
                            created_at=NOW))
        session.add(m.OrderItem(order_id=2, name='Рідина Манго', price=Decimal('600.25'), qty=2))
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(orders.router, prefix='/api/orders')
        app.include_router(customers.router, prefix='/api/customers')
        app.dependency_overrides[get_repo] = lambda: repo
        app.dependency_overrides[require_staff] = lambda: Principal(login='owner', name='A', role=role[0], operator_id=0)
        app.dependency_overrides[require_admin] = admin_only
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://dashboard.example.test') as client:
            yield client
    await engine.dispose()


def table(response):
    assert response.status_code == 200, response.text
    assert response.headers['content-type'].startswith('text/csv')
    assert response.headers['content-disposition'].startswith('attachment; filename="')
    assert response.content.startswith('\ufeff'.encode())
    return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig')), delimiter=';'))


@pytest.mark.asyncio
async def test_orders_export_follows_filters_and_sort(api):
    rows = table(await api.get('/api/orders/export.csv', params={'sort': 'created-asc'}))
    assert rows[0][:3] == ['№', 'Дата', 'Статус']
    assert [row[0] for row in rows[1:]] == ['1', '2']
    done = rows[2]
    assert done[5] == '1200,50'
    assert 'Рідина Манго × 2' in done[13]
    assert rows[1][4] == "'+380671234567"
    only_new = table(await api.get('/api/orders/export.csv', params={'status': 'new'}))
    assert [row[0] for row in only_new[1:]] == ['1']


@pytest.mark.asyncio
async def test_customers_export_follows_segment_and_neutralises_formulas(api):
    rows = table(await api.get('/api/customers/export.csv'))
    by_id = {row[0]: row for row in rows[1:]}
    assert by_id['1'][1] == '\'=HYPERLINK("x")'
    assert by_id['1'][7] == '1234,50'
    assert by_id['2'][9] == 'так'
    blocked = table(await api.get('/api/customers/export.csv', params={'segment': 'blocked'}))
    assert [row[0] for row in blocked[1:]] == ['2']


@pytest.mark.asyncio
@pytest.mark.parametrize('path', ['/api/orders/export.csv', '/api/customers/export.csv'])
async def test_exports_are_admin_only(api, path):
    role[0] = Role.MANAGER
    assert (await api.get(path)).status_code == 403


def test_cell_formats():
    assert cell(None) == ''
    assert cell(Decimal('5')) == '5,00'
    assert cell('-1+2') == "'-1+2"
    assert cell('@SUM(A1)') == "'@SUM(A1)"
    assert cell('звичайний текст') == 'звичайний текст'
    assert cell(datetime(2026, 12, 20, 22, 30, tzinfo=timezone.utc)) == '2026-12-21 00:30'


@pytest.mark.asyncio
async def test_bulk_block_unblock_skips_unchanged_and_missing(api):
    result = (await api.post('/api/customers/bulk', json={'ids': [1, 2, 99, 1], 'action': 'block'})).json()
    assert result == {'changed': [1], 'skipped': [2, 99]}
    rows = (await api.get('/api/customers', params={'segment': 'blocked', 'paginated': True})).json()
    assert sorted(row['id'] for row in rows['items']) == [1, 2]
    result = (await api.post('/api/customers/bulk', json={'ids': [1, 2], 'action': 'unblock'})).json()
    assert result['changed'] == [1, 2]


@pytest.mark.asyncio
async def test_bulk_bonus_is_admin_only_and_positive(api):
    assert (await api.post('/api/customers/bulk', json={'ids': [1], 'action': 'bonus'})).status_code == 422
    assert (await api.post('/api/customers/bulk', json={'ids': [1], 'action': 'bonus', 'bonus_delta': '-5'})).status_code == 422
    ok = await api.post('/api/customers/bulk', json={'ids': [1, 2], 'action': 'bonus', 'bonus_delta': '50', 'bonus_reason': 'подарунок'})
    assert ok.json()['changed'] == [1, 2]
    balances = {row['id']: row['bonus_balance'] for row in (await api.get('/api/customers')).json()}
    assert float(balances[1]) == 50 and float(balances[2]) == 50
    role[0] = Role.MANAGER
    assert (await api.post('/api/customers/bulk', json={'ids': [1], 'action': 'bonus', 'bonus_delta': '5'})).status_code == 403
    assert (await api.post('/api/customers/bulk', json={'ids': [1], 'action': 'block'})).status_code == 200


@pytest.mark.asyncio
async def test_bulk_rejects_empty_and_oversized_selection(api):
    assert (await api.post('/api/customers/bulk', json={'ids': [], 'action': 'block'})).status_code == 422
    assert (await api.post('/api/customers/bulk', json={'ids': list(range(1, 202)), 'action': 'block'})).status_code == 422
