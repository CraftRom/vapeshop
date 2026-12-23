"""Запуск бота в режимі polling — для власного сервера."""
from __future__ import annotations

import asyncio
import logging

from shop.logging_setup import setup as setup_logging

from bot.factory import build_bot, build_dispatcher
from shop.config import settings
from bot.runner import Supervisor, _public_url, install_signals, prepare
from bot.version import BOT_VERSION
from shop import bots
from shop.db import init_db

setup_logging("bot")
log = logging.getLogger("bot")
from bot.polling_log import install as install_polling_log  # noqa: E402
install_polling_log()


WAIT_CHECK_SECONDS = 15


def _stop_event() -> asyncio.Event:
    """SIGTERM/SIGINT → подія: очікування завершується чисто, з кодом 0."""
    import signal
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    return stop


async def wait_for_token(reason: str) -> None:
    """Без робочого основного токена бот не падає в циклі перезапусків, а чекає.

    Раніше порожній чи відкликаний BOT_TOKEN валив процес, Docker піднімав
    його знову — і так кожні кілька секунд, з помилкою й сповіщенням
    щоразу. Тепер процес чекає: після збереження токена в панелі й
    «Застосувати зараз» запит на перезапуск завершує очікування.
    """
    from shop.worker_health import restart_if_requested
    failed = settings.bot_token or ""
    log.warning("Бот не запущено: %s. Задайте BOT_TOKEN у панелі (Налаштування → "
                "Змінні оточення → Підключення бота) і натисніть «Застосувати зараз»",
                reason, extra={"event": "bot.waiting_token", "reason": reason})
    stop = _stop_event()
    while not stop.is_set():
        try:
            if restart_if_requested("bot") or token_saved(failed):
                return
        except Exception:
            # Не зупиняємо очікування, але й не ховаємо збій повністю.
            log.debug("Перевірка токена/перезапуску не вдалася", exc_info=True)
        try:
            await asyncio.wait_for(stop.wait(), WAIT_CHECK_SECONDS)
        except asyncio.TimeoutError:
            pass


def token_saved(failed: str) -> bool:
    """У панелі зберегли новий BOT_TOKEN: бот, що чекає, перезапускається сам.

    Раніше після «Зберегти» треба було ще натиснути «Застосувати зараз»;
    без цього бот чекав далі, хоча токен уже лежав у файлі. Процесу, що
    чекає, перезапуск нічого не коштує. Лише під наглядом Docker
    (ELFAR_SUPERVISED=1): інакше його ніхто не підняв би.
    """
    import os
    import signal
    from shop import env_store
    if not env_store.supervised():
        return False
    values, _ = env_store.read()
    token = (values.get("bot_token") or "").strip()
    if not token or token == failed:
        return False
    log.warning("У панелі збережено новий BOT_TOKEN — бот перезапускається, щоб його прочитати",
                extra={"event": "bot.token_saved"})
    os.kill(os.getpid(), signal.SIGTERM)
    return True


async def connect(bot, public_url: str) -> str | None:
    """prepare() з повторами на мережевих збоях. None — Telegram не прийняв токен."""
    from aiogram.exceptions import (
        TelegramNetworkError, TelegramNotFound, TelegramServerError, TelegramUnauthorizedError,
    )
    from bot.runner import retry_delay
    from shop.worker_health import restart_if_requested
    attempt = 0
    stop = None
    while True:
        try:
            return await prepare(bot, public_url)
        except (TelegramUnauthorizedError, TelegramNotFound):
            return None
        except (TelegramNetworkError, TelegramServerError, OSError, asyncio.TimeoutError) as exc:
            attempt += 1
            delay = retry_delay(exc, attempt)
            log.warning("Telegram недоступний на старті (%s), повтор через %d с",
                        type(exc).__name__, delay,
                        extra={"event": "bot.start.retry", "attempt": attempt, "delay": delay})
            stop = stop or _stop_event()
            try:
                restart_if_requested("bot")
            except Exception:
                log.debug("Перевірка запиту на перезапуск не вдалася", exc_info=True)
            try:
                await asyncio.wait_for(stop.wait(), delay)
            except asyncio.TimeoutError:
                continue
            raise SystemExit(0)


async def main() -> None:
    log.info("Бот %s запускається", BOT_VERSION,
             extra={"event": "bot.start", "version": BOT_VERSION})
    if not (settings.bot_token or "").strip():
        await wait_for_token("BOT_TOKEN не задано")
        return
    try:
        bot = build_bot()
    except Exception:
        # aiogram перевіряє формат токена ще в конструкторі
        await wait_for_token("BOT_TOKEN має неправильний формат")
        return
    await init_db()

    bots.adopt(bot)
    try:
        public_url = await _public_url()
        username = await connect(bot, public_url)
        if username is None:
            await wait_for_token("Telegram не прийняв BOT_TOKEN (відкликано або помилка)")
            return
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
