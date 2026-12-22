"""Перевірка токена Telegram-бота до збереження (getMe).

Панель показує, якого бота підключено, і пропонує імʼя для BOT_USERNAME —
помилка в токені видна одразу, а не після перезапуску бота. Токен
перевіряється за форматом до запиту, тож у шлях URL потрапляє лише
``<цифри>:<символи>``; редиректи не виконуються.
"""
from __future__ import annotations

import time

import httpx

from shop.telegram_api import api_base

from shop.env_catalog import _BOT_TOKEN

_calls: dict[str, list[float]] = {}
LIMIT, WINDOW = 10, 60.0


class BotCheckError(Exception):
    pass


def allowed(actor: str) -> bool:
    """Не більше LIMIT перевірок за хвилину на людину: це не сканер токенів."""
    now = time.monotonic()
    recent = [t for t in _calls.get(actor, []) if now - t < WINDOW]
    if len(recent) >= LIMIT:
        _calls[actor] = recent
        return False
    recent.append(now)
    _calls[actor] = recent
    return True


async def check(token: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    token = (token or "").strip()
    if not token:
        raise BotCheckError("Токен бота не задано")
    if not _BOT_TOKEN.match(token):
        raise BotCheckError("Не схоже на токен із @BotFather (формат 123456789:AA…)")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0),
                                     follow_redirects=False, transport=transport) as client:
            response = await client.get(f"{api_base(token)}/getMe")
    except httpx.HTTPError:
        raise BotCheckError("Telegram не відповідає. Перевірте мережу сервера й спробуйте ще раз") from None
    if response.status_code in (401, 404):
        raise BotCheckError("Telegram не прийняв токен: його відкликано або введено з помилкою")
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code != 200 or not data.get("ok"):
        raise BotCheckError(f"Telegram відповів помилкою {response.status_code}")
    me = data.get("result") or {}
    username = str(me.get("username") or "")
    return {
        "ok": True,
        "id": me.get("id"),
        "username": username,
        "name": str(me.get("first_name") or ""),
        "is_bot": bool(me.get("is_bot")),
        "can_join_groups": bool(me.get("can_join_groups")),
        "link": f"https://t.me/{username}" if username else "",
    }
