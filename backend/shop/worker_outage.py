"""Короткий збій бази чи Redis у фонових сервісах — попередження, а не помилка.

Журнал 14.12 (деплой обох магазинів): поки контейнери перестворювались,
maintenance писав ERROR «Не вдалося продовжити імпорт каталогу» (Redis не
резолвився), scheduler — «Помилка під час перевірки розсилок» (база ще
стартувала), і обидва надсилали сповіщення. Через 20 с усе працювало: це
хибна тривога на кожен деплой.

Тепер такі збої пишуться попередженням без траси, не частіше разу на
хвилину. Якщо збій триває понад 5 хвилин — це вже аварія: запис стає
помилкою (і сповіщенням), не частіше разу на 5 хвилин. Будь-яка інша
помилка, як і раніше, — ERROR з трасою.
"""
from __future__ import annotations

import errno
import logging
import socket
import sys
import time

ESCALATE_AFTER = 300.0   # секунд безперервного збою до ERROR
WARN_EVERY = 60.0
ERROR_EVERY = 300.0
EPISODE_GAP = 120.0      # пауза між збоями, після якої це вже новий епізод

_CONNECTION_ERRNOS = {errno.ECONNREFUSED, errno.ECONNRESET, errno.EHOSTUNREACH, errno.ENETUNREACH}
_episodes: dict[str, dict] = {}


def _outage_types() -> tuple[type[BaseException], ...]:
    kinds: list[type[BaseException]] = [socket.gaierror, ConnectionError]
    try:
        import asyncpg.exceptions as pg
        kinds += [pg.CannotConnectNowError, pg.PostgresConnectionError, pg.AdminShutdownError,
                  pg.CrashShutdownError, pg.TooManyConnectionsError]
    except ImportError:  # pragma: no cover
        pass
    try:
        import redis.exceptions as rx
        kinds += [rx.ConnectionError, rx.TimeoutError]
    except ImportError:  # pragma: no cover
        pass
    return tuple(kinds)


def is_dependency_outage(exc: BaseException | None) -> bool:
    """Чи це недоступність бази/Redis/мережі, а не помилка коду."""
    kinds = _outage_types()
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, kinds):
            return True
        if isinstance(exc, OSError) and exc.errno in _CONNECTION_ERRNOS:
            return True
        exc = getattr(exc, "orig", None) or exc.__cause__ or exc.__context__
    return False


def _root(exc: BaseException) -> BaseException:
    seen: set[int] = set()
    while id(exc) not in seen:
        seen.add(id(exc))
        nxt = getattr(exc, "orig", None) or exc.__cause__ or exc.__context__
        if nxt is None:
            break
        exc = nxt
    return exc


def log_failure(logger: logging.Logger, message: str, exc: BaseException | None = None,
                *, now: float | None = None) -> None:
    """Викликати з except: збій залежності — WARNING (довгий — ERROR), решта — ERROR з трасою."""
    exc = exc if exc is not None else sys.exc_info()[1]
    if not is_dependency_outage(exc):
        _episodes.pop(message, None)
        logger.error(message, exc_info=exc)
        return
    now = time.monotonic() if now is None else now
    episode = _episodes.get(message)
    if episode is None or now - episode["seen"] > EPISODE_GAP:
        episode = _episodes[message] = {"first": now, "logged": None, "level": None}
    episode["seen"] = now
    lasting = now - episode["first"]
    level = logging.ERROR if lasting >= ESCALATE_AFTER else logging.WARNING
    every = ERROR_EVERY if level == logging.ERROR else WARN_EVERY
    if episode["logged"] is not None and episode["level"] == level and now - episode["logged"] < every:
        return
    episode["logged"], episode["level"] = now, level
    root = _root(exc)
    logger.log(level, "%s: тимчасово недоступна база, Redis або мережа (%s: %s), %d с",
               message, type(root).__name__, str(root)[:160], int(lasting),
               extra={"event": "worker.dependency_unavailable", "durationSeconds": int(lasting),
                      "errorType": type(root).__name__})
