"""Дані кнопок бота приходять від клієнта Telegram: число понад int32 не має доходити до бази."""
import asyncio

import pytest

from bot.handlers import admin, chat


class FakeCallback:
    def __init__(self, data):
        self.data = data
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append(text)


class NoRepo:
    """Будь-яке звернення до бази — провал тесту."""

    def __getattr__(self, name):
        raise AssertionError(f"обробник пішов у базу: {name}")


@pytest.mark.parametrize("handler, data", [
    (lambda cb: chat.pick_order(cb, NoRepo(), object()), "chat:99999999999"),
    (lambda cb: chat.order_page(cb, NoRepo(), object()), "chatpage:99999999999999999999"),
    (lambda cb: admin.admin_change_status(cb, NoRepo()), "ao:99999999999:new"),
])
def test_huge_numbers_answer_stale_button(handler, data):
    callback = FakeCallback(data)
    asyncio.run(handler(callback))
    assert callback.answers and "застаріла" in callback.answers[0]
