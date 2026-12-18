"""Новорічний ефект сайту: період ДД.ММ через Новий рік, часовий пояс магазину, вимикач у панелі."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from api.schemas import ShopSettingsIn, ShopSettingsOut
from shop.services.shop_settings import ShopSettings, festive_day


def _shop(**values) -> ShopSettings:
    shop = ShopSettings.from_env()
    shop.timezone = 'Europe/Kyiv'
    for key, value in values.items():
        setattr(shop, key, value)
    return shop


def _at(month, day, hour=12, year=2026):
    return datetime(year, month, day, hour, tzinfo=timezone.utc)


def test_default_period_runs_from_6_december_to_6_january_inclusive():
    shop = _shop()
    assert shop.site_festive_enabled and (shop.site_festive_from, shop.site_festive_to) == ('06.12', '06.01')
    assert [shop.festive_now(_at(*d)) for d in ((12, 5), (12, 6), (12, 31), (1, 1), (1, 6), (1, 7), (7, 1))] == \
        [False, True, True, True, True, False, False]


def test_period_follows_the_shop_time_zone():
    shop = _shop()
    # 5 грудня 22:30 UTC — уже 6 грудня за Києвом; 6 січня 22:30 UTC — уже 7-ме.
    assert shop.festive_now(_at(12, 5, hour=22))
    assert not shop.festive_now(_at(1, 6, hour=22))


def test_period_inside_one_year_switch_and_broken_values():
    shop = _shop(site_festive_from='01.12', site_festive_to='31.12')
    assert shop.festive_now(_at(12, 15)) and not shop.festive_now(_at(1, 2))
    assert not _shop(site_festive_enabled=False).festive_now(_at(12, 25))
    assert not _shop(site_festive_from='31.02').festive_now(_at(12, 25)), 'зіпсована дата вимикає ефект, а не ламає сайт'
    assert festive_day('6.1') == (1, 6) and festive_day('29.02') == (2, 29) and festive_day('2026-12-06') is None


def test_panel_accepts_day_month_and_normalises_it():
    data = ShopSettingsIn(site_festive_from='6.12', site_festive_to='06.01', site_festive_enabled=False)
    assert (data.site_festive_from, data.site_festive_to, data.site_festive_enabled) == ('06.12', '06.01', False)
    for bad in ('31.04', '12/06', '06.13', ''):
        with pytest.raises(ValidationError):
            ShopSettingsIn(site_festive_from=bad)
    assert {'site_festive_enabled', 'site_festive_from', 'site_festive_to'} <= set(ShopSettingsOut.model_fields)


def test_values_survive_storage_round_trip():
    shop = _shop(site_festive_enabled=False, site_festive_from='10.12', site_festive_to='10.01')
    back = ShopSettings.from_storage(shop.to_storage())
    assert (back.site_festive_enabled, back.site_festive_from, back.site_festive_to) == (False, '10.12', '10.01')


def test_mini_app_config_follows_the_same_switch_and_period(monkeypatch):
    """Mini App вмикає ефект тими самими налаштуваннями, що й сайт."""
    from types import SimpleNamespace

    from api.routers import shop as shop_router

    user = SimpleNamespace(age_confirmed=True)
    monkeypatch.setattr(ShopSettings, 'festive_now', lambda self, moment=None: True)
    assert shop_router._config(_shop(), user).festive is True
    monkeypatch.setattr(ShopSettings, 'festive_now', lambda self, moment=None: False)
    assert shop_router._config(_shop(), user).festive is False
    assert shop_router.ShopConfigOut.model_fields['festive'].default is False
