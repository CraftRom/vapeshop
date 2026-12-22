"""Smoke-тест після деплою: deploy/smoke.sh, deploy/smoke.py і shop.release_check."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shop import release_check
from shop.services import novaposhta as np

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / 'deploy'


def load_smoke():
    spec = importlib.util.spec_from_file_location('smoke', DEPLOY / 'smoke.py')
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(DEPLOY))
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------- обвʼязка деплою

def test_smoke_script_is_valid_bash_and_runs_after_deploy():
    subprocess.run(['bash', '-n', str(DEPLOY / 'smoke.sh')], check=True)
    deploy = (DEPLOY / 'deploy.sh').read_text()
    final = deploy.index('Фінальний API health: OK')
    call = deploy.index('bash ./smoke.sh')
    assert call > final, 'smoke-тест має йти після фінальної перевірки API'
    # Збій smoke не відкочує реліз і не обриває deploy.sh (set -e).
    assert 'bash ./smoke.sh ||' in deploy
    script = (DEPLOY / 'smoke.sh').read_text()
    assert 'python -m shop.release_check' in script and 'alert ' in script


def test_release_check_is_runnable_module():
    assert release_check.main and (ROOT / 'backend' / 'shop' / 'release_check.py').is_file()


# -------------------------------------------------------------- журнал API

def write_log(path, records):
    path.write_text('\n'.join(json.dumps(r) for r in records) + '\nне json\n')


def test_recent_server_errors_counts_only_fresh_5xx(tmp_path):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    fresh, old = (now - timedelta(minutes=3)).isoformat(), (now - timedelta(hours=2)).isoformat()
    log = tmp_path / 'api.log'
    write_log(log, [
        {'time': fresh, 'status': '502', 'path': '/api/shop/delivery/cities'},
        {'time': fresh, 'status': '502', 'path': '/api/shop/delivery/cities'},
        {'time': fresh, 'status': '500', 'path': '/api/orders'},
        {'time': fresh, 'status': '404', 'path': '/missing'},
        {'time': old, 'status': '500', 'path': '/api/old'},
        {'time': 'не дата', 'status': '500', 'path': '/api/bad'},
    ])
    errors = release_check.recent_server_errors(log, now=now)
    assert errors == Counter({'502 /api/shop/delivery/cities': 2, '500 /api/orders': 1})


def test_server_errors_are_a_warning_not_a_failure(tmp_path, monkeypatch):
    log = tmp_path / 'api.log'
    write_log(log, [{'time': datetime.now(timezone.utc).isoformat(), 'status': '500', 'path': '/api/x'}])
    [(level, text)] = release_check.check_server_errors(log)
    assert level == 'WARN' and '500 /api/x ×1' in text
    [(level, _)] = release_check.check_server_errors(tmp_path / 'немає.log')
    assert level == 'OK'


# ------------------------------------------------------------- Нова пошта

class FakeRepo:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def patch_key(monkeypatch, key):
    from shop.repo import factory
    from shop.services import shop_settings

    class Shop:
        novaposhta_api_key = key

    async def settings(repo):
        return Shop()

    monkeypatch.setattr(factory, 'open_repo', FakeRepo)
    monkeypatch.setattr(shop_settings, 'get_shop_settings', settings)


@pytest.mark.asyncio
async def test_novaposhta_without_key_only_warns(monkeypatch):
    patch_key(monkeypatch, '')
    assert [level for level, _ in await release_check.check_novaposhta()] == ['WARN']


@pytest.mark.asyncio
async def test_novaposhta_rejected_key_fails(monkeypatch):
    patch_key(monkeypatch, 'key')

    async def rejected(key, query):
        raise np.NovaPoshtaRejected('Нова пошта відмовила: API key expired')

    monkeypatch.setattr(np, 'search_settlements', rejected)
    [(level, text)] = await release_check.check_novaposhta()
    assert level == 'FAIL' and 'API key expired' in text


@pytest.mark.asyncio
async def test_novaposhta_answering_directory_is_ok(monkeypatch):
    patch_key(monkeypatch, 'key')

    async def found(key, query):
        return [object()]

    monkeypatch.setattr(np, 'search_settlements', found)
    assert [level for level, _ in await release_check.check_novaposhta()] == ['OK']


# ---------------------------------------------------------------- готовність

@pytest.mark.asyncio
async def test_readiness_problems_fail_after_waiting(monkeypatch):
    from api.routers import system
    from shop.repo import factory

    calls = []

    async def report(repo):
        calls.append(1)
        return {'ready': False, 'build': 'b1', 'problems': ['Telegram-бот: не запущено']}

    monkeypatch.setattr(factory, 'open_repo', FakeRepo)
    monkeypatch.setattr(system, 'readiness_report', report)
    result = await release_check.check_readiness(wait=0.05, poll=0.01)
    assert result == [('FAIL', 'готовність: Telegram-бот: не запущено')]
    assert len(calls) >= 2, 'готовність перепитується, поки воркери стартують'


@pytest.mark.asyncio
async def test_readiness_ok(monkeypatch):
    from api.routers import system
    from shop.repo import factory

    async def report(repo):
        return {'ready': True, 'build': 'b2', 'problems': []}

    monkeypatch.setattr(factory, 'open_repo', FakeRepo)
    monkeypatch.setattr(system, 'readiness_report', report)
    [(level, text)] = await release_check.check_readiness(wait=0, poll=0)
    assert level == 'OK' and 'b2' in text


# ------------------------------------------------------------ smoke.py (хост)

def fake_get(routes):
    def get(host, path):
        status, kind, body = routes.get((host, path), (404, 'text/html', b''))
        return status, {'content-type': kind}, body
    return get


SITE_OK = {
    ('vapora.test', '/api/public/catalog'): (200, 'application/json', json.dumps({'products': [{'id': 7}]}).encode()),
    ('vapora.test', '/api/public/products/7'): (200, 'application/json', b'{}'),
    ('vapora.test', '/contacts'): (200, 'text/html', b'<div id="root"></div>'),
    ('vapora.test', '/delivery'): (200, 'text/html', b'<div id="root"></div>'),
    ('vapora.test', '/catalog'): (200, 'text/html', b'<div id="root"></div>'),
    ('vapora.test', '/favicon.ico'): (200, 'image/x-icon', b''),
    ('vapora.test', '/site.webmanifest'): (200, 'application/octet-stream', b''),
    ('vapora.test', '/api/web/session'): (200, 'application/json', b'{}'),
    ('shop.test', '/'): (200, 'text/html', '<title>Панель магазину</title>'.encode()),
    ('shop.test', '/api/auth/session'): (401, 'application/json', b'{}'),
    ('shop.test', '/app/'): (200, 'text/html', b'<div id="root"></div>'),
}


def test_smoke_site_panel_and_miniapp_pass():
    smoke = load_smoke()
    report = smoke.Report()
    smoke.check_site(report, fake_get(SITE_OK), 'vapora.test')
    smoke.check_panel_and_miniapp(report, fake_get(SITE_OK), 'shop.test')
    assert not report.failed, report.lines
    assert len(report.lines) == 11


def test_smoke_reports_missing_favicon_and_empty_catalog():
    smoke = load_smoke()
    routes = dict(SITE_OK)
    routes.pop(('vapora.test', '/favicon.ico'))
    report = smoke.Report()
    smoke.check_site(report, fake_get(routes), 'vapora.test')
    assert ('FAIL', 'сайт: /favicon.ico: HTTP 404') in report.lines

    routes[('vapora.test', '/api/public/catalog')] = (200, 'application/json', b'{"products": []}')
    report = smoke.Report()
    smoke.check_site(report, fake_get(routes), 'vapora.test')
    assert report.lines == [('FAIL', 'сайт: каталог із товарами: HTTP 200, товарів 0')]


def test_smoke_panel_5xx_fails():
    smoke = load_smoke()
    routes = dict(SITE_OK)
    routes[('shop.test', '/api/auth/session')] = (502, 'text/html', b'')
    report = smoke.Report()
    smoke.check_panel_and_miniapp(report, fake_get(routes), 'shop.test')
    assert ('FAIL', 'панель: API сесії відповідає 401 без входу: HTTP 502') in report.lines


def test_smoke_containers(monkeypatch):
    smoke = load_smoke()
    rows = [{'Service': s, 'State': 'running', 'Health': 'healthy'} for s in smoke.CORE]
    rows = [r for r in rows if r['Service'] != 'bot']
    rows += [{'Service': 'bot', 'State': 'running', 'Health': 'unhealthy'},
             {'Service': 'migrate', 'State': 'exited', 'Health': ''},
             {'Service': 'promo-controller', 'State': 'exited', 'Health': ''}]
    rows = [r for r in rows if r['Service'] != 'redis']

    class Done:
        stdout = '\n'.join(json.dumps(r) for r in rows)

    monkeypatch.setattr(smoke.subprocess, 'run', lambda *a, **k: Done())
    report = smoke.Report()
    smoke.check_containers(report, ['docker', 'compose'])
    assert ('FAIL', 'контейнер bot: running unhealthy') in report.lines
    assert ('WARN', 'контейнер promo-controller: exited') in report.lines
    assert ('FAIL', 'контейнер redis: не створений') in report.lines
    assert not any('migrate' in text for _, text in report.lines)
