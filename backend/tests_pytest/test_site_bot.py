"""Усі посилання сайту на Telegram ведуть на бота, обраного в налаштуваннях."""
from __future__ import annotations

import time

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import auth
from api.routers import settings as settings_router, site as site_router
from shop import bots, models as m
from shop.config import settings
from shop.entities import OperatorRole as Role
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository
from shop.services import shop_settings

MAIN = '111111:main-token'
EXTRA = bots.BotProfile(bot_id=222222, token='222222:x', username='vapora_sales_bot', title='Продажі',
                        miniapp_short_name='shop')
PLAIN = bots.BotProfile(bot_id=333333, token='333333:x', username='vapora_plain_bot')


@pytest_asyncio.fixture
async def env(monkeypatch):
    monkeypatch.setattr(settings, 'jwt_secret', 'unit-test-secret-' * 4)
    monkeypatch.setattr(settings, 'dashboard_login', 'root')
    monkeypatch.setattr(settings, 'bot_token', MAIN)
    shop_settings.invalidate_cache()
    bots.reset()
    # Реєстр уже «прочитано»: refresh у запитах не піде в базу й не затре профілі.
    monkeypatch.setattr(bots, '_extras', (EXTRA, PLAIN))
    monkeypatch.setattr(bots, '_loaded_at', time.monotonic() + 3600)
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        repo = SqlRepository(session)
        await shop_settings.save_shop_settings(repo, {'bot_username': 'elfarshop_bot'})
        app = FastAPI()
        app.include_router(site_router.public, prefix='/api/public')
        app.include_router(settings_router.router, prefix='/api/settings')
        app.dependency_overrides[get_repo] = lambda: repo
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
            yield http
    await engine.dispose()
    shop_settings.invalidate_cache()
    bots.reset()


def admin():
    return {'Authorization': 'Bearer ' + auth.create_token('root', Role.SYSADMIN, 0)}


async def contacts(http):
    shop_settings.invalidate_cache()
    return (await http.get('/api/public/site-config')).json()['contacts']


@pytest.mark.asyncio
async def test_site_links_follow_the_bot_chosen_in_settings(env):
    # За замовчуванням — основний бот і його Named Mini App.
    first = await contacts(env)
    assert first['bot'] == 'https://t.me/elfarshop_bot' and first['miniapp'] == 'https://t.me/elfarshop_bot/elfar'

    data = (await env.get('/api/settings', headers=admin())).json()
    assert data['site_bot_id'] == 0
    assert data['site_bot_options'] == [
        {'id': 0, 'label': 'Основний бот @elfarshop_bot'},
        {'id': 222222, 'label': 'Продажі @vapora_sales_bot'},
        {'id': 333333, 'label': '@vapora_plain_bot'},
    ]

    assert (await env.put('/api/settings', json={'site_bot_id': 222222}, headers=admin())).status_code == 200
    chosen = await contacts(env)
    assert chosen['bot'] == 'https://t.me/vapora_sales_bot' and chosen['miniapp'] == 'https://t.me/vapora_sales_bot/shop'

    # Бот без короткої назви Mini App — головний Mini App бота.
    assert (await env.put('/api/settings', json={'site_bot_id': 333333}, headers=admin())).status_code == 200
    plain = await contacts(env)
    assert plain['bot'] == 'https://t.me/vapora_plain_bot' and plain['miniapp'] == 'https://t.me/vapora_plain_bot?startapp'

    # Неіснуючого чи вимкненого бота обрати не можна.
    refused = await env.put('/api/settings', json={'site_bot_id': 999999}, headers=admin())
    assert refused.status_code == 422

    # Обраного бота вимкнули — сайт веде на основного, а не в нікуди.
    bots._extras = (EXTRA,)
    fallback = await contacts(env)
    assert fallback['bot'] == 'https://t.me/elfarshop_bot' and fallback['miniapp'] == 'https://t.me/elfarshop_bot/elfar'

    assert (await env.put('/api/settings', json={'site_bot_id': 0}, headers=admin())).status_code == 200
    assert (await contacts(env))['bot'] == 'https://t.me/elfarshop_bot'
