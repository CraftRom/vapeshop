"""Значення від клієнта, яких не приймає база, — це 404/422, а не 500.

Шлях `/api/orders/2147483648` чи тіло з числом понад int32 доходили до
Postgres: asyncpg відмовлявся закодувати аргумент, SQLAlchemy загортав це в
DBAPIError, і клієнт бачив 500, а журнал — трасу «помилки сервера». Так
поводились ~150 маршрутів (панель, сайт, Mini App), тож це один обробник на
весь застосунок, а не перевірка в кожному маршруті.

Ловимо лише помилки *вхідних даних*: значення поза діапазоном типу, текст
замість числа, задовгий рядок. Ділення на нуль чи порушення ключів — помилки
коду або гонки, вони лишаються 500 і видні в журналі.
"""
from __future__ import annotations

import logging

from fastapi import Request
from fastapi.responses import JSONResponse

log = logging.getLogger("api.request")


def _input_error_types() -> tuple[type[BaseException], ...]:
    import asyncpg.exceptions as pg
    from asyncpg.exceptions import _base

    # _base.DataError — «invalid query input»: asyncpg не зміг закодувати
    # аргумент (наприклад, 99999999999999999999 для integer).
    # CharacterNotInRepertoireError — байт NUL (\x00) у тексті: Postgres його
    # не зберігає, а прийти він може з будь-якого текстового поля форми.
    return (_base.DataError, pg.NumericValueOutOfRangeError, pg.InvalidTextRepresentationError,
            pg.StringDataRightTruncationError, pg.CharacterNotInRepertoireError, OverflowError)


def is_input_error(exc: BaseException | None) -> bool:
    """Чи спричинене виняток значенням, яке надіслав клієнт."""
    kinds = _input_error_types()
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, kinds):
            return True
        exc = getattr(exc, "orig", None) or exc.__cause__ or exc.__context__
    return False


async def database_input_error(request: Request, exc: Exception):
    """Обробник для sqlalchemy.exc.DBAPIError: вхідні дані — 404/422, решта — далі як 500."""
    if not is_input_error(exc):
        raise exc
    # Читання неіснуючого id — «не знайдено»; зміна — некоректний запит.
    status = 404 if request.method in ("GET", "HEAD") else 422
    log.warning(
        "База не прийняла значення із запиту → %s", status,
        extra={"event": "http.db_input_rejected", "path": request.url.path,
               "method": request.method, "status": status,
               "error": type(getattr(exc, "orig", exc)).__name__},
    )
    detail = "Не знайдено" if status == 404 else "Некоректне значення в запиті"
    return JSONResponse(status_code=status, content={"detail": detail}, headers={"Cache-Control": "no-store"})
