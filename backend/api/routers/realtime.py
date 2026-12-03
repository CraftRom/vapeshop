from __future__ import annotations

import json
import time

import anyio
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse

from api.auth import Principal
from shop.services.realtime import subscribe_order_events

router = APIRouter()
STREAM_MAX_SECONDS = 5 * 60
# Перевірка сесії — кілька легких SELECT. Довше чекати немає сенсу: якщо
# база не відповіла, потік краще закрити, клієнт перепідключиться.
AUTH_CHECK_TIMEOUT = 10


async def _check_staff(request: Request) -> Principal:
    """require_staff із короткоживучою сесією БД, екранований від скасування.

    Це головне виправлення помилки «Exception terminating connection ...
    CancelledError: Cancelled via cancel scope ... call_next.coro».
    Потік перевіряє сесію менеджера на кожному heartbeat. Коли менеджер
    закриває вкладку, StreamingResponse отримує http.disconnect і скасовує
    свою task group. Якщо скасування влучало посеред SELECT, SQLAlchemy
    мусив викинути зʼєднання з пулу (стан протоколу невідомий), а розрив
    теж отримував скасування — і пул писав ERROR із трейсбеком, який ішов
    сповіщенням у Telegram. Перевірка коротка, тож даємо їй завершитися,
    а скасування доставляється одразу після.

    Початкова перевірка теж іде тут, а не через Depends(get_repo): сесія
    залежності жила б до кінця 5-хвилинного потоку, хоча потрібна лише
    на мить.
    """
    from shop.repo.factory import get_repo
    from api.auth import _request_principal, security

    dependency = request.app.dependency_overrides.get(get_repo, get_repo)
    with anyio.fail_after(AUTH_CHECK_TIMEOUT, shield=True):
        generator = dependency()
        try:
            repo = await generator.__anext__()
            return await _request_principal(request, await security(request), repo)
        finally:
            await generator.aclose()


def _frame(payload: dict) -> str:
    return (
        f"id: {payload.get('eventId', '')}\n"
        f"event: {'support' if payload.get('kind') == 'support.changed' else 'order'}\n"
        f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"
    )


@router.get("/orders")
async def order_events(request: Request):
    """Авторизований live-stream інвалідації замовлень та підтримки.

    Стрім навмисно закривається раз на 5 хвилин: reconnect повторно проходить
    require_staff, тому вимкнений менеджер не тримає старе з'єднання до кінця
    JWT. Тексти повідомлень та приватні дані через SSE не віддаються:
    тільки ID зміненого замовлення/звернення і тип події.
    """
    try:
        await _check_staff(request)
    except TimeoutError:
        raise HTTPException(503, "База даних не відповідає, повторіть пізніше")

    async def generate():
        started = time.monotonic()
        yield "retry: 1500\nevent: ready\ndata: {}\n\n"
        async for payload in subscribe_order_events():
            # Re-check credentials on each event/heartbeat using a fresh DB session.
            # Logout and password/role changes close an already open stream too.
            try:
                await _check_staff(request)
            except (HTTPException, TimeoutError):
                yield "event: session-ended\ndata: {}\n\n"
                break
            if time.monotonic() - started >= STREAM_MAX_SECONDS:
                yield "event: reconnect\ndata: {}\n\n"
                break
            if payload is None:
                yield ": heartbeat\n\n"
                continue
            yield _frame(payload)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
