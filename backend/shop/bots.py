"""Ядро кількох ботів: один магазин — кілька Telegram-ботів.

Основний бот задається BOT_TOKEN. Додаткові додаються в панелі (таблиця
``telegram_bots``) і мають свою назву, юзернейм, аватарку й Mini App, але
працюють із тим самим каталогом, кошиком, замовленнями й менеджерами.
Для клієнта кожен бот — повноцінний магазин; для команди — одна стрічка
замовлень.

Telegram накладає три обмеження, навколо яких і побудовано модуль:

* **Писати людині можна лише тим ботом, з яким у неї відкритий чат.**
  Тому в ``users.bot_id`` пам'ятаємо, через якого бота людина звертається
  востаннє, і всі повідомлення клієнту (статуси, відповіді менеджера,
  накладні, розсилки) йдуть саме ним — ``for_user``.
* **Адмінський чат знає лише основного бота.** Сповіщення команді завжди
  йдуть основним ботом, хоч би звідки прийшло замовлення — ``staff``.
* **file_id належить боту, який його отримав.** Фото товару, збережене
  основним ботом, додатковий надіслати не може, а чек, отриманий
  додатковим, не відкриється основним. ``download`` пробує всіх ботів, а
  ``media_for`` перезавантажує файл і кешує новий file_id.

Mini App підписує initData токеном того бота, з якого її відкрили, тож
підпис перевіряється всіма токенами (``init_data_tokens``).

Поточний бот запиту лежить у contextvar ``active``: його ставить middleware
бота, автентифікація Mini App і ``for_user``. Посилання на Mini App і чат
(``shop.links``) будуються під нього, тому клієнт додаткового бота ніколи
не отримує кнопку, що веде в основний.

Усе читання — синхронне з кешу (оновлюється раз на 30 с), тож на гарячому
шляху немає жодного звернення до бази.
"""
from __future__ import annotations

import logging
import time
from collections import OrderedDict
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote

log = logging.getLogger("bot.registry")

CACHE_TTL_SECONDS = 30
# Скільки перезавантажених file_id тримати в пам'яті (фото товарів для
# додаткових ботів). Кожен запис — два короткі рядки.
MEDIA_CACHE_SIZE = 2048


@dataclass(frozen=True)
class BotProfile:
    bot_id: int
    token: str
    username: str = ""
    title: str = ""
    miniapp_short_name: str = ""
    primary: bool = False
    enabled: bool = True
    record_id: int | None = None

    @property
    def name(self) -> str:
        return (self.username or "").lstrip("@").strip("/")

    def app_url(self, start_param: str | None = None) -> str:
        """Посилання на Mini App саме цього бота.

        З короткою назвою — Named Mini App (t.me/<бот>/<назва>), без неї —
        головний Mini App бота (t.me/<бот>?startapp=…), який вмикається в
        BotFather → Bot Settings → Configure Mini App.
        """
        payload = quote(str(start_param).strip(), safe="-_") if start_param else ""
        if self.miniapp_short_name:
            base = f"https://t.me/{self.name}/{self.miniapp_short_name}"
            return f"{base}?startapp={payload}" if payload else base
        base = f"https://t.me/{self.name}"
        return f"{base}?startapp={payload}" if payload else f"{base}?startapp"


def token_bot_id(token: str) -> int | None:
    if not isinstance(token, str):
        return None
    head = token.split(":", 1)[0]
    return int(head) if head.isdecimal() else None


# ---------------------------------------------------------------- registry

_extras: tuple[BotProfile, ...] = ()
_loaded_at: float = float("-inf")

active: ContextVar[BotProfile | None] = ContextVar("active_bot", default=None)


def primary() -> BotProfile:
    from shop.config import settings
    from shop.services.shop_settings import current

    token = settings.bot_token or ""
    return BotProfile(
        bot_id=token_bot_id(token) or 0, token=token,
        username=(current().bot_username or "").lstrip("@"),
        title="Основний бот", primary=True,
    )


def extras() -> tuple[BotProfile, ...]:
    """Увімкнені додаткові боти з кешу (без звернення до бази)."""
    return _extras


def all_profiles() -> tuple[BotProfile, ...]:
    main = primary()
    return (main, *[p for p in _extras if p.bot_id != main.bot_id])


def profile_for_id(bot_id: int | None) -> BotProfile | None:
    if bot_id is None:
        return None
    main = primary()
    if int(bot_id) == main.bot_id:
        return main
    return next((p for p in _extras if p.bot_id == int(bot_id)), None)


def _profile(row: dict) -> BotProfile | None:
    from shop.secret_crypto import decrypt_secret

    try:
        token = decrypt_secret(row["token"])
    except Exception:
        log.error("Не вдалося розшифрувати токен бота @%s", row.get("username") or row.get("bot_id"),
                  extra={"event": "bot.registry.token_unreadable", "botId": row.get("bot_id")})
        return None
    return BotProfile(
        bot_id=int(row["bot_id"]), token=token, username=row.get("username") or "",
        title=row.get("title") or "", miniapp_short_name=row.get("miniapp_short_name") or "",
        enabled=bool(row.get("enabled", True)), record_id=row.get("id"),
    )


def load_rows(rows: list[dict]) -> tuple[BotProfile, ...]:
    """Ставить реєстр із рядків бази. Повертає увімкнені боти."""
    global _extras, _loaded_at
    main_id = token_bot_id(_primary_token())
    profiles = []
    for row in rows:
        if not row.get("enabled", True) or int(row["bot_id"]) == main_id:
            continue
        profile = _profile(row)
        if profile is not None and profile.token:
            profiles.append(profile)
    _extras = tuple(profiles)
    _loaded_at = time.monotonic()
    return _extras


def _primary_token() -> str:
    from shop.config import settings

    return settings.bot_token or ""


async def refresh(repo=None, *, force: bool = False) -> tuple[BotProfile, ...]:
    """Перечитує реєстр, якщо кеш застарів (або force).

    Помилка бази не валить запит: лишаються попередні дані, а наступна
    спроба — не раніше ніж через TTL, щоб не бити базу на кожному апдейті.
    """
    global _loaded_at
    if not force and time.monotonic() - _loaded_at < CACHE_TTL_SECONDS:
        return _extras
    try:
        if repo is not None:
            rows = await repo.list_telegram_bots()
        else:
            from shop.repo.factory import open_repo

            async with open_repo() as fresh:
                rows = await fresh.list_telegram_bots()
    except Exception:
        _loaded_at = time.monotonic()
        log.warning("Реєстр ботів не прочитано — працюємо з попереднім",
                    exc_info=True, extra={"event": "bot.registry.load_failed"})
        return _extras
    return load_rows(rows)


def invalidate() -> None:
    global _loaded_at
    _loaded_at = float("-inf")


def reset() -> None:
    """Для тестів: порожній реєстр, порожній пул, кеш медіа."""
    global _extras, _loaded_at, _factory
    _extras = ()
    _loaded_at = float("-inf")
    _pool.clear()
    _media.clear()
    _factory = None


# -------------------------------------------------------------------- pool

_pool: dict[str, Any] = {}
_factory: Callable[[str], Any] | None = None


def set_factory(factory: Callable[[str], Any] | None) -> None:
    """Підміна конструктора Bot (тести)."""
    global _factory
    _factory = factory
    _pool.clear()


def _build(token: str):
    if _factory is not None:
        return _factory(token)
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    from shop.telegram_api import make_bot
    return make_bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


def bot_for(profile: BotProfile):
    """Один екземпляр Bot на токен на весь процес: одна HTTP-сесія з пулом з'єднань."""
    bot = _pool.get(profile.token)
    if bot is None:
        bot = _pool[profile.token] = _build(profile.token)
    return bot


def adopt(bot) -> None:
    """Реєструє вже створений Bot у пулі, щоб не відкривати другу сесію."""
    token = getattr(bot, "token", None)
    if token and token not in _pool:
        _pool[token] = bot


async def close_all() -> None:
    bots = list(_pool.values())
    _pool.clear()
    for bot in bots:
        session = getattr(bot, "session", None)
        try:
            if session is not None:
                await session.close()
        except Exception:
            log.debug("Сесію бота не закрито", exc_info=True)


def _id_of(bot) -> int | None:
    value = getattr(bot, "id", None)
    if isinstance(value, int):
        return value
    return token_bot_id(getattr(bot, "token", "") or "")


def profile_of(bot) -> BotProfile:
    """Профіль бота, яким прийшов апдейт. Невідомий — вважаємо основним."""
    return profile_for_id(_id_of(bot)) or primary()


def is_primary(bot) -> bool:
    bot_id = _id_of(bot)
    return bot_id is None or bot_id == primary().bot_id


# ----------------------------------------------------------------- routing


async def staff(bot=None):
    """Бот для адмінського чату — завжди основний."""
    if bot is not None and is_primary(bot):
        return bot
    main = primary()
    if not main.token:
        return bot
    return bot_for(main)


async def use_user(user) -> BotProfile:
    """Ставить у контекст бота цієї людини (для посилань) і повертає його."""
    await refresh()
    target = getattr(user, "bot_id", None)
    profile = profile_for_id(target) if target is not None else None
    if profile is None:
        profile = primary()
    active.set(profile)
    return profile


async def for_user(bot, user):
    """Бот, яким писати цій людині, і відповідний контекст посилань.

    ``bot`` — той, що є під рукою (основний у панелі, поточний в апдейті);
    повертається без змін, якщо він і є потрібний. Якщо бота людини вже
    вимкнули чи видалили — пишемо основним: краще спроба, ніж мовчання.
    """
    profile = await use_user(user)
    current_id = _id_of(bot) if bot is not None else None
    if bot is not None and (current_id == profile.bot_id or (current_id is None and profile.primary)):
        return bot
    if profile.primary:
        return bot if bot is not None and is_primary(bot) else bot_for(profile)
    return bot_for(profile)


def token_for_user(user) -> str:
    """Токен для сирих HTTP-викликів Bot API (shop.telegram)."""
    target = getattr(user, "bot_id", None)
    profile = profile_for_id(target) if target is not None else None
    return (profile or primary()).token


def token_for_bot_id(bot_id: int | None) -> str:
    profile = profile_for_id(bot_id) if bot_id is not None else None
    return (profile or primary()).token


async def remember_user_bot(repo, user, bot) -> None:
    """Апдейт прийшов цим ботом — відтепер людині пишемо ним."""
    await remember_user_profile(repo, user, profile_of(bot))


async def remember_user_profile(repo, user, profile: BotProfile) -> None:
    wanted = None if profile.primary else profile.bot_id
    if getattr(user, "bot_id", None) == wanted:
        return
    try:
        await repo.set_user_bot(user.tg_id, wanted)
        user.bot_id = wanted
        log.info("Клієнт перейшов до бота @%s", profile.name or profile.bot_id,
                 extra={"event": "bot.user.switched", "tgId": user.tg_id,
                        "botId": profile.bot_id})
    except Exception:
        log.warning("Не вдалося запам'ятати бота клієнта", exc_info=True,
                    extra={"event": "bot.user.switch_failed", "tgId": getattr(user, "tg_id", None)})


def localize_url(url: str, bot_id: int | None) -> str:
    """Посилання на основного бота → на вказаного бота отримувача.

    Розуміє канонічний Named Mini App (NAMED_MINIAPP_URL), а також будь-яке
    посилання на основного бота за його імʼям з налаштувань:
    ``t.me/<основний>/<app>?startapp=…`` і ``t.me/<основний>?startapp=…`` ведуть
    у Mini App бота отримувача, ``t.me/<основний>`` і ``?start=…`` — у чат із ним.
    Раніше переписувався лише жорстко заданий URL, і клієнти додаткових ботів
    отримували кнопку в чужого бота, з яким у них немає чату.
    """
    from urllib.parse import parse_qs, urlsplit, urlunsplit
    from shop.links import NAMED_MINIAPP_URL

    profile = profile_for_id(bot_id) if bot_id is not None else None
    if profile is None or profile.primary or not profile.name:
        return url
    if url.startswith(NAMED_MINIAPP_URL):
        rest = url[len(NAMED_MINIAPP_URL):]
        if not rest or rest[0] in "?#":
            start = (parse_qs(rest[1:].split("#", 1)[0]).get("startapp") or [""])[0] if rest.startswith("?") else ""
            return profile.app_url(start or None)
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").lower().removeprefix("www.")
    if parts.scheme not in ("http", "https") or host not in ("t.me", "telegram.me"):
        return url
    segments = [segment for segment in parts.path.split("/") if segment]
    main = primary().name.lower()
    if not main or not segments or segments[0].lower() != main or len(segments) > 2:
        return url
    query = parse_qs(parts.query, keep_blank_values=True)
    if len(segments) == 2 or "startapp" in query:
        return profile.app_url((query.get("startapp") or [""])[0] or None)
    return urlunsplit(("https", "t.me", "/" + profile.name, parts.query, parts.fragment))


def current_bot_id() -> int | None:
    """Бот поточного контексту для запису в замовлення. None — основний."""
    profile = active.get()
    return None if profile is None or profile.primary else profile.bot_id


def current_profile() -> BotProfile | None:
    return active.get()


def shop_name(default: str) -> str:
    """Назва магазину для клієнта поточного бота.

    Додатковий бот має власну назву («Назва магазину» в панелі, за
    замовчуванням — імʼя бота в Telegram): так він вітається й так
    підписаний відкритий з нього Mini App. Основний бот і панель —
    назва з налаштувань магазину.
    """
    profile = active.get()
    title = (profile.title or "").strip() if profile is not None and not profile.primary else ""
    return title or default


# ------------------------------------------------------------------- Mini App


def init_data_tokens() -> list[tuple[str, BotProfile]]:
    """Токени для перевірки initData: основний першим, далі додаткові."""
    return [(p.token, p) for p in all_profiles() if p.token]


# ------------------------------------------------------------------- media

_media: "OrderedDict[tuple[int, str], str]" = OrderedDict()


def owners(prefer=None) -> list:
    """Боти, яким може належати file_id: запропонований, основний, додаткові."""
    candidates = [prefer] if prefer is not None else []
    for profile in all_profiles():
        if profile.token:
            bot = bot_for(profile) if not (prefer is not None and _id_of(prefer) == profile.bot_id) else prefer
            if all(bot is not c for c in candidates):
                candidates.append(bot)
    return candidates


async def download(file_id: str, prefer=None) -> tuple[bytes, str]:
    """Завантажує файл тим ботом, якому належить file_id.

    З file_id не видно, якому боту він належить, тож пробуємо по черзі:
    спершу запропонованого, далі основного, потім додаткових. Чужий
    file_id Telegram відхиляє миттєво, тож зайва спроба дешева.
    """
    await refresh()
    candidates = owners(prefer)
    error: Exception | None = None
    for bot in candidates:
        try:
            info = await bot.get_file(file_id)
            content = await bot.download_file(info.file_path)
            data = content.read() if hasattr(content, "read") else content
            return bytes(data), str(info.file_path or "")
        except Exception as exc:  # noqa: BLE001 - пробуємо наступного
            error = exc
    raise error or LookupError("Немає жодного бота для завантаження файлу")


async def media_for(bot, file_id: str, owner: int | None = None, filename: str = "file"):
    """file_id, придатний для ``bot``: свій, з кешу або перезавантажений файл.

    ``owner`` — Telegram ID бота, який отримав файл, якщо він відомий (чек
    клієнта — бот клієнта). Невідомий власник означає файл основного бота:
    так зберігаються фото товарів.
    """
    if not file_id:
        return file_id
    bot_id = _id_of(bot)
    main_id = primary().bot_id
    owner_id = main_id if owner is None else int(owner)
    if bot_id is None or bot_id == owner_id:
        return file_id
    key = (bot_id, file_id)
    cached = _media.get(key)
    if cached:
        _media.move_to_end(key)
        return cached
    from aiogram.types import BufferedInputFile

    owner_profile = profile_for_id(owner_id)
    prefer = bot_for(owner_profile) if owner_profile and owner_profile.token else None
    data, path = await download(file_id, prefer=prefer)
    name = path.rsplit("/", 1)[-1] if path else filename
    return BufferedInputFile(data, filename=name or filename)


def remember_media(bot, file_id: str, sent) -> None:
    """Запам'ятовує file_id, який Telegram видав ``bot`` після перезавантаження."""
    new_id = None
    for attr in ("photo", "document", "video", "animation"):
        value = getattr(sent, attr, None)
        if value:
            new_id = value[-1].file_id if isinstance(value, list) else value.file_id
            break
    if not new_id or new_id == file_id:
        return
    _media[(_id_of(bot) or 0, file_id)] = new_id
    while len(_media) > MEDIA_CACHE_SIZE:
        _media.popitem(last=False)
