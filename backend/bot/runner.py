"""Паралельний polling усіх ботів магазину в одному процесі.

Один диспетчер і один набір роутерів обслуговують усіх ботів: aiogram
тримає для кожного свій long-poll, а кожен апдейт обробляється окремою
задачею. Повільна відповідь одному клієнту не затримує інших, а збій
мережі чи відкликаний токен одного бота не зупиняє решту: aiogram
повторює getUpdates із паузою саме для того бота.

Супервізор раз на ``RELOAD_SECONDS`` перечитує реєстр. Якщо в панелі
додали, вимкнули чи видалили бота — polling перезапускається з новим
набором. Апдейти при цьому не губляться: Telegram тримає їх, доки ми не
підтвердимо offset, а повторно отримані після перезапуску відсіює
``BotContextMiddleware``.
"""
from __future__ import annotations

import asyncio
import logging
import signal
import time
from contextlib import suppress
from datetime import datetime, timezone

from aiogram.exceptions import TelegramNotFound, TelegramUnauthorizedError
from aiogram.types import BotCommand
from aiogram.utils.backoff import BackoffConfig

from shop import bots
from shop.config import settings
from shop.repo.factory import open_repo
from shop.services.shop_settings import get_shop_settings
from shop.telegram_menu import storefront_url, sync_menu

log = logging.getLogger("bot")

RELOAD_SECONDS = 30
# Відкликаний чи невірний токен сам не виправиться: пробуємо раз на 5 хвилин
# (або одразу, щойно токен змінять у панелі).
FAILED_RETRY_SECONDS = 300
# Мережевий збій чи 5xx Telegram мине за секунди. 2026-12-03 о 20:04 такий
# збій збігся зі стартом процесу, і додатковий бот мовчав повні 5 хвилин.
# Тепер — 15 с, далі вдвічі довше після кожної невдачі, до тих самих 5 хвилин.
NETWORK_RETRY_SECONDS = 15


def retry_delay(exc: BaseException, attempt: int) -> float:
    """Через скільки секунд знову пробувати підключити бота."""
    if isinstance(exc, (TelegramUnauthorizedError, TelegramNotFound)):
        return FAILED_RETRY_SECONDS
    return min(NETWORK_RETRY_SECONDS * 2 ** max(attempt - 1, 0), FAILED_RETRY_SECONDS)
# Скільки апдейтів обробляються одночасно на весь процес. Без межі сплеск
# (розсилка з кнопкою, на яку натиснули тисячі людей) відкрив би тисячі
# з'єднань до бази; з межею зайві чекають у черзі aiogram.
CONCURRENCY = 100

COMMANDS = [
    BotCommand(command="shop", description="Відкрити магазин"),
    BotCommand(command="orders", description="Мої замовлення"),
    BotCommand(command="ask", description="Написати менеджеру / техпідтримці"),
    BotCommand(command="done", description="Завершити звернення"),
    BotCommand(command="help", description="Довідка"),
]

# 2026-09-09 Telegram повернув Flood control (retry after 5), а стандартний
# backoff aiogram почав нові GetUpdates уже через ~1 c і потім отримав
# серію 502. Мінімальна пауза 5 секунд не «лікує» сервер Telegram, але
# не добиває його повторними запитами раніше за вказане в логах вікно.
BACKOFF = BackoffConfig(min_delay=5.0, max_delay=30.0, factor=1.7, jitter=1.0)


async def _public_url() -> str:
    """Адреса вітрини з панелі; збій бази не зупиняє запуск — беремо .env."""
    try:
        async with open_repo() as repo:
            shop = await get_shop_settings(repo)
        return shop.public_url or settings.public_url or ""
    except Exception:
        log.warning("Налаштування магазину не прочитано — адреса вітрини з .env",
                    exc_info=True, extra={"event": "bot.settings.unavailable"})
        return settings.public_url or ""


async def prepare(bot, public_url: str) -> str:
    """Готує бота до polling: команди, кнопка меню, знятий вебхук.

    Повертає юзернейм. Помилка get_me/delete_webhook означає, що бот не
    працюватиме, і летить нагору; збій кнопки меню — ні.
    """
    me = await bot.get_me()
    await bot.set_my_commands(COMMANDS)
    # Menu button зберігається на стороні Telegram і переживає деплої, тож
    # синхронізуємо її з актуальною адресою на кожному старті.
    try:
        if await sync_menu(bot, public_url):
            log.info("Кнопку меню @%s синхронізовано: %s", me.username, storefront_url(public_url),
                     extra={"event": "bot.menu_button.updated", "botId": getattr(me, "id", 0),
                            "shopUrl": storefront_url(public_url)})
        else:
            log.warning("Кнопку меню @%s не оновлено: PUBLIC_URL не https", me.username,
                        extra={"event": "bot.menu_button.skipped", "botId": getattr(me, "id", 0)})
    except Exception:
        log.exception("Не вдалося синхронізувати кнопку меню @%s", me.username,
                      extra={"event": "bot.menu_button.failed", "botId": getattr(me, "id", 0)})
    # Знімаємо вебхук: інакше Telegram не віддасть апдейти через polling.
    # pending updates НЕ стираємо: між stop і start могли прийти повідомлення.
    await bot.delete_webhook(drop_pending_updates=False)
    return me.username or ""


async def _record(profile: bots.BotProfile, *, username: str = "", error: str = "") -> None:
    """Пише в реєстр результат перевірки бота — його видно в панелі."""
    if profile.record_id is None:
        return
    fields = {"last_error": error[:500], "checked_at": datetime.now(timezone.utc)}
    if username:
        fields["username"] = username
    try:
        async with open_repo() as repo:
            await repo.update_telegram_bot(profile.record_id, fields)
    except Exception:
        log.debug("Стан бота не збережено", exc_info=True)


class Supervisor:
    """Тримає polling для актуального набору ботів."""

    def __init__(self, dp, main_bot, *, reload_seconds: float = RELOAD_SECONDS,
                 polling_timeout: int = 30) -> None:
        self.dp = dp
        self.main_bot = main_bot
        self.reload_seconds = reload_seconds
        self.polling_timeout = polling_timeout
        self.stopping = asyncio.Event()
        # token → юзернейм для вже підготовлених ботів; невдалі — token → помилка.
        self._ready: dict[str, str] = {}
        # token → (коли пробувати знову за time.monotonic(), скільки невдач поспіль).
        self._failed: dict[str, tuple[float, int]] = {}
        self.restarts = 0

    def stop(self) -> None:
        self.stopping.set()

    async def _fleet(self, public_url: str) -> list:
        """Основний бот плюс усі додаткові, що пройшли перевірку."""
        fleet = [self.main_bot]
        for profile in bots.extras():
            if profile.token in self._ready:
                fleet.append(bots.bot_for(profile))
                continue
            if self._waiting(profile.token):
                # Уже падав з цим токеном: не смикаємо Telegram кожні 30 с.
                # Новий токен чи перевмикання в панелі скидають позначку.
                continue
            bot = bots.bot_for(profile)
            try:
                username = await prepare(bot, public_url)
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                attempt = self._failed.get(profile.token, (0.0, 0))[1] + 1
                delay = retry_delay(exc, attempt)
                self._failed[profile.token] = (time.monotonic() + delay, attempt)
                # Мережа мине сама — це попередження. Відкликаний токен або збій, що
                # не минає хвилинами (пауза дійшла до максимуму), — помилка для людини.
                level = logging.ERROR if delay >= FAILED_RETRY_SECONDS else logging.WARNING
                log.log(level, "Додатковий бот @%s не запущено: %s. Наступна спроба через %d с",
                        profile.name or profile.bot_id, message, delay,
                        extra={"event": "bot.extra.failed", "botId": profile.bot_id,
                               "attempt": attempt, "retryInSeconds": int(delay)})
                await _record(profile, error=message)
                continue
            self._failed.pop(profile.token, None)
            self._ready[profile.token] = username
            await _record(profile, username=username)
            log.info("Додатковий бот @%s підключено", username,
                     extra={"event": "bot.extra.started", "botId": profile.bot_id})
            fleet.append(bot)
        return fleet

    @staticmethod
    def _signature(fleet) -> tuple[str, ...]:
        return tuple(sorted(getattr(bot, "token", "") for bot in fleet))

    def _wanted(self) -> tuple[str, ...]:
        tokens = {getattr(self.main_bot, "token", "")}
        tokens.update(p.token for p in bots.extras() if not self._waiting(p.token))
        return tuple(sorted(tokens))

    def _waiting(self, token: str) -> bool:
        failed = self._failed.get(token)
        return failed is not None and time.monotonic() < failed[0]

    def _tick(self) -> float:
        """Як довго чекати до наступної перевірки: до найближчого повтору, але не довше за reload."""
        if not self._failed:
            return self.reload_seconds
        soonest = min(retry_at for retry_at, _ in self._failed.values()) - time.monotonic()
        return max(min(0.5, self.reload_seconds), min(self.reload_seconds, soonest + 0.1))

    def _forget_stale(self) -> None:
        """Токени, яких більше немає в реєстрі, забуваємо разом із помилками."""
        alive = {p.token for p in bots.extras()}
        for cache in (self._ready, self._failed):
            for token in [t for t in cache if t not in alive and t != getattr(self.main_bot, "token", "")]:
                cache.pop(token, None)

    async def run(self) -> None:
        public_url = await _public_url()
        while not self.stopping.is_set():
            await bots.refresh(force=True)
            self._forget_stale()
            fleet = await self._fleet(public_url)
            signature = self._signature(fleet)
            names = [f"@{self._ready.get(b.token) or getattr(b, 'id', '?')}" for b in fleet[1:]]
            log.info("Polling для %d бот(ів)%s", len(fleet), f": основний і {', '.join(names)}" if names else "",
                     extra={"event": "bot.polling.start", "bots": len(fleet)})
            polling = asyncio.create_task(self.dp.start_polling(
                *fleet,
                handle_signals=False,
                close_bot_session=False,  # Сесії закриває власник пулу.
                polling_timeout=self.polling_timeout,
                backoff_config=BACKOFF,
                tasks_concurrency_limit=CONCURRENCY,
                # Даємо обробникам, що вже працюють, завершитись при перезапуску.
                tasks_shutdown_timeout=20,
            ))
            changed = await self._watch(polling, signature)
            if not changed:
                return
            self.restarts += 1

    async def _watch(self, polling: asyncio.Task, signature: tuple[str, ...]) -> bool:
        """Чекає зупинки або зміни набору ботів. True — потрібен перезапуск."""
        stopping = asyncio.create_task(self.stopping.wait())
        try:
            while True:
                done, _ = await asyncio.wait({polling, stopping}, timeout=self._tick(),
                                             return_when=asyncio.FIRST_COMPLETED)
                if polling in done:
                    polling.result()  # помилка polling — нагору, як і раніше
                    return False
                if stopping in done:
                    await self._halt(polling)
                    return False
                await bots.refresh(force=True)
                self._forget_stale()
                if self._wanted() != signature:
                    log.info("Набір ботів змінився — перезапускаємо polling",
                             extra={"event": "bot.polling.reload"})
                    await self._halt(polling)
                    return True
        finally:
            stopping.cancel()
            with suppress(asyncio.CancelledError):
                await stopping
            # Скасування ззовні (зупинка процесу) не лишає polling сиротою.
            if not polling.done():
                polling.cancel()
                with suppress(asyncio.CancelledError):
                    await polling

    async def _halt(self, polling: asyncio.Task) -> None:
        with suppress(RuntimeError):
            await self.dp.stop_polling()
        with suppress(asyncio.CancelledError):
            await polling


def install_signals(supervisor: Supervisor):
    """SIGTERM/SIGINT — м'яка зупинка polling. Повертає функцію зняття обробників."""
    loop = asyncio.get_running_loop()
    installed = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError, RuntimeError, ValueError):
            loop.add_signal_handler(sig, supervisor.stop)
            installed.append(sig)

    def remove() -> None:
        for sig in installed:
            with suppress(Exception):
                loop.remove_signal_handler(sig)
    return remove
