"""Кеш довідника НП пише в окремий каталог, а відмова через ключ доходить до адміністратора."""
from __future__ import annotations

import pytest

from shop import alerts
from shop.services import novaposhta as np


def test_disk_cache_lives_in_cache_subdirectory(tmp_path, monkeypatch):
    # У проді /data — read_only, записуваний лише змонтований /data/cache.
    monkeypatch.setattr(np, 'DATA_ROOT', tmp_path)
    value = {'items': [{'name': 'Київ'}], 'has_more': False}
    np._disk_cache('scope:streets:kyiv', value)
    assert (tmp_path / 'cache' / 'novaposhta.sqlite3').is_file()
    assert not (tmp_path / 'novaposhta.sqlite3').exists()
    age, saved = np._disk_cache('scope:streets:kyiv')
    assert saved == value and age >= 0


def test_disk_cache_error_names_the_reason(tmp_path, monkeypatch, caplog):
    blocker = tmp_path / 'cache'
    blocker.write_text('not a directory')
    monkeypatch.setattr(np, 'DATA_ROOT', tmp_path)
    np._disk_cache('scope:streets:kyiv', {'items': [], 'has_more': False})
    assert any('disk_cache_error' in r.getMessage() and str(tmp_path) in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_expired_key_alerts_once_per_interval(monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, 'notify', lambda text, key, icon='🟢': sent.append((key, text)))
    np.reset_cache()

    async def rejected(payload, scope, model, method):
        return {'success': False, 'errors': ['API key expired'], 'data': []}

    monkeypatch.setattr(np, '_post_with_retry', rejected)
    for _ in range(3):
        with pytest.raises(np.NovaPoshtaRejected):
            await np._call('secret-key', 'Address', 'searchSettlements', {})
    assert [key for key, _ in sent] == ['novaposhta-key']
    assert 'API key expired' in sent[0][1] and 'secret-key' not in sent[0][1]

    # Новий ключ у налаштуваннях скидає кеш — і наступна відмова знову помітна.
    np.reset_cache()
    with pytest.raises(np.NovaPoshtaRejected):
        await np._call('secret-key', 'Address', 'searchSettlements', {})
    assert len(sent) == 2
    np.reset_cache()


@pytest.mark.asyncio
async def test_other_rejections_do_not_alert(monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, 'notify', lambda text, key, icon='🟢': sent.append(key))
    np.reset_cache()

    async def rejected(payload, scope, model, method):
        return {'success': False, 'errors': ['City not found'], 'data': []}

    monkeypatch.setattr(np, '_post_with_retry', rejected)
    with pytest.raises(np.NovaPoshtaRejected):
        await np._call('secret-key', 'Address', 'searchSettlements', {})
    assert sent == []
    np.reset_cache()
