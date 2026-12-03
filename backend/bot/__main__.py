"""Запуск бота в режимі polling — для власного сервера."""
from __future__ import annotations

import asyncio
import logging

from shop.logging_setup import setup as setup_logging

from bot.factory import build_bot, build_dispatcher
from bot.runner import Supervisor, _public_url, install_signals, prepare
from bot.version import BOT_VERSION
from shop import bots
from shop.db import init_db

setup_logging("bot")
log = logging.getLogger("bot")
from bot.polling_log import install as install_polling_log  # noqa: E402
install_polling_log()


async def main() -> None:
    log.info("Бот %s запускається", BOT_VERSION,
             extra={"event": "bot.start", "version": BOT_VERSION})
    await init_db()

    bot = build_bot()
    bots.adopt(bot)
    try:
        public_url = await _public_url()
        username = await prepare(bot, public_url)
        dp = build_dispatcher()
        log.info("Бот @%s запущено в режимі polling", username)
        # A04: heartbeat only while polling is actually running.
        from shop.worker_health import pulse
        stop_heartbeat = asyncio.Event()
        heartbeat = asyncio.create_task(pulse("bot", stop_heartbeat))
        # The scheduler watches the bot; the bot watches the scheduler.
        from shop.worker_health import watch
        watchdog = asyncio.create_task(watch(("scheduler",), stop_heartbeat, log))
        # Основний бот і всі додаткові з панелі — паралельно, одним диспетчером.
        supervisor = Supervisor(dp, bot)
        remove_signals = install_signals(supervisor)
        try:
            await supervisor.run()
        finally:
            remove_signals()
            stop_heartbeat.set()
            await heartbeat
            await watchdog
    except Exception:
        log.exception("Робота бота завершилася помилкою",
                      extra={"event": "bot.run.failed"})
        raise
    finally:
        # Помилки get_me / команд / webhook і скасування старту теж мають
        # звільняти HTTP-з’єднання; один власник закриває їх рівно один раз.
        await bots.close_all()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Зупинено")
