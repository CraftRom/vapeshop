"""Smoke-перевірка магазину зсередини контейнера api після деплою.

Запуск: ``docker compose exec -T api python -m shop.release_check``
(це робить ``deploy/smoke.sh``). Доповнює ``deploy/check-public-routes.py``:
та перевіряє маршрути ззовні, а ця — чи магазин справді працює:

  • готовність релізу — та сама, що в /api/system/readiness: база, міграції,
    Redis, бот, планувальник і копії живі й на новій збірці;
  • довідник Нової пошти відповідає з ключем із налаштувань;
  • у журналі API немає свіжих відповідей 5xx.

Виводить рядки ``OK``/``WARN``/``FAIL`` без секретів і даних клієнтів;
код виходу 1, якщо є хоч один ``FAIL``.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Після деплою воркери перезапускаються й пишуть перший heartbeat не одразу
# (до max_age у shop/worker_health.py), тож готовність перепитуємо.
READINESS_WAIT_SECONDS = 150
READINESS_POLL_SECONDS = 10
# Скільки хвилин журналу API дивимось на відповіді 5xx.
ERROR_WINDOW_MINUTES = 15
# Скільки останніх байтів журналу читати: файл ротується по 10 МБ.
LOG_TAIL_BYTES = 4 * 1024 * 1024
NP_PROBE_QUERY = "Київ"


async def check_readiness(*, wait: float = READINESS_WAIT_SECONDS,
                          poll: float = READINESS_POLL_SECONDS) -> list[tuple[str, str]]:
    from api.routers.system import readiness_report
    from shop.repo.factory import open_repo

    deadline = time.monotonic() + wait
    while True:
        async with open_repo() as repo:
            report = await readiness_report(repo)
        if report["ready"] or time.monotonic() >= deadline:
            break
        await asyncio.sleep(poll)
    if report["ready"]:
        return [("OK", f"готовність релізу {report['build']}: база, міграції, Redis, воркери")]
    return [("FAIL", f"готовність: {problem}") for problem in report["problems"]]


async def check_novaposhta() -> list[tuple[str, str]]:
    from shop.repo.factory import open_repo
    from shop.services import novaposhta as np
    from shop.services.shop_settings import get_shop_settings

    async with open_repo() as repo:
        shop = await get_shop_settings(repo)
    key = (shop.novaposhta_api_key or "").strip()
    if not key:
        return [("WARN", "ключ Нової пошти не задано: покупці вводять місто й відділення вручну")]
    try:
        found = await np.search_settlements(key, NP_PROBE_QUERY)
    except np.NovaPoshtaError as exc:
        return [("FAIL", f"довідник Нової пошти: {exc}")]
    if not found:
        return [("FAIL", f"довідник Нової пошти не знайшов «{NP_PROBE_QUERY}»")]
    return [("OK", "довідник Нової пошти відповідає")]


def recent_server_errors(path: Path, *, now: datetime | None = None,
                         minutes: int = ERROR_WINDOW_MINUTES) -> Counter:
    """Відповіді 5xx у журналі API за останні ``minutes`` хвилин, за шляхом."""
    since = (now or datetime.now(timezone.utc)) - timedelta(minutes=minutes)
    errors: Counter = Counter()
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - LOG_TAIL_BYTES))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return errors
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or not str(record.get("status", "")).startswith("5"):
            continue
        try:
            at = datetime.fromisoformat(str(record.get("time")))
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        if at >= since:
            errors[f"{record.get('status')} {record.get('path', '?')}"] += 1
    return errors


def check_server_errors(path: Path | None = None) -> list[tuple[str, str]]:
    from shop.paths import logs_dir

    errors = recent_server_errors(path or logs_dir() / "api.log")
    if not errors:
        return [("OK", f"журнал API: без відповідей 5xx за {ERROR_WINDOW_MINUTES} хв")]
    top = ", ".join(f"{name} ×{count}" for name, count in errors.most_common(3))
    # Попередження, а не провал: частину 5xx дають самі зовнішні сервіси.
    return [("WARN", f"журнал API: {sum(errors.values())} відповідей 5xx за {ERROR_WINDOW_MINUTES} хв ({top})")]


async def run() -> list[tuple[str, str]]:
    results = await check_readiness()
    results += await check_novaposhta()
    results += check_server_errors()
    return results


def main() -> int:
    results = asyncio.run(run())
    for level, text in results:
        print(f"{level:4} {text}")
    return 1 if any(level == "FAIL" for level, _ in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
