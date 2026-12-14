"""Короткі збої бази/Redis у scheduler і maintenance — попередження; довгі — помилка (shop/worker_outage.py)."""
import logging
import socket

import asyncpg.exceptions as pg
import pytest
from sqlalchemy.exc import DBAPIError

from shop import worker_outage
from shop.worker_outage import is_dependency_outage, log_failure


@pytest.fixture(autouse=True)
def _fresh():
    worker_outage._episodes.clear()
    yield
    worker_outage._episodes.clear()


def _db(cause):
    adapted = Exception("adapted")
    adapted.__cause__ = cause
    return DBAPIError("SELECT 1", {}, adapted)


def test_outages_are_recognised():
    assert is_dependency_outage(socket.gaierror(-3, "Temporary failure in name resolution"))
    assert is_dependency_outage(_db(pg.CannotConnectNowError("the database system is starting up")))
    assert is_dependency_outage(ConnectionRefusedError())
    import redis.exceptions as rx
    assert is_dependency_outage(rx.ConnectionError("Redis host redis не резолвиться"))


def test_code_errors_are_not_outages():
    assert not is_dependency_outage(KeyError("x"))
    assert not is_dependency_outage(_db(pg.UniqueViolationError("duplicate key")))


def test_short_outage_is_a_warning_without_traceback(caplog):
    caplog.set_level(logging.DEBUG)
    log = logging.getLogger("qa.outage")
    log_failure(log, "Помилка під час перевірки розсилок", socket.gaierror(-3, "dns"), now=0)
    log_failure(log, "Помилка під час перевірки розсилок", socket.gaierror(-3, "dns"), now=10)
    records = [r for r in caplog.records if r.name == "qa.outage"]
    assert len(records) == 1  # повтор у межах хвилини не пишеться
    assert records[0].levelno == logging.WARNING and records[0].exc_info is None
    assert records[0].event == "worker.dependency_unavailable"


def test_long_outage_escalates_to_error(caplog):
    caplog.set_level(logging.DEBUG)
    log = logging.getLogger("qa.outage")
    for t in range(0, 400, 30):
        log_failure(log, "Помилка під час housekeeping", socket.gaierror(-3, "dns"), now=t)
    levels = [r.levelno for r in caplog.records if r.name == "qa.outage"]
    assert levels[0] == logging.WARNING and logging.ERROR in levels


def test_new_episode_after_recovery_starts_as_warning(caplog):
    caplog.set_level(logging.DEBUG)
    log = logging.getLogger("qa.outage")
    for t in range(0, 400, 30):
        log_failure(log, "m", socket.gaierror(-3, "dns"), now=t)
    caplog.clear()
    log_failure(log, "m", socket.gaierror(-3, "dns"), now=2000)
    assert [r.levelno for r in caplog.records if r.name == "qa.outage"] == [logging.WARNING]


def test_other_errors_stay_errors_with_traceback(caplog):
    caplog.set_level(logging.DEBUG)
    log = logging.getLogger("qa.outage")
    try:
        raise KeyError("boom")
    except KeyError:
        log_failure(log, "Помилка під час housekeeping")
    record = [r for r in caplog.records if r.name == "qa.outage"][0]
    assert record.levelno == logging.ERROR and record.exc_info is not None


def test_backup_failure_is_never_downgraded():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "scheduler/__main__.py").read_text()
    assert "log.exception(\"Помилка під час бекапу\")" in source

