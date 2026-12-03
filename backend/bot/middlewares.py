from __future__ import annotations

import logging
import re
from collections import OrderedDict

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot import keyboards as kb
from bot import texts
from bot.greeting import is_command_trigger, is_private_only_command, send_greeting
from shop.bots import active, profile_of, remember_user_bot
from shop.services.shop_settings import current, get_shop_settings
from shop.repo.factory import open_repo
from shop.services.shop_service import get_or_create_user


log = logging.getLogger(__name__)


class BotContextMiddleware(BaseMiddleware):
    """Ставить поточного бота в контекст апдейта й відсіює повтори.

    Обробники в усіх ботів спільні; відрізняє їх лише бот, яким прийшов
    апдейт. Посилання на Mini App і чат (shop.links) читають його з
    контексту, тож клієнт додаткового бота отримує кнопки свого бота.

    Повтори: після перезапуску polling (у панелі додали бота) Telegram
    віддає ще раз останню пачку, offset якої не встиг підтвердитись, а
    вебхук повторює апдейт, на який не дочекався відповіді. Друге «Оформити»
    не повинно створити друге замовлення, тож нещодавні update_id кожного
    бота пам'ятаємо.
    """

    SEEN_LIMIT = 20_000

    def __init__(self) -> None:
        self._seen: OrderedDict[tuple[int, int], None] = OrderedDict()

    def _duplicate(self, bot, event) -> bool:
        update_id = getattr(event, "update_id", None)
        bot_id = getattr(bot, "id", None)
        if not isinstance(update_id, int) or not isinstance(bot_id, int):
            return False
        key = (bot_id, update_id)
        if key in self._seen:
            return True
        self._seen[key] = None
        while len(self._seen) > self.SEEN_LIMIT:
            self._seen.popitem(last=False)
        return False

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        bot = data.get("bot")
        if self._duplicate(bot, event):
            log.info("Повторний апдейт %s пропущено", getattr(event, "update_id", "?"),
                     extra={"event": "bot.update.duplicate", "updateId": getattr(event, "update_id", 0)})
            return None
        token = active.set(profile_of(bot)) if bot is not None else None
        try:
            return await handler(event, data)
        finally:
            if token is not None:
                active.reset(token)


class RepositoryMiddleware(BaseMiddleware):
    """Відкриває репозиторій і підтягує користувача на кожен апдейт.

    Хендлери отримують `repo` і не знають, Postgres це чи Firestore.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user") or getattr(event, "from_user", None)
        async with open_repo() as repo:
            data["repo"] = repo
            if tg_user and not tg_user.is_bot:
                user, is_new = await get_or_create_user(
                    repo, tg_user.id, tg_user.username, tg_user.first_name
                )
                # Будь-який апдейт із приватного чату доводить, що чат з
                # ботом знову існує. Раніше прапорець скидався лише на
                # /start: користувач міг розблокувати бота й написати
                # звичайне «привіт», але система продовжувала вважати його
                # недоступним і пропускала наступні сповіщення.
                chat = data.get("event_chat")
                if chat is not None and chat.type == "private" and not user.bot_reachable:
                    await repo.set_bot_reachable(user.tg_id, True)
                    user.bot_reachable = True
                # Відтепер людині пишемо тим ботом, яким вона звернулась.
                if chat is not None and chat.type == "private" and data.get("bot") is not None:
                    await remember_user_bot(repo, user, data["bot"])
                # WebApp.requestContact() НЕ повертає номер у JavaScript.
                # Telegram надсилає власний контакт користувача повідомленням
                # боту; саме тут зберігаємо його у профілі, щоб Mini App міг
                # забрати номер через /profile після підтвердження.
                if isinstance(event, Message) and event.contact:
                    contact_user_id = getattr(event.contact, "user_id", None)
                    if contact_user_id == tg_user.id:
                        digits = re.sub(r"\D", "", event.contact.phone_number or "")
                        if digits.startswith("380"):
                            body = digits[3:]
                        elif digits.startswith("80") and len(digits) == 11:
                            body = digits[2:]
                        elif digits.startswith("0") and len(digits) == 10:
                            body = digits[1:]
                        else:
                            body = digits
                        if len(body) == 9 and body[0] in "3456789":
                            saved_phone = "+380" + body
                            set_phone = getattr(repo, "set_user_phone", None)
                            saved = await set_phone(user.id, saved_phone) if callable(set_phone) else None
                            user.phone = saved.phone if saved else saved_phone
                            log.info(
                                "Telegram-контакт збережено для користувача %s", user.id,
                                extra={
                                    "event": "telegram.contact.saved",
                                    "userId": user.id,
                                    "tgId": tg_user.id,
                                },
                            )
                        else:
                            log.warning(
                                "Telegram надіслав контакт із некоректним форматом номера",
                                extra={
                                    "event": "telegram.contact.invalid",
                                    "userId": user.id,
                                    "tgId": tg_user.id,
                                    "digitsLength": len(digits),
                                },
                            )
                    else:
                        log.warning(
                            "Відхилено чужий Telegram-контакт",
                            extra={
                                "event": "telegram.contact.foreign",
                                "tgId": tg_user.id,
                                "contactUserId": contact_user_id or 0,
                            },
                        )
                data["user"] = user
                data["is_new_user"] = is_new
            return await handler(event, data)


class PrivateOnlyMiddleware(BaseMiddleware):
    """Бот працює лише в особистому листуванні.

    У групі чи каналі відповідь бачать усі присутні, а хендлери віддають
    приватні дані: профіль показує бонусний рахунок і суму витрат, кошик —
    що саме людина набрала, історія — її замовлення з адресою. Тому все,
    що не приватний чат, обривається тут, до роутерів.

    Адмінський чат — не виняток «пропускати все», а вузька щілина: туди
    проходять лише кнопки статусу замовлень і команди персоналу, і лише від
    людей із admin_id_list.

    Раніше з адмінського чату пропускалося геть усе, і наслідок був такий:
    у групі замовлень сидять і звичайні учасники, а до них доходили приватні
    хендлери. Випадкове «Члвлв» отримувало «Щоб написати менеджеру, потрібне
    активне замовлення», /shop натикався на age gate замість магазину, і бот
    відповідав на кожну репліку в живій розмові.

    Особисті ідентифікатори адміністраторів як дозвіл на чат сюди не додаємо:
    інакше адміністратор, покликавши /stats у сторонній групі, вивалив би
    туди виручку магазину. Перевіряємо обидві умови разом — і чат той, і
    людина та.
    """

    # Команди персоналу, які мають сенс лише в адмінському чаті.
    ADMIN_COMMANDS = ("/stats",)
    # Префікси кнопок, які менеджери натискають під замовленнями.
    ADMIN_CALLBACKS = ("ao:",)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        chat = data.get("event_chat")
        if chat is None:
            chat = getattr(event, "chat", None)
        if chat is None and isinstance(event, CallbackQuery):
            chat = getattr(getattr(event, "message", None), "chat", None)
        if chat is None or chat.type == "private":
            return await handler(event, data)

        # Публічні апдейти не проходять RepositoryMiddleware. Без цього
        # читання окремий polling-процес міг назавжди тримати старий вимикач.
        async with open_repo() as repo:
            await get_shop_settings(repo)
        admin_chat_id = current().admin_chat_id
        tg_user = data.get("event_from_user") or getattr(event, "from_user", None)
        is_staff = bool(tg_user and tg_user.id in current().admin_id_list)
        in_admin_chat = bool(admin_chat_id and chat.id == admin_chat_id)

        if in_admin_chat and is_staff:
            if isinstance(event, CallbackQuery):
                if event.data and event.data.startswith(self.ADMIN_CALLBACKS):
                    return await handler(event, data)
            elif isinstance(event, Message):
                text = event.text or ""
                if any(text.lower().startswith(cmd) for cmd in self.ADMIN_COMMANDS):
                    return await handler(event, data)
            # Решта — звичайна розмова в групі, навіть якщо пише менеджер.
            # Далі йде та сама логіка, що й для будь-якого публічного чату.

        # Натискання кнопки в групі: коротка підказка тому, хто натиснув,
        # без повідомлення в сам чат
        if isinstance(event, CallbackQuery):
            await event.answer(
                "Магазин працює лише в особистому чаті з ботом", show_alert=True
            )
            return None

        if not isinstance(event, Message):
            return None

        text = event.text or event.caption or ""

        # /shop — єдина публічна команда. Відповідаємо завжди: людина
        # свідомо покликала магазин.
        if is_command_trigger(text):
            await send_greeting(event)
            return None

        # Приватна команда в групі (/start, /cart, /profile…). Мовчимо
        # свідомо: /start у групу надсилає за звичкою чи не кожен новачок,
        # і відповідь на кожен такий випадок була б спамом.
        if is_private_only_command(text):
            log.debug("Приватна команда в публічному чаті %s — ігнорую", chat.id)
            return None

        # Решта — розмова людей у групі. Бот у неї не втручається:
        # автовідповіді (FAQ) прибрано, відповідає лише /shop вище.
        return None


class AgeGateMiddleware(BaseMiddleware):
    """Нікотинові товари — 18+. Поки вік не підтверджено, доступний лише age gate.

    Персонал пропускаємо: адміністратор керує замовленнями, а не купує. Інакше
    менеджер, який не заходив у бот як покупець, не міг би ні натиснути кнопку
    статусу в адмін-чаті, ні викликати /stats — а сама група отримувала б
    повідомлення про підтвердження віку.
    """

    ALLOWED_CALLBACKS = ("age:",)

    async def __call__(self, handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        user = data.get("user")
        if user is None or user.age_confirmed:
            return await handler(event, data)

        tg_user = data.get("event_from_user")
        if tg_user and tg_user.id in current().admin_id_list:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            if event.data and event.data.startswith(self.ALLOWED_CALLBACKS):
                return await handler(event, data)
            await event.answer("Спочатку підтвердьте вік", show_alert=True)
            return None

        if isinstance(event, Message):
            if event.text and event.text.startswith("/start"):
                return await handler(event, data)
            repo = data.get("repo")
            shop = await get_shop_settings(repo) if repo else None
            min_age = shop.min_age if shop else None
            await event.answer(texts.age_gate(min_age), reply_markup=kb.age_gate())
            return None

        return await handler(event, data)


class BlockedUserMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        user = data.get("user")
        if user is not None and user.is_blocked:
            if isinstance(event, CallbackQuery):
                await event.answer("Доступ обмежено", show_alert=True)
            return None
        return await handler(event, data)
