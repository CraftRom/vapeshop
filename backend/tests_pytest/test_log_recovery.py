"""Recovery after a rejected key, rate limit, or Redis disconnect."""
import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import redis.asyncio as redis
from redis import exceptions
from starlette.responses import Response

from api.request_log import RequestLogMiddleware
from api.routers.shop import _directory_error
from shop.services import novaposhta as np, realtime


@pytest.fixture
def directory(monkeypatch, tmp_path):
    monkeypatch.setattr(np, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(np, '_alert_key_problem', Mock())
    monkeypatch.setattr(np, 'time', SimpleNamespace(monotonic=lambda: 100, time=lambda: 100))
    np.reset_cache()
    yield
    np.reset_cache()


@pytest.mark.asyncio
async def test_key_pause_stops_all_variants_and_recovers(directory, monkeypatch):
    post = AsyncMock(side_effect=[{'success': True, 'data': []},
                                  {'success': False, 'errors': 'API key expired secret-value'},
                                  {'success': True, 'data': []}, {'success': True, 'data': []}])
    monkeypatch.setattr(np, '_post', post)
    with pytest.raises(np.NovaPoshtaKeyRejected) as err:
        await np.warehouses('secret-value', 'city', 'settlement', '42')
    response = _directory_error(err.value)
    assert response.status_code == 503 and response.headers['Retry-After'] == '300'
    assert 'secret-value' not in str(err.value) and 'вручну' in response.detail
    with pytest.raises(np.NovaPoshtaKeyRejected):
        await np._call('secret-value', 'Address', 'searchSettlements', {})
    assert post.await_count == 2
    await np._call('other-key', 'Address', 'searchSettlements', {})
    np.time.monotonic = lambda: 401
    await np._call('secret-value', 'Address', 'searchSettlements', {})
    assert post.await_count == 4


@pytest.mark.asyncio
@pytest.mark.parametrize('seconds,expected_calls,delay', [('0.5', 3, 3), ('12', 1, 12)])
async def test_rate_limit_shared_between_methods(directory, monkeypatch, seconds, expected_calls, delay):
    post = AsyncMock(return_value={'success': False, 'errors': [f'To many requests. Try again after {seconds} seconds']})
    monkeypatch.setattr(np, '_post', post)
    monkeypatch.setattr(np, 'asyncio', SimpleNamespace(sleep=AsyncMock()))
    for method in ('searchSettlements', 'getWarehouses'):
        with pytest.raises(np.NovaPoshtaUnavailable) as err:
            await np._call('key-a', 'Address', method, {})
        assert err.value.retry_after == delay
    assert post.await_count == expected_calls


@pytest.mark.asyncio
@pytest.mark.parametrize('path,redirect,level', [
    ('/api/public/seo/exists', True, logging.INFO),
    ('/api/public/seo/exists', False, logging.WARNING),
    ('/api/auth/session', True, logging.WARNING),
])
async def test_only_nginx_redirect_is_expected(path, redirect, level, caplog):
    caplog.set_level(logging.INFO, logger='api.request')
    response = Response(status_code=401, headers={'X-Seo-Redirect': '/shop'} if redirect else {})
    scope = {'type': 'http', 'path': path, 'headers': [], 'method': 'GET', 'query_string': b''}
    await RequestLogMiddleware(response)(scope, AsyncMock(), AsyncMock())
    assert [(record.status, record.levelno) for record in caplog.records
            if getattr(record, 'event', '') == 'http.request'] == [(401, level)]


@pytest.mark.asyncio
async def test_fallback_receives_local_then_rejoins_redis(monkeypatch):
    monkeypatch.setattr(realtime, '_redis_url', lambda: 'redis://127.0.0.1')
    monkeypatch.setattr(realtime, 'RECONNECT_SECONDS', 0)
    sub = AsyncMock()
    sub.subscribe.side_effect = [exceptions.ConnectionError(), None]
    sub.get_message.return_value = {'data': '{"orderId":20}'}
    client = AsyncMock()
    client.pubsub = Mock(return_value=sub)
    client.publish.side_effect = [exceptions.TimeoutError(), 1]
    monkeypatch.setattr(redis, 'from_url', Mock(return_value=client))
    stream = realtime.subscribe_order_events()
    waiting = asyncio.create_task(anext(stream))
    async with asyncio.timeout(2):
        while not realtime._local_subscribers:
            await asyncio.sleep(0.001)
    sub.aclose.assert_awaited_once()
    client.aclose.assert_awaited_once()
    await realtime.publish_support_changed(7)
    assert (await asyncio.wait_for(waiting, 1))['threadId'] == 7
    assert client.publish.await_count == 2
    assert client.publish.await_args_list[0] == client.publish.await_args_list[1]
    assert next(iter(realtime._local_subscribers)).empty()
    assert await asyncio.wait_for(anext(stream), 1) == {'orderId': 20}
    assert not realtime._local_subscribers
    await stream.aclose()
    assert sub.aclose.await_count == 2 and client.aclose.await_count == 3


@pytest.mark.asyncio
async def test_redis_auth_error_not_retried_or_exposed(monkeypatch, caplog):
    monkeypatch.setattr(realtime, '_redis_url', lambda: 'redis://127.0.0.1')
    client = AsyncMock()
    client.publish.side_effect = exceptions.AuthenticationError('sensitive')
    monkeypatch.setattr(redis, 'from_url', Mock(return_value=client))
    await realtime.publish_order_changed(11)
    client.publish.assert_awaited_once()
    client.aclose.assert_awaited_once()
    assert 'sensitive' not in caplog.text
    assert any(getattr(record, 'event', '') == 'realtime.publish.failed' for record in caplog.records)


def test_unwritable_cache_retries_after_pause(directory, monkeypatch, caplog):
    original = np.sqlite3.connect
    connect = Mock(side_effect=PermissionError('read only'))
    monkeypatch.setattr(np.sqlite3, 'connect', connect)
    for _ in range(3):
        assert np._disk_cache('scope:streets:city') is None
    connect.assert_called_once()
    assert 'disk_cache_error' in caplog.text
    np.time.monotonic = lambda: 125
    monkeypatch.setattr(np.sqlite3, 'connect', original)
    value = {'items': [], 'has_more': False}
    np._disk_cache('scope:streets:city', value)
    assert np._disk_cache('scope:streets:city') == (0, value)


@pytest.mark.asyncio
async def test_maintenance_job_heartbeat_survives_write_failure(monkeypatch):
    from maintenance import __main__ as worker

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    calls = []

    def heartbeat():
        calls.append(True)
        if len(calls) == 1:
            raise OSError('disk unavailable')
        loop.call_soon_threadsafe(stop.set)

    store = SimpleNamespace(heartbeat=heartbeat)
    failure = Mock()
    monkeypatch.setattr(worker, 'log_failure', failure)
    await asyncio.wait_for(worker.job_pulse(store, stop, interval=0.01), 2)
    failure.assert_called_once()
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_failed_volume_does_not_disable_destination_checks_on_new_volume(directory, monkeypatch, tmp_path):
    first = tmp_path / 'first'
    first.mkdir()
    (first / 'cache').write_text('unavailable')
    monkeypatch.setattr(np, 'DATA_ROOT', first)
    np._disk_cache('scope:streets:old')
    monkeypatch.setattr(np, 'DATA_ROOT', tmp_path / 'second')
    post = AsyncMock(return_value={'success': True, 'data': [
        {'Ref': 'wh1', 'Number': '1', 'CityRef': 'kyiv', 'Description': 'Відділення №1'}
    ]})
    monkeypatch.setattr(np, '_post', post)
    await np.warehouses('key-a', 'kyiv')
    np._cache.clear()
    assert await np.cached_warehouse_city('key-a', 'wh1') == 'kyiv'
    assert await np.cached_warehouse_city('key-b', 'wh1') is None
