"""Керування ENV з панелі: доступ, підтвердження паролем, секрети, конфлікти, відкат."""
from __future__ import annotations

import json
import os

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import auth
from api.routers import settings as settings_router
from shop import env_store, models as m
from shop.config import Settings, settings
from shop.entities import OperatorRole as Role
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository
from shop.services import login_guard
from shop.services.passwords import hash_password

PASSWORD = 'root-password-2026'
BOT = '123456789:' + 'A' * 35


@pytest_asyncio.fixture
async def http(monkeypatch, tmp_path):
    monkeypatch.setenv('ELFAR_ENV_DIR', str(tmp_path / 'env'))
    monkeypatch.delenv('ENV_OVERRIDES_DISABLED', raising=False)
    monkeypatch.delenv('ELFAR_SUPERVISED', raising=False)
    monkeypatch.setattr(settings, 'jwt_secret', 'unit-test-secret-' * 4)
    monkeypatch.setattr(settings, 'dashboard_login', 'root')
    monkeypatch.setattr(settings, 'dashboard_password', PASSWORD)
    monkeypatch.setattr(settings, 'bot_token', BOT)
    login_guard.reset()
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add(m.Operator(id=7, login='boss', name='Адмін', role=Role.ADMIN,
                               password_hash=hash_password('boss-password-1')))
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(settings_router.router, prefix='/api/settings')
        app.dependency_overrides[get_repo] = lambda: repo
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            yield client
    await engine.dispose()
    login_guard.reset()




def root():
    return {'Authorization': 'Bearer ' + auth.create_token('root', Role.SYSADMIN, 0)}


def boss():
    return {'Authorization': 'Bearer ' + auth.create_token('boss', Role.ADMIN, 7)}


async def state(http):
    response = await http.get('/api/settings/env', headers=root())
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_only_sysadmin_sees_env(http):
    assert (await http.get('/api/settings/env', headers=boss())).status_code == 403
    assert (await http.get('/api/settings/env')).status_code in (401, 403)
    data = await state(http)
    items = {i['key']: i for i in data['items']}
    # Кожна змінна конфігу є в панелі
    # … і кожна змінна, яку код читає напряму з оточення (журнал, вхід, промосторінки)
    from shop import env_catalog
    assert set(items) == {name.upper() for name in Settings.model_fields} | {n.upper() for n in env_catalog.EXTRA}
    assert {g['id'] for g in data['groups']} >= {i['group'] for i in items.values()}
    # Секрети не повертаються — лише «задано»
    assert items['BOT_TOKEN']['value'] is None and items['BOT_TOKEN']['set'] is True
    assert BOT not in json.dumps(data) and PASSWORD not in json.dumps(data)
    assert items['DATABASE_URL']['locked'] and items['DATA_ENCRYPTION_KEY']['locked']


@pytest.mark.asyncio
async def test_write_requires_password_and_locks_after_failures(http, monkeypatch):
    monkeypatch.setenv('LOGIN_MAX_ATTEMPTS', '3')
    revision = (await state(http))['revision']
    body = {'password': 'wrong', 'revision': revision, 'set': {'log_level': 'DEBUG'}}
    for _ in range(3):
        assert (await http.put('/api/settings/env', json=body, headers=root())).status_code == 403
    body['password'] = PASSWORD
    # Після серії помилок навіть правильний пароль не приймається до розблокування
    assert (await http.put('/api/settings/env', json=body, headers=root())).status_code == 429
    assert not (env_store.env_dir() / 'overrides.json').exists()


@pytest.mark.asyncio
async def test_admin_cannot_write_even_with_password(http):
    revision = (await state(http))['revision']
    response = await http.put('/api/settings/env', headers=boss(), json={
        'password': 'boss-password-1', 'revision': revision, 'set': {'log_level': 'DEBUG'}})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_write_validate_conflict_and_rollback(http):
    revision = (await state(http))['revision']
    put = lambda body: http.put('/api/settings/env', headers=root(), json={'password': PASSWORD, **body})

    # Перенос рядка (спроба дописати чужу змінну), заблоковані й невідомі ключі
    for bad in ({'shop_name': 'X\nBOT_TOKEN=evil'}, {'database_url': 'postgresql://x'},
                {'nope': '1'}, {'dashboard_idle_minutes': 1}, {'jwt_secret': 'short'}):
        response = await put({'revision': revision, 'set': bad})
        assert response.status_code == 422, (bad, response.text)

    response = await put({'revision': revision, 'set': {'log_level': 'DEBUG', 'quiet_hours_enabled': False},
                          'generate': ['cron_secret']})
    assert response.status_code == 200, response.text
    data = response.json()
    items = {i['key']: i for i in data['items']}
    assert items['LOG_LEVEL']['value'] == 'DEBUG' and items['LOG_LEVEL']['source'] == 'panel'
    assert items['LOG_LEVEL']['pending'] and 'LOG_LEVEL' in data['pending']
    assert items['CRON_SECRET']['set'] and items['CRON_SECRET']['value'] is None
    stored = json.loads((env_store.env_dir() / 'overrides.json').read_text())['values']
    assert len(stored['cron_secret']) >= 40 and stored['quiet_hours_enabled'] == 'false'
    assert oct(os.stat(env_store.env_dir() / 'overrides.json').st_mode & 0o777) == '0o600'
    # Значення не потрапляють у журнал
    assert stored['cron_secret'] not in (env_store.env_dir() / 'journal.jsonl').read_text()

    # Стара ревізія — конфлікт, а не тихий перезапис
    assert (await put({'revision': revision, 'set': {'log_level': 'ERROR'}})).status_code == 409

    # null повертає значення з .env
    response = await put({'revision': data['revision'], 'set': {'log_level': None}})
    assert {i['key']: i for i in response.json()['items']}['LOG_LEVEL']['source'] != 'panel'

    rolled = await http.post('/api/settings/env/rollback', headers=root(),
                             json={'password': PASSWORD, 'revision': response.json()['revision']})
    assert rolled.status_code == 200, rolled.text
    assert {i['key']: i for i in rolled.json()['items']}['LOG_LEVEL']['value'] == 'DEBUG'
    assert [row['action'] for row in rolled.json()['history']][:2] == ['rolled_back', 'changed']


@pytest.mark.asyncio
async def test_overrides_win_over_environment_and_can_be_disabled(http, monkeypatch):
    revision = (await state(http))['revision']
    await http.put('/api/settings/env', headers=root(), json={
        'password': PASSWORD, 'revision': revision, 'set': {'shop_name': 'З панелі'}})
    monkeypatch.setenv('SHOP_NAME', 'З оточення')
    assert Settings().shop_name == 'З панелі'
    monkeypatch.setenv('ENV_OVERRIDES_DISABLED', '1')
    assert Settings().shop_name == 'З оточення'


@pytest.mark.asyncio
async def test_apply_without_supervisor_explains_manual_restart(http):
    response = await http.post('/api/settings/env/apply', headers=root(), json={'password': PASSWORD})
    assert response.status_code == 200
    assert response.json()['restarting'] is False
    assert not env_store.restart_due(0)


def test_restart_request_is_seen_by_workers(tmp_path, monkeypatch):
    monkeypatch.setenv('ELFAR_ENV_DIR', str(tmp_path))
    assert not env_store.restart_due()
    env_store.request_restart('root')
    assert env_store.restart_due(started_at=0)
    killed = []
    from shop import worker_health
    monkeypatch.setattr(worker_health, '_restarting', False)
    monkeypatch.setattr(os, 'kill', lambda pid, sig: killed.append(sig))
    monkeypatch.setattr(env_store, 'STARTED_AT', 0)
    # Без нагляду Docker процес не зупиняємо — його ніхто б не підняв
    assert worker_health.restart_if_requested('bot') is False
    monkeypatch.setenv('ELFAR_SUPERVISED', '1')
    assert worker_health.restart_if_requested('bot') is True
    assert worker_health.restart_if_requested('bot') is False and len(killed) == 1



@pytest.mark.asyncio
async def test_extra_variables_and_bot_check(http, monkeypatch):
    """Змінні поза Settings — так само з панелі; перевірка бота лише для sysadmin."""
    for key in ('PROMO_CONTROLLER_TOKEN', 'ALERTS'):
        monkeypatch.delenv(key, raising=False)
    revision = (await state(http))['revision']
    response = await http.put('/api/settings/env', headers=root(), json={
        'password': PASSWORD, 'revision': revision,
        'set': {'promo_controller_token': 'promo-secret-token', 'alerts': False, 'login_max_attempts': 7}})
    assert response.status_code == 200, response.text
    items = {i['key']: i for i in response.json()['items']}
    assert items['PROMO_CONTROLLER_TOKEN']['value'] is None and items['PROMO_CONTROLLER_TOKEN']['set']
    assert items['ALERTS']['value'] is False and items['LOGIN_MAX_ATTEMPTS']['value'] == '7'
    assert 'promo-secret-token' not in response.text
    stored = json.loads((env_store.env_dir() / 'overrides.json').read_text())['values']
    assert stored['alerts'] == '0', 'журнал чекає саме «0»'
    assert items['SHOP_NAME']['shadowed'] is False

    assert (await http.post('/api/settings/env/check-bot', json={'token': 'x'}, headers=boss())).status_code == 403
    response = await http.post('/api/settings/env/check-bot', json={'token': 'not-a-token'}, headers=root())
    assert response.status_code == 422 and 'BotFather' in response.text


@pytest.mark.asyncio
async def test_value_saved_in_shop_settings_is_marked_shadowed(http):
    """ENV-значення, перекрите сторінкою «Налаштування», панель позначає."""
    from shop.services.shop_settings import save_shop_settings
    repo = http._transport.app.dependency_overrides[get_repo]()
    await save_shop_settings(repo, {'shop_name': 'ELFAR'})
    items = {i['key']: i for i in (await state(http))['items']}
    assert items['SHOP_NAME']['shadowed'] is True and items['LOG_LEVEL']['shadowed'] is False
