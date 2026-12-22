"""Консоль Eruda для ручного тестування: вимкнена за замовчуванням, вмикається в панелі."""
from __future__ import annotations

from api.routers.site import _site_config
from api.schemas import ShopSettingsIn, ShopSettingsOut
from shop.env_catalog import GROUP_OF, LABELS
from shop.services.shop_settings import ShopSettings


def test_off_by_default_and_reaches_the_site_config():
    shop = ShopSettings.from_env()
    assert shop.debug_console_enabled is False
    assert _site_config(shop)["debug_console"] is False
    shop.debug_console_enabled = True
    assert _site_config(shop)["debug_console"] is True


def test_panel_saves_it_and_storage_keeps_it():
    assert ShopSettingsIn(debug_console_enabled=True).debug_console_enabled is True
    assert "debug_console_enabled" in ShopSettingsOut.model_fields
    shop = ShopSettings.from_env()
    shop.debug_console_enabled = True
    assert ShopSettings.from_storage(shop.to_storage()).debug_console_enabled is True


def test_listed_in_the_site_settings_group():
    assert GROUP_OF["debug_console_enabled"] == "site"
    assert LABELS["debug_console_enabled"]


def test_miniapp_config_carries_the_flag():
    from api.routers.shop import ShopConfigOut
    assert ShopConfigOut.model_fields["debug_console"].default is False
