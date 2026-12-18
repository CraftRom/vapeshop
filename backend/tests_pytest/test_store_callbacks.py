from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.handlers import cart, catalog


@pytest.mark.asyncio
@pytest.mark.parametrize('handler,data', [
    (cart.add_to_cart, 'add:old'), (cart.add_to_cart, 'add:2147483648'),
    (cart.change_qty, 'cartqty:8:-1'), (cart.change_qty, 'cartqty:1:2:0:1'),
    (catalog.open_product, 'prod:'), (catalog.product_details, 'prodinfo:9999999999999:0'),
    (catalog.open_category, 'root:old'), (catalog.page_category, 'browse:cat:4:missing'),
    (catalog.page_category, 'catpage:8'),
])
async def test_invalid_button_answers_without_changing_cart(handler, data):
    callback = SimpleNamespace(data=data, answer=AsyncMock())
    if handler in (cart.add_to_cart, cart.change_qty, catalog.open_product):
        await handler(callback, None, SimpleNamespace(id=1))
    else:
        await handler(callback, None)
    callback.answer.assert_awaited_once_with('Кнопка застаріла', show_alert=True)
