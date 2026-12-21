"""Побудова публічних посилань на бота та магазин.

Основний вхід у Mini App — Named Mini App Telegram. Це важливо не лише для
зручності: Telegram сам створює коректний WebApp-контекст і передає initData.
Прямі URL виду ``https://site/app/`` лишаються внутрішньою адресою вебзастосунку
для MenuButtonWebApp, але не використовуються у звичайних inline-кнопках.
"""
from __future__ import annotations

from urllib.parse import quote, urlsplit, urlunsplit

from shop.services.shop_settings import current


# Канонічний Named Mini App магазину. Його коротка назва керується BotFather,
# а не нашим сайтом, тому URL фіксуємо явно: кнопки не повинні залежати від
# випадково застарілого PUBLIC_URL або значення в БД.
NAMED_MINIAPP_URL = "https://t.me/elfarshop_bot/elfar"


def canonical_button_url(url: str) -> str:
    """Rewrite historic shop links only, preserving deep-link query and fragment."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if parts.scheme in ('http', 'https') and (parts.hostname or '').lower() == 'www.elfar.pp.ua':
        return urlunsplit(('https', 'elfar.pp.ua', parts.path, parts.query, parts.fragment))
    return url


def _extra_profile():
    """Додатковий бот поточного контексту або None (основний)."""
    from shop.bots import current_profile

    profile = current_profile()
    return profile if profile is not None and not profile.primary and profile.name else None


def bot_name() -> str:
    """Юзернейм бота без «собаки». Порожній рядок, якщо не заданий.

    У контексті додаткового бота — його юзернейм: клієнт має повертатися
    в той чат, з якого прийшов.
    """
    extra = _extra_profile()
    if extra is not None:
        return extra.name
    return (current().bot_username or "").lstrip("@").strip("/")


def app_link(start_param: str | None = None) -> str:
    """Канонічне посилання на Named Mini App.

    ``startapp`` передається Telegram усередині підписаного launch context і
    доступний як ``initDataUnsafe.start_param``. Так реферальні посилання та
    кнопки чату відкривають саме Mini App, не втрачаючи авторизацію Telegram.
    """
    extra = _extra_profile()
    if extra is not None:
        return extra.app_url(start_param)
    if not start_param:
        return NAMED_MINIAPP_URL
    payload = quote(str(start_param).strip(), safe="-_")
    return f"{NAMED_MINIAPP_URL}?startapp={payload}" if payload else NAMED_MINIAPP_URL


def chat_link(start_param: str | None = None) -> str:
    """Посилання саме в особистий чат із ботом, повз вітрину.

    Цей шлях потрібен, коли користувач ще не починав чат або заблокував бота:
    відкриття Mini App саме по собі не дає боту права ініціювати діалог.
    """
    name = bot_name()
    if not name:
        return ""
    if start_param:
        payload = quote(str(start_param).strip(), safe="-_")
        return f"https://t.me/{name}?start={payload}" if payload else f"https://t.me/{name}"
    return f"https://t.me/{name}"


def share_link(url: str, text: str = "Раджу цей магазин") -> str:
    """Нативний діалог «поділитися» Telegram."""
    return f"https://t.me/share/url?url={quote(canonical_button_url(url), safe='')}&text={quote(text)}"


def site_bot_profile(bot_id: int | None):
    """Бот, на який ведуть посилання сайту, або None — основний.

    Обраний у налаштуваннях бот могли вимкнути чи видалити: тоді сайт не
    лишається з мертвим посиланням, а веде на основного.
    """
    from shop import bots

    if not bot_id:
        return None
    profile = bots.profile_for_id(int(bot_id))
    if profile is None or profile.primary or not profile.enabled or not profile.name:
        return None
    return profile


def site_links(bot_id: int | None) -> tuple[str, str]:
    """(чат із ботом, Mini App) для сайту — за налаштуванням «Бот для сайту»."""
    profile = site_bot_profile(bot_id)
    if profile is None:
        return chat_link(), app_link()
    return f"https://t.me/{profile.name}", profile.app_url()


def site_bot_options() -> list[dict]:
    """Варіанти для панелі: основний і увімкнені додаткові боти."""
    from shop import bots

    main = bots.primary()
    options = [{"id": 0, "label": f"Основний бот @{main.name}" if main.name else "Основний бот"}]
    for profile in bots.extras():
        if profile.enabled and profile.name and profile.bot_id != main.bot_id:
            title = (profile.title or "").strip()
            options.append({"id": profile.bot_id, "label": f"{title} @{profile.name}" if title else f"@{profile.name}"})
    return options
