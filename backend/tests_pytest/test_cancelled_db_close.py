"""Client disconnects must not turn into pool ERRORs.

Production log: "Exception terminating connection ... CancelledError: Cancelled
via cancel scope ... BaseHTTPMiddleware.__call__.<locals>.call_next.<locals>.coro".
A dashboard tab closed its SSE stream; StreamingResponse cancelled the
generator while the per-heartbeat auth check was inside a SELECT, SQLAlchemy
invalidated the connection and the terminate was cancelled too.
"""
import asyncio
import logging
import os
import sys
from pathlib import Path

import anyio
import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("JWT_SECRET", "t" * 32)
os.environ.setdefault("BOT_TOKEN", "777001:TESTTOKEN")


def _pool_record(exc: BaseException, level=logging.ERROR) -> logging.LogRecord:
    try:
        raise exc
    except BaseException:
        return logging.LogRecord("sqlalchemy.pool.impl.AsyncAdaptedQueuePool", level, __file__, 1,
                                 "Exception terminating connection %r", ("conn",), sys.exc_info())


def test_pool_cancel_filter_downgrades_only_cancellation():
    from shop.logging_setup import PoolCancelFilter

    cancelled = _pool_record(asyncio.CancelledError("Cancelled via cancel scope"))
    assert PoolCancelFilter().filter(cancelled)
    assert cancelled.levelno == logging.INFO and cancelled.exc_info is None

    real = _pool_record(OSError("connection reset"))
    assert PoolCancelFilter().filter(real)
    assert real.levelno == logging.ERROR and real.exc_info is not None


def test_pool_cancel_filter_is_attached_to_the_pool_logger():
    from shop.logging_setup import PoolCancelFilter, setup

    os.environ["ALERTS"] = "0"
    setup("api")
    logger = logging.getLogger("sqlalchemy.pool.impl.AsyncAdaptedQueuePool")
    assert sum(isinstance(f, PoolCancelFilter) for f in logger.filters) == 1
    setup("api")  # repeated setup must not stack filters
    assert sum(isinstance(f, PoolCancelFilter) for f in logger.filters) == 1


def test_session_close_finishes_inside_a_cancelled_scope():
    from shop.db import close_session

    class SlowSession:
        closed = False

        async def close(self):
            await anyio.sleep(0.05)  # ROLLBACK round trip
            self.closed = True

    session = SlowSession()

    async def main():
        with anyio.CancelScope() as scope:
            scope.cancel()
            await close_session(session)

    anyio.run(main)
    assert session.closed


def test_staff_check_is_shielded_from_stream_cancellation(monkeypatch):
    from api.routers import realtime
    import api.auth as auth

    finished = []

    async def slow_principal(request, creds, repo):
        await anyio.sleep(0.05)  # the SELECT the disconnect used to interrupt
        finished.append(True)
        return "principal"

    async def fake_repo():
        yield object()

    async def no_creds(request):
        return None

    monkeypatch.setattr(auth, "_request_principal", slow_principal)
    monkeypatch.setattr(auth, "security", no_creds)

    class App:
        dependency_overrides = {}

    class Req:
        app = App()

    from shop.repo.factory import get_repo
    App.dependency_overrides[get_repo] = fake_repo

    async def main():
        with anyio.CancelScope() as scope:
            async with anyio.create_task_group() as tg:
                tg.start_soon(realtime._check_staff, Req())
                await anyio.sleep(0.01)
                scope.cancel()  # what StreamingResponse does on http.disconnect

    anyio.run(main)
    assert finished == [True]


@pytest.mark.parametrize("status", [200, 404])
def test_request_log_is_pure_asgi_and_sets_request_id(status, caplog):
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from api.request_log import RequestLogMiddleware

    assert not issubclass(RequestLogMiddleware, BaseHTTPMiddleware)

    async def endpoint(request):
        return PlainTextResponse("x", status_code=status)

    app = Starlette(routes=[Route("/p", endpoint)])
    app.add_middleware(RequestLogMiddleware)
    with caplog.at_level(logging.INFO, logger="api.request"):
        response = TestClient(app).get("/p", headers={"x-request-id": "abcdef123456"})
    assert response.status_code == status
    assert response.headers["x-request-id"] == "abcdef123456"
    record = next(r for r in caplog.records if getattr(r, "event", "") == "http.request")
    assert record.status == status and record.requestId == "abcdef123456"
