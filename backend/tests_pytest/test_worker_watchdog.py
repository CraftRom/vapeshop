"""Scheduler watchdog: the admin channel hears once when a worker goes silent and once when it is back."""
import asyncio
import logging

from shop import alerts, worker_health
from shop.worker_health import DOWN_AFTER_SECONDS, beat, outages


def test_silent_worker_is_reported_once_and_recovery_once(tmp_path):
    seen = {}
    beat('bot', directory=tmp_path, now=1000)
    assert outages(seen, directory=tmp_path, now=1010) == ([], [])
    down, back = outages(seen, directory=tmp_path, now=1000 + DOWN_AFTER_SECONDS + 1)
    assert [w['service'] for w in down] == ['bot'] and back == []
    assert outages(seen, directory=tmp_path, now=1000 + DOWN_AFTER_SECONDS + 120) == ([], []), 'one alert per outage'
    beat('bot', directory=tmp_path, now=2000)
    down, back = outages(seen, directory=tmp_path, now=2001)
    assert down == [] and [w['service'] for w in back] == ['bot']
    assert outages(seen, directory=tmp_path, now=2002) == ([], [])


def test_never_started_worker_is_not_an_outage(tmp_path):
    # No bot token, maintenance profile not deployed: no heartbeat file at all.
    assert outages({}, directory=tmp_path, now=10 ** 6) == ([], [])


def test_short_gap_is_not_an_outage(tmp_path):
    seen = {}
    beat('maintenance', directory=tmp_path, now=1000)
    assert outages(seen, directory=tmp_path, now=1000 + DOWN_AFTER_SECONDS - 1) == ([], [])


def test_scheduler_logs_an_error_per_worker_and_notifies_recovery(tmp_path, monkeypatch):
    import scheduler.__main__ as scheduler
    monkeypatch.setattr(worker_health, 'heartbeat_dir', lambda: tmp_path)
    sent, errors = [], []

    class Log:
        def error(self, message, *args, extra=None):
            errors.append((message % args, extra['alert_key']))

        def warning(self, *args, **kwargs):
            pass
    monkeypatch.setattr(scheduler, 'log', Log())
    monkeypatch.setattr(alerts, 'notify', lambda text, key: sent.append((text, key)))
    seen = {}
    beat('bot', directory=tmp_path, now=0)
    beat('maintenance', directory=tmp_path, now=0)
    scheduler.check_workers(seen)
    assert {key for _, key in errors} == {'worker-down:bot', 'worker-down:maintenance'}
    assert any(text.startswith('Telegram-бот не відповідає') and 'logs --tail=100 bot' in text for text, _ in errors)
    beat('bot', directory=tmp_path)
    scheduler.check_workers(seen)
    assert sent == [('Telegram-бот знову працює.', 'worker-back:bot')]
    assert len(errors) == 2, 'maintenance is still down: no repeated alert'


def test_alert_key_separates_reports_from_one_call_site():
    handler = alerts.TelegramErrorHandler('scheduler')
    record = lambda key: logging.LogRecord('x', logging.ERROR, __file__, 1, 'down', None, None)
    a, b = record('a'), record('b')
    a.alert_key, b.alert_key = 'worker-down:bot', 'worker-down:maintenance'
    assert handler._fingerprint(a) != handler._fingerprint(b)
    plain = record(None)
    assert handler._fingerprint(plain) == handler._fingerprint(record(None))


def test_notify_is_deduplicated_and_sent_as_plain_message(monkeypatch):
    handler = alerts.TelegramErrorHandler('scheduler')
    delivered = []

    async def deliver(text):
        delivered.append(text)
    monkeypatch.setattr(handler, '_deliver', deliver)

    async def run():
        handler.notify('Telegram-бот знову працює.', 'worker-back:bot')
        handler.notify('Telegram-бот знову працює.', 'worker-back:bot')
        await asyncio.sleep(0)
    asyncio.run(run())
    assert len(delivered) == 1 and delivered[0].startswith('🟢') and 'знову працює' in delivered[0]


def test_the_bot_watches_the_scheduler(tmp_path):
    from shop.worker_health import report
    errors = []

    class Log:
        def error(self, message, *args, extra=None):
            errors.append(extra['alert_key'])

        def warning(self, *args, **kwargs):
            pass
    seen = {}
    beat('scheduler', directory=tmp_path, now=0)
    beat('bot', directory=tmp_path, now=0)
    report(seen, Log(), watched=('scheduler',), directory=tmp_path, now=DOWN_AFTER_SECONDS + 1)
    assert errors == ['worker-down:scheduler'], 'only what this worker watches'


def test_watch_loop_stops_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_health, 'heartbeat_dir', lambda: tmp_path)
    calls = []

    class Log:
        def error(self, *args, **kwargs):
            calls.append('error')

        def warning(self, *args, **kwargs):
            pass

        def exception(self, *args, **kwargs):
            calls.append('exception')

    async def run():
        stop = asyncio.Event()
        task = asyncio.create_task(worker_health.watch(('scheduler',), stop, Log(), every=0.01))
        await asyncio.sleep(0.05)
        stop.set()
        await asyncio.wait_for(task, 1)
    asyncio.run(run())
    assert 'exception' not in calls


def test_deep_health_is_503_when_a_worker_went_silent(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.main as main
    monkeypatch.setattr(worker_health, 'heartbeat_dir', lambda: tmp_path)

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def scalar(self, query):
            return 1

        async def close(self):
            pass
    monkeypatch.setattr('shop.db.SessionMaker', lambda: Session())
    client = TestClient(main.app, base_url='http://localhost')
    assert client.get('/api/health').json() == {'status': 'ok'}
    assert client.get('/api/health', params={'deep': 1}).status_code == 200, 'never-started workers are fine'
    beat('scheduler', directory=tmp_path, now=0)
    response = client.get('/api/health', params={'deep': 1})
    assert response.status_code == 503 and response.json() == {'status': 'degraded'}
