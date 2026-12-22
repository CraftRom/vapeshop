"""Адреси Bot API: робоче чи тестове середовище Telegram.

Telegram має окреме тестове середовище (свої акаунти, свій @BotFather, свої
боти й чати), повністю відокремлене від робочого. Staging, підключений до
нього (``TELEGRAM_TEST_ENV=true``), фізично не може написати справжньому
покупцю чи в робочу групу, навіть якщо в базу потрапив справжній chat_id.

Усі звернення до Bot API будують адресу тут: тест
``tests_pytest/test_telegram_test_env.py`` не дає вписати
``https://api.telegram.org`` деінде.
"""
from __future__ import annotations

HOST = "https://api.telegram.org"


def test_env() -> bool:
    from shop.config import settings
    return bool(settings.telegram_test_env)


def api_base(token: str) -> str:
    """``…/bot<token>`` — далі ``/<method>``. У тестовому середовищі ``…/bot<token>/test``."""
    return f"{HOST}/bot{token}/test" if test_env() else f"{HOST}/bot{token}"


def file_base(token: str) -> str:
    """Адреса завантаження файлів: далі ``/<file_path>``."""
    return f"{HOST}/file/bot{token}/test" if test_env() else f"{HOST}/file/bot{token}"


def aiogram_session():
    """Сесія aiogram для тестового середовища; ``None`` — стандартна робоча."""
    if not test_env():
        return None
    from aiogram.client.session.aiohttp import AiohttpSession
    from aiogram.client.telegram import TEST

    return AiohttpSession(api=TEST)


def make_bot(token: str, **kwargs):
    """``aiogram.Bot`` у потрібному середовищі. Єдине місце, де створюється Bot."""
    from aiogram import Bot

    session = aiogram_session()
    if session is not None:
        kwargs.setdefault("session", session)
    return Bot(token=token, **kwargs)


def environment() -> str:
    return "test" if test_env() else "production"
