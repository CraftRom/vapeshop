"""Heartbeat фонових виконавців (A04).

Перемикач у панелі не запускає Docker-сервіс. Без цього модуля «розсилки
увімкнені» виглядало як «розсилки працюють», навіть коли scheduler не був
запущений зовсім (профіль ``workers`` не вмикається звичайним ``up -d``).

Кожен виконавець періодично перезаписує маленький JSON у спільному томі
``/data/heartbeats``. API читає вік файла: свіжий — виконавець живий. Файл
не містить секретів чи даних клієнтів: лише назву, збірку, pid і час.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from pathlib import Path

from shop.build import release_id

# Максимальний вік heartbeat, після якого виконавець вважається зупиненим.
# Запас ~6-8 інтервалів: короткий GC чи перевантажений диск не дає хибної тривоги.
WORKERS = {
    "scheduler": {"interval": 10, "max_age": 75, "title": "Планувальник"},
    "bot": {"interval": 15, "max_age": 120, "title": "Telegram-бот"},
    "maintenance": {"interval": 5, "max_age": 45, "title": "Виконавець резервних копій"},
}


def heartbeat_dir() -> Path:
    from shop.paths import DATA_ROOT
    return DATA_ROOT / "heartbeats"


def beat(service: str, *, directory: Path | None = None, now: float | None = None) -> None:
    if service not in WORKERS:
        raise ValueError("Невідомий виконавець")
    directory = directory or heartbeat_dir()
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"service": service, "build": release_id(), "pid": os.getpid(),
               "at": time.time() if now is None else now}
    temporary = directory / f".{service}.{os.getpid()}.tmp"
    fd = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o640)
    with os.fdopen(fd, "w") as handle:
        json.dump(payload, handle)
    os.replace(temporary, directory / f"{service}.json")


def state(service: str, *, directory: Path | None = None, now: float | None = None) -> dict:
    """{running, last_seen, age_seconds, build} — без винятків для відсутнього файла."""
    spec = WORKERS[service]
    path = (directory or heartbeat_dir()) / f"{service}.json"
    current = time.time() if now is None else now
    try:
        if path.is_symlink():
            raise OSError
        data = json.loads(path.read_text())
        at = float(data["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return {"service": service, "title": spec["title"], "running": False,
                "last_seen": None, "age_seconds": None, "build": None}
    age = max(0.0, current - at)
    return {"service": service, "title": spec["title"], "running": age <= spec["max_age"],
            "last_seen": at, "age_seconds": round(age), "build": str(data.get("build") or "")[:80]}


def states(*, directory: Path | None = None, now: float | None = None) -> dict[str, dict]:
    return {name: state(name, directory=directory, now=now) for name in WORKERS}


# A failed heartbeat is logged with its cause once, then at most every
# FAILURE_LOG_INTERVAL seconds: on the VPS a root-owned directory produced 539
# identical warnings without saying why.
FAILURE_LOG_INTERVAL = 600


async def pulse(service: str, stop: asyncio.Event, *, directory: Path | None = None,
                clock=time.monotonic) -> None:
    """Фонове завдання: heartbeat до сигналу зупинки. Збій диска не валить процес."""
    import logging
    log = logging.getLogger("worker_health")
    interval = WORKERS[service]["interval"]
    failing_since = last_logged = None
    suppressed = 0
    while not stop.is_set():
        try:
            await asyncio.to_thread(beat, service, directory=directory)
            if failing_since is not None:
                log.info("Heartbeat %s відновлено", service,
                         extra={"event": "worker.heartbeat.recovered", "worker": service,
                                "failedSeconds": round(clock() - failing_since)})
                failing_since = last_logged = None
                suppressed = 0
        except Exception as exc:
            now = clock()
            if failing_since is None:
                failing_since = now
            if last_logged is None or now - last_logged >= FAILURE_LOG_INTERVAL:
                target = directory or heartbeat_dir()
                log.warning("Не вдалося оновити heartbeat %s: %s", service, _describe(exc, target),
                            extra={"event": "worker.heartbeat.failed", "worker": service,
                                   "errorType": type(exc).__name__,
                                   "errno": getattr(exc, "errno", None), "path": str(target),
                                   "suppressed": suppressed})
                last_logged = now
                suppressed = 0
            else:
                suppressed += 1
        with contextlib.suppress(Exception):
            restart_if_requested(service)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop.wait(), interval)


_restarting = False


def restart_if_requested(service: str) -> bool:
    """Нові ENV з панелі: процес сам мʼяко завершується, Docker піднімає його знову.

    SIGTERM — той самий шлях, що й ``docker stop``: кожен виконавець має
    власний обробник і дочищає поточну роботу. Лише під наглядом Docker
    (ELFAR_SUPERVISED=1) — у розробці процес ніхто б не підняв.
    """
    global _restarting
    from shop import env_store
    if _restarting or not env_store.supervised() or not env_store.restart_due():
        return False
    _restarting = True
    import logging
    import signal
    logging.getLogger("worker_health").warning(
        "%s перезапускається, щоб прочитати нові змінні оточення", service,
        extra={"event": "worker.env.restart", "worker": service})
    os.kill(os.getpid(), signal.SIGTERM)
    return True


def _describe(exc: Exception, target: Path) -> str:
    if isinstance(exc, PermissionError):
        try:
            owner = target.stat().st_uid
        except OSError:
            owner = "?"
        return (f"немає права запису в {target} (власник uid {owner}, процес uid {os.getuid()}). "
                "Запустіть deploy.sh: крок data-init поверне права")
    return f"{type(exc).__name__}: {exc}"


# ------------------------------------------------------------ watchdog
# The heartbeat said whether a worker runs, but nobody looked: a bot that
# crashed at night was noticed only when customers wrote. The scheduler now
# checks the other workers every minute and tells the admin channel once
# when one goes silent and once when it is back.
DOWN_AFTER_SECONDS = 300
WATCHED = ("bot", "maintenance")


def outages(seen: dict, *, directory: Path | None = None, now: float | None = None,
            watched: tuple[str, ...] = WATCHED) -> tuple[list, list]:
    """(went_down, came_back) since the previous call; ``seen`` keeps the state.

    A worker that never wrote a heartbeat (not deployed, no bot token) is not
    an outage; one silent for DOWN_AFTER_SECONDS after running is.
    """
    down, back = [], []
    for name in watched:
        current = state(name, directory=directory, now=now)
        silent = current["last_seen"] is not None and current["age_seconds"] > DOWN_AFTER_SECONDS
        was_down = seen.get(name, False)
        if silent and not was_down:
            down.append(current)
        elif was_down and current["running"]:
            back.append(current)
        seen[name] = silent or (was_down and not current["running"])
    return down, back


def report(seen: dict, log, *, watched: tuple[str, ...] = WATCHED, directory: Path | None = None,
           now: float | None = None) -> tuple[list, list]:
    """Tell the admin channel once when a worker goes silent and once when it is back."""
    from shop import alerts
    down, back = outages(seen, directory=directory, now=now, watched=watched)
    for worker in down:
        log.error("%s не відповідає вже %s хв (остання позначка пульсу). Перевірте: "
                  "cd deploy && docker compose -f docker-compose.prod.yml ps; docker compose -f docker-compose.prod.yml logs --tail=100 %s",
                  worker["title"], worker["age_seconds"] // 60, worker["service"],
                  extra={"alert_key": "worker-down:" + worker["service"]})
    for worker in back:
        log.warning("%s знову працює", worker["title"])
        alerts.notify(f"{worker['title']} знову працює.", "worker-back:" + worker["service"])
    return down, back


async def watch(watched: tuple[str, ...], stop: asyncio.Event, log, *, every: float = 60.0) -> None:
    """Background loop for a long-running worker: the bot watches the scheduler,
    the scheduler watches the bot, so neither can stop unnoticed."""
    seen: dict = {}
    while not stop.is_set():
        try:
            report(seen, log, watched=watched)
        except Exception:
            log.exception("Помилка під час перевірки виконавців")
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every)


def all_silent(*, directory: Path | None = None, now: float | None = None) -> list[str]:
    """Workers that ran once and are silent now (for the deep health check)."""
    silent = []
    for name in WORKERS:
        current = state(name, directory=directory, now=now)
        if current["last_seen"] is not None and current["age_seconds"] > DOWN_AFTER_SECONDS:
            silent.append(name)
    return silent


def main(argv: list[str] | None = None) -> int:
    """Docker healthcheck: ``python -m shop.worker_health bot`` — код 0, якщо heartbeat свіжий."""
    import sys
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in WORKERS:
        print("usage: python -m shop.worker_health {" + ",".join(WORKERS) + "}", file=sys.stderr)
        return 2
    current = state(args[0])
    if current["running"]:
        return 0
    age = current["age_seconds"]
    print(f"{args[0]}: heartbeat " + ("відсутній" if age is None else f"застарів на {age} с"), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
