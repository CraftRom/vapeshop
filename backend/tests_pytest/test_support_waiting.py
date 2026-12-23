"""Підтримка: скільки клієнт чекає відповіді (waiting_since) і лічильник «чекають відповіді»."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.auth import Principal, require_staff
from api.routers import support
from shop import models as m
from shop.entities import OperatorRole as Role
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository

T0 = datetime(2026, 12, 20, 10, tzinfo=timezone.utc)


def msg(thread, direction, minutes):
    return m.SupportMessage(thread_id=thread, user_id=thread, direction=direction, text='…',
                            created_at=T0 + timedelta(minutes=minutes))


@pytest_asyncio.fixture
async def api():
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([m.User(id=i, tg_id=10 + i, referral_code=f'U{i}') for i in range(1, 5)])
        # Одне відкрите звернення на клієнта — тому кожне звернення в окремого клієнта.
        session.add_all([m.SupportThread(id=i, user_id=i, status='closed' if i == 4 else 'open',
                                         last_message_at=T0 + timedelta(minutes=i)) for i in range(1, 5)])
        session.add_all([
            # 1: клієнт написав двічі, відповіді немає — чекає з першого повідомлення.
            msg(1, 'in', 0), msg(1, 'in', 5),
            # 2: менеджер відповів — не чекає.
            msg(2, 'in', 0), msg(2, 'out', 3),
            # 3: відповіли, але клієнт знову написав — чекає з нового повідомлення.
            msg(3, 'in', 0), msg(3, 'out', 2), msg(3, 'in', 30), msg(3, 'in', 40),
            # 4: закрите звернення не рахується, навіть без відповіді.
            msg(4, 'in', 0),
        ])
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(support.router, prefix='/api/support')
        app.dependency_overrides[get_repo] = lambda: repo
        app.dependency_overrides[require_staff] = lambda: Principal(login='owner', name='A', role=Role.SYSADMIN, operator_id=0)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://dashboard.example.test') as client:
            yield client
    await engine.dispose()


def at(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).replace(tzinfo=timezone.utc) if value else None


@pytest.mark.asyncio
async def test_waiting_since_is_first_client_message_after_last_reply(api):
    rows = {row['id']: row for row in (await api.get('/api/support', params={'status': 'all'})).json()}
    assert at(rows[1]['waiting_since']) == T0
    assert rows[2]['waiting_since'] is None
    assert at(rows[3]['waiting_since']) == T0 + timedelta(minutes=30)
    assert rows[4]['waiting_since'] is None


@pytest.mark.asyncio
async def test_stats_count_threads_awaiting_reply(api):
    stats = (await api.get('/api/support/stats')).json()
    assert stats['awaiting'] == 2
    assert stats['open'] == 3


@pytest.mark.asyncio
async def test_overview_attention_counts(api):
    from shop.services.commerce_workspace import attention
    repo = api._transport.app.dependency_overrides[get_repo]()
    result = await attention(repo)
    assert result['support_awaiting'] == 2
    assert at(result['support_oldest'].isoformat()) == T0
    assert result['reviews_pending'] == 0
