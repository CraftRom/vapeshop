"""Графік підтримки (два рядки) і відправок замовлень для сайту та Mini App."""
from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import auth
from api.routers import settings as settings_router, site as site_router
from api.schemas import ShopSettingsIn
from shop import models as m
from shop.config import settings
from shop.entities import OperatorRole as Role
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository
from shop.services import legal, schedule, shop_settings


@pytest_asyncio.fixture
async def env(monkeypatch):
    monkeypatch.setattr(settings, 'jwt_secret', 'unit-test-secret-' * 4)
    monkeypatch.setattr(settings, 'dashboard_login', 'root')
    shop_settings.invalidate_cache()
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(site_router.public, prefix='/api/public')
        app.include_router(settings_router.router, prefix='/api/settings')
        app.dependency_overrides[get_repo] = lambda: repo
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
            yield http, repo
    await engine.dispose()
    shop_settings.invalidate_cache()


def admin():
    return {'Authorization': 'Bearer ' + auth.create_token('root', Role.SYSADMIN, 0)}


async def site_config(http):
    shop_settings.invalidate_cache()
    return (await http.get('/api/public/site-config')).json()


def test_slots_are_normalized_and_checked():
    payload = ShopSettingsIn(shipping_weekdays='11:00-12:00,18:00 — 19:00', shipping_weekend=' 16:00–17:00 ',
                             shipping_cutoff_weekdays='18:00', shipping_cutoff_weekend='')
    assert payload.shipping_weekdays == '11:00–12:00, 18:00–19:00'
    assert payload.shipping_weekend == '16:00–17:00'
    assert payload.shipping_cutoff_weekend == ''
    for bad in ('16-17', '18:00–11:00', '25:00–26:00', '1:00–2:00, ' * 4 + '9:00–10:00'):
        with pytest.raises(ValueError):
            ShopSettingsIn(shipping_weekend=bad)
    with pytest.raises(ValueError):
        ShopSettingsIn(shipping_cutoff_weekdays='шоста')


@pytest.mark.asyncio
async def test_nothing_shown_until_filled(env):
    http, _ = env
    config = await site_config(http)
    assert config['shipping'] is None
    assert config['contacts']['hours_lines'] == []


@pytest.mark.asyncio
async def test_two_support_lines_and_shipping_reach_site(env):
    http, repo = env
    saved = await http.put('/api/settings', headers=admin(), json={
        'support_hours': 'Пн–Пт: 9:00 - 20:00', 'support_hours_2': 'Сб–Нд: 10:00 - 18:00',
        'shipping_weekdays': '11:00-12:00, 18:00-19:00', 'shipping_weekend': '16:00-17:00',
        'shipping_cutoff_weekdays': '18:00', 'shipping_cutoff_weekend': '16:00'})
    assert saved.status_code == 200, saved.text
    assert saved.json()['shipping_weekdays'] == '11:00–12:00, 18:00–19:00'

    config = await site_config(http)
    assert config['contacts']['hours_lines'] == ['Пн–Пт: 9:00 - 20:00', 'Сб–Нд: 10:00 - 18:00']
    assert config['contacts']['hours'] == 'Пн–Пт: 9:00 - 20:00 · Сб–Нд: 10:00 - 18:00'
    assert config['shipping'] == {'weekdays': ['11:00–12:00', '18:00–19:00'], 'weekend': ['16:00–17:00'],
                                  'cutoff_weekdays': '18:00', 'cutoff_weekend': '16:00'}

    shop = await shop_settings.get_shop_settings(repo)
    assert legal.seller_values(shop)['SUPPORT_HOURS'] == 'Пн–Пт: 9:00 - 20:00; Сб–Нд: 10:00 - 18:00'

    bad = await http.put('/api/settings', headers=admin(), json={'shipping_weekend': '16 17'})
    assert bad.status_code == 422


def test_mini_app_config_carries_the_same_schedule():
    from api.routers.shop import _config

    class User:
        age_confirmed = True

    from dataclasses import replace
    blank = shop_settings.ShopSettings.from_env()
    shop = replace(blank, support_hours='Пн–Пт: 9:00–20:00', support_hours_2='', shipping_weekdays='',
                   shipping_weekend='16:00–17:00', shipping_cutoff_weekdays='', shipping_cutoff_weekend='16:00')
    config = _config(shop, User())
    assert config.support_hours == ['Пн–Пт: 9:00–20:00']
    assert config.shipping == {'weekdays': [], 'weekend': ['16:00–17:00'], 'cutoff_weekdays': '', 'cutoff_weekend': '16:00'}
    assert schedule.shipping(replace(shop, shipping_weekend='', shipping_cutoff_weekend='')) is None
