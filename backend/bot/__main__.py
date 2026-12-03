"""Запуск бота в режимі polling — для власного сервера."""
from __future__ import annotations

import asyncio
import logging

from aiogram.utils.backoff import BackoffConfig
from aiogram.types import BotCommand

from shop.logging_setup import setup as setup_logging

from bot.factory import build_bot, build_dispatcher
from bot.version import BOT_VERSION
from shop.db import init_db
from shop.config import settings
from shop.telegram_menu import storefront_url, sync_menu
from shop.repo.factory import open_repo
from shop.services.shop_settings import get_shop_settings

setup_logging("bot")
log = logging.getLogger("bot")
from bot.polling_log import install as install_polling_log  # noqa: E402
install_polling_log()


async def main() -> None:
    log.info("Бот %s запускається", BOT_VERSION,
             extra={"event": "bot.start", "version": BOT_VERSION})
    await init_db()

    bot = build_bot()
    try:
        me = await bot.get_me()
        await bot.set_my_commands([
            BotCommand(command="shop", description="Відкрити магазин"),
            BotCommand(command="orders", description="Мої замовлення"),
            BotCommand(command="ask", description="Написати менеджеру / техпідтримці"),
            BotCommand(command="done", description="Завершити звернення"),
            BotCommand(command="help", description="Довідка"),
        ])

        # Menu button зберігається на стороні Telegram і переживає деплої. Саме
        # тому старе значення https://www.elfar.pp.ua/app/ могло продовжувати
        # відкриватися після виправлення PUBLIC_URL. На кожному старті polling
        # синхронізуємо кнопку з актуальними налаштуваннями БД і канонічним host.
        try:
            async with open_repo() as repo:
                shop = await get_shop_settings(repo)
            public_url = shop.public_url or settings.public_url or ""
            shop_url = storefront_url(public_url)
            if await sync_menu(bot, public_url):
                log.info(
                    "Кнопку меню Telegram синхронізовано: %s", shop_url,
                    extra={"event": "bot.menu_button.updated", "shopUrl": shop_url},
                )
            else:
                log.warning(
                    "Кнопку меню Telegram не оновлено: PUBLIC_URL не https",
                    extra={"event": "bot.menu_button.skipped"},
                )
        except Exception:
            # Несправність Bot API під час синхронізації кнопки не має зупиняти
            # весь polling: /shop та inline-кнопки однаково лишаються доступними.
            log.exception(
                "Не вдалося синхронізувати кнопку меню Telegram",
                extra={"event": "bot.menu_button.failed"},
            )

        # Знімаємо вебхук: інакше Telegram не віддасть апдейти через polling.
        # pending updates НЕ стираємо. У журналі багато коректних SIGTERM під
        # час деплоїв; із drop_pending_updates=True кожен такий рестарт міг
        # мовчки викинути повідомлення, що прийшли між stop і наступним start.
        await bot.delete_webhook(drop_pending_updates=False)

        # 2026-09-09 Telegram повернув Flood control (retry after 5), а стандартний
        # backoff aiogram почав нові GetUpdates уже через ~1 c і потім отримав
        # серію 502. Мінімальна пауза 5 секунд не «лікує» сервер Telegram, але
        # не добиває його повторними запитами раніше за вказане в логах вікно.
        # Довший long-poll одночасно зменшує частоту GetUpdates у спокої.
        polling_backoff = BackoffConfig(
            min_delay=5.0,
            max_delay=30.0,
            factor=1.7,
            jitter=1.0,
        )
        dp = build_dispatcher()
        log.info("Бот @%s запущено в режимі polling", me.username)
        # A04: heartbeat only while polling is actually running.
        from shop.worker_health import pulse
        stop_heartbeat = asyncio.Event()
        heartbeat = asyncio.create_task(pulse("bot", stop_heartbeat))
        # The scheduler watches the bot; the bot watches the scheduler.
        from shop.worker_health import watch
        watchdog = asyncio.create_task(watch(("scheduler",), stop_heartbeat, log))
        try:
            await dp.start_polling(
                bot,
                close_bot_session=False,  # Сесію закриває зовнішній finally.
                polling_timeout=30,
                backoff_config=polling_backoff,
            )
        finally:
            stop_heartbeat.set()
            await heartbeat
            await watchdog
    except Exception:
        log.exception("Робота бота завершилася помилкою",
                      extra={"event": "bot.run.failed"})
        raise
    finally:
        # start_polling закриває сесію лише після входу у свій цикл.
        # Помилки get_me / команд / webhook і скасування старту теж мають
        # звільняти HTTP-з’єднання; один власник закриває його рівно один раз.
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Зупинено")
