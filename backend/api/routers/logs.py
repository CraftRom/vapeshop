"""Читання журналу для панелі.

Доступ лише системному адміністраторові: у записах є IP клієнтів, логіни,
шляхи запитів і тексти помилок. Це не те, що варто відкривати кожному,
хто керує каталогом.

Два способи дивитися на журнал:

  • за розділом — сайт, панель, Mini App, бот, інтеграції… Так питають,
    коли щось зламалось: «що з сайтом», а не «що в api.log». Розділ
    збирає записи з кількох файлів і зводить їх в одну стрічку за часом;
  • за файлом сервісу — як лежить на диску. Лишився для сумісності й для
    тих, хто розбирається саме з процесом.

Читаємо файли з кінця і разом із прокрученими копіями (api.log.1, …).
Раніше бралися лише останні 2 МБ поточного файлу: фільтр «за вчора»
повертав порожнечу, щойно журнал прокручувався, хоча записи лежали поруч.
Тепер межа — бюджет на один запит (SCAN_BYTES): він не дає сторінці
з'їсти памʼять, а відповідь чесно каже, якщо в нього вперлися.
"""
from __future__ import annotations

import heapq
import json
import re
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from api.auth import Principal, require_sysadmin
from shop.log_sections import BY_ID as SECTION_BY_ID
from shop.log_sections import SECTIONS, classify
from shop.log_sections import describe as describe_sections
from shop.repo.base import Repository
from shop.repo.factory import get_repo

router = APIRouter(prefix="/api/logs", tags=["logs"])

# Перелік, а не читання каталогу: ім'я сервісу приходить із запиту й
# підставляється у шлях. Білий список — єдиний надійний захист від
# «../../etc/passwd», і він же документує, що взагалі є в системі.
# security стоїть першим навмисно: це окремий потік, а не рівень у
# спільному файлі — подій там на порядки менше, і серед тисяч записів про
# каталог вони губилися б безслідно.
SERVICES = ("security", "storefront", "api", "bot", "scheduler", "maintenance")

LEVELS = ("debug", "info", "warning", "error", "critical")

# Префікс назви файлу при скачуванні. Латиниця навмисно: кирилицю в
# назві браузер передає відсотковим кодуванням.
FILE_PREFIX = "elfar"

# Скільки байтів журналу максимум перебирає один запит панелі. Це близько
# двохсот тисяч записів — більше, ніж є за добу навіть у жвавий день.
SCAN_BYTES = 64 * 1024 * 1024
_CHUNK = 256 * 1024


def _log_path(service: str) -> Path:
    if service not in SERVICES:
        raise HTTPException(404, f"Невідомий сервіс: {service}")
    from shop.paths import logs_dir

    return logs_dir() / f"{service}.log"


def _section_or_404(section: str):
    item = SECTION_BY_ID.get(section)
    if item is None:
        raise HTTPException(404, f"Невідомий розділ: {section}")
    return item


def _day_start(value: str) -> str:
    """«2026-08-26» → межа, з якої починається доба."""
    value = value.strip()
    if not value:
        return ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise HTTPException(422, f"Дата має бути у форматі РРРР-ММ-ДД, отримано: {value}")
    return f"{value}T00:00:00"


def _day_end(value: str) -> str:
    """«2026-08-26» → межа, якою доба закінчується, включно."""
    value = value.strip()
    if not value:
        return ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise HTTPException(422, f"Дата має бути у форматі РРРР-ММ-ДД, отримано: {value}")
    return f"{value}T23:59:59.999999+99:99"


def _parse(line: str) -> dict | None:
    """Рядок журналу як словник. Небитий JSON — обов'язкова умова.

    Сторонні бібліотеки інколи пишуть у stdout повз наш обробник, і такі
    рядки в файл не потрапляють. Але якщо колись потраплять — краще їх
    тихо пропустити, ніж завалити всю сторінку.
    """
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        record = json.loads(line)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _rotated(path: Path) -> list[Path]:
    """Прокручені файли поруч із поточним: api.log.1, api.log.2, …

    Від нових до старих: .1 — найсвіжіша копія. Сортуємо за числом, а не
    за рядком, інакше .10 опинявся б між .1 і .2.
    """
    if not path.parent.exists():
        return []
    found = []
    for item in path.parent.glob(f"{path.name}.*"):
        suffix = item.name[len(path.name) + 1:]
        if suffix.isdigit():
            found.append((int(suffix), item))
    return [item for _, item in sorted(found)]


def _files(service: str) -> list[Path]:
    """Поточний файл і прокручені копії, від нових до старих."""
    path = _log_path(service)
    return ([path] if path.exists() else []) + _rotated(path)


def _usage(path: Path) -> dict:
    """Скільки місця займає журнал сервісу разом із прокрученими файлами."""
    current = path.stat().st_size if path.exists() else 0
    rotated = _rotated(path)
    archived = sum(p.stat().st_size for p in rotated if p.exists())
    return {
        "sizeBytes": current,
        "rotatedBytes": archived,
        "rotatedFiles": len(rotated),
        "totalBytes": current + archived,
    }


# ------------------------------------------------------------ читання


class _Budget:
    """Скільки ще байтів можна прочитати в межах одного запиту."""

    def __init__(self, limit: int = SCAN_BYTES) -> None:
        self.left = limit
        self.lines = 0
        self.exhausted = False

    def take(self, size: int) -> bool:
        if self.left <= 0:
            self.exhausted = True
            return False
        self.left -= size
        return True


def _reverse_lines(path: Path, budget: _Budget):
    """Рядки файлу від останнього до першого, шматками з кінця."""
    try:
        handle = path.open("rb")
    except OSError:
        return
    with handle:
        handle.seek(0, 2)
        position = handle.tell()
        rest = b""
        while position > 0:
            size = min(_CHUNK, position)
            if not budget.take(size):
                return
            position -= size
            handle.seek(position)
            block = handle.read(size) + rest
            lines = block.split(b"\n")
            rest = lines[0]
            for line in reversed(lines[1:]):
                if line:
                    yield line
        if rest:
            yield rest


def _with_section(record: dict, service: str) -> dict:
    record.setdefault("service", service)
    # Старі рядки, записані до появи розділів, отримують розділ тут — тим
    # самим правилом, яким його ставить форматер.
    if record.get("section") not in SECTION_BY_ID:
        record["section"] = classify(record)
    return record


def _records(service: str, budget: _Budget):
    """Записи одного сервісу від нових до старих, через усі його файли."""
    for path in _files(service):
        for raw in _reverse_lines(path, budget):
            budget.lines += 1
            record = _parse(raw.decode("utf-8", errors="replace"))
            if record is not None:
                yield _with_section(record, service)


def _time_key(record: dict) -> str:
    return str(record.get("time", ""))


def _stream(services, budget: _Budget):
    """Кілька сервісів однією стрічкою, від нових до старих."""
    services = list(services)
    if len(services) == 1:
        return _records(services[0], budget)
    return heapq.merge(*(_records(s, budget) for s in services),
                       key=_time_key, reverse=True)


def _forward_records(service: str):
    """Записи сервісу від старих до нових — для повного файлу розділу."""
    for path in reversed(_files(service)):
        try:
            handle = path.open("r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                record = _parse(line)
                if record is not None:
                    yield _with_section(record, service)


def _scope(section: str, service: str) -> tuple[tuple[str, ...], str]:
    """Які файли читати і за яким розділом відбирати.

    Порожній розділ «all» — усі журнали, крім security.log: події безпеки
    і так лежать у файлах сервісів поруч з рештою, і читати їх двічі
    означало б бачити кожну подію двічі.
    """
    if section == "all":
        return tuple(s for s in SERVICES if s != "security"), ""
    if section:
        item = _section_or_404(section)
        return item.files, item.id
    _log_path(service)
    return (service,), ""


def _select(
    source, *, level: str, event: str, request_id: str,
    since: str, until: str, search: str, limit: int, severity: str = "",
    section: str = "",
) -> tuple[list[dict], int]:
    """Відбір записів за фільтрами. Найновіші першими.

    ``source`` — записи від нових до старих: список рядків файлу (як
    раніше) або вже розібрані словники зі стрічки кількох файлів.
    """
    # Мінімальний рівень, а не точний збіг: коли шукають помилки, критичні
    # теж потрібні.
    threshold = LEVELS.index(level.lower()) if level.lower() in LEVELS else -1

    # Критичність події безпеки — окрема шкала від рівня журналу. Тут теж
    # «і вище», а не точний збіг.
    from shop.security_log import SEVERITIES

    severity_floor = (
        SEVERITIES.index(severity.lower()) if severity.lower() in SEVERITIES else -1
    )

    since_key = _day_start(since)
    until_key = _day_end(until)

    needle = search.lower()
    records = []
    scanned = 0

    if isinstance(source, list):
        source = (_parse(line) for line in reversed(source))

    for record in source:
        if record is None:
            continue
        scanned += 1

        record_time = str(record.get("time", ""))
        if since_key and record_time < since_key:
            # Стрічка йде від нових до старих: щойно вийшли за нижню межу,
            # далі буде тільки старіше.
            break
        if until_key and record_time > until_key:
            continue
        if section and record.get("section") != section:
            continue

        if threshold >= 0:
            record_level = str(record.get("level", "")).lower()
            if record_level not in LEVELS or LEVELS.index(record_level) < threshold:
                continue
        if severity_floor >= 0:
            record_severity = str(record.get("severity", "")).lower()
            if (record_severity not in SEVERITIES
                    or SEVERITIES.index(record_severity) < severity_floor):
                continue
        # Збіг за префіксом: «security.login» знаходить і вдалі входи, і
        # невдалі, і блокування. Повний код теж є префіксом самого себе.
        if event:
            name = str(record.get("event", ""))
            if name != event and not name.startswith(event + "."):
                continue
        if request_id and record.get("requestId") != request_id:
            continue
        if needle and needle not in json.dumps(record, ensure_ascii=False).lower():
            continue

        records.append(record)
        if len(records) >= limit:
            break

    return records, scanned


def _query(services, section, filters: dict) -> tuple[list[dict], int, _Budget]:
    budget = _Budget()
    records, scanned = _select(_stream(services, budget), section=section, **filters)
    return records, scanned, budget


def _usage_for(services) -> dict:
    total = {"sizeBytes": 0, "rotatedBytes": 0, "rotatedFiles": 0, "totalBytes": 0}
    for service in services:
        for key, value in _usage(_log_path(service)).items():
            total[key] += value
    return total


# ----------------------------------------------------------- довідники


@router.get("/services")
async def list_services(who: Principal = Depends(require_sysadmin)):
    """Які журнали є, чи вони пишуться і скільки місця займають."""
    from shop.logging_setup import log_backups, log_budget_bytes, log_max_bytes
    from shop.paths import describe, logs_dir

    directory = logs_dir()
    result = []
    for service in SERVICES:
        path = directory / f"{service}.log"
        result.append({"service": service, "exists": path.exists(), **_usage(path)})

    total = sum(item["totalBytes"] for item in result)
    budget = log_budget_bytes()
    return {
        "logDir": str(directory),
        "services": result,
        "sections": describe_sections(),
        "levels": list(LEVELS),
        "storage": describe(),
        # Скільки журнали займають зараз і скільки їм відведено. Друге
        # важливіше за перше: воно каже, що місце на диску не скінчиться.
        "usage": {
            "totalBytes": total,
            "budgetBytes": budget,
            "maxBytesPerFile": log_max_bytes(),
            "backupCount": log_backups(),
        },
    }


def _overview(hours: int) -> dict:
    """Зведення за розділами: скільки записів, попереджень і помилок."""
    now = datetime.now(timezone.utc)
    since = (now - timedelta(hours=hours)).isoformat()
    stats = {
        s.id: {"total": 0, "warnings": 0, "errors": 0,
               "hourly": [0] * hours, "lastError": None}
        for s in SECTIONS
    }
    budget = _Budget()
    for service in SERVICES:
        for record in _records(service, budget):
            moment = _time_key(record)
            if moment < since:
                break
            section = record.get("section")
            # Події безпеки лічимо лише з security.log, інакше кожна
            # потрапила б у зведення двічі.
            if section == "security" and service != "security":
                continue
            item = stats.get(section)
            if item is None:
                continue
            item["total"] += 1
            level = str(record.get("level", "")).lower()
            severity = str(record.get("severity", "")).lower()
            is_error = level in ("error", "critical") or severity == "alarm"
            is_warning = not is_error and (level == "warning" or severity == "notice")
            if not (is_error or is_warning):
                continue
            item["errors" if is_error else "warnings"] += 1
            try:
                age = now - datetime.fromisoformat(moment)
                slot = hours - 1 - int(age.total_seconds() // 3600)
                if 0 <= slot < hours:
                    item["hourly"][slot] += 1
            except ValueError:
                pass
            if is_error and (item["lastError"] is None
                             or moment > item["lastError"]["time"]):
                item["lastError"] = {
                    "time": moment,
                    "level": level,
                    "message": str(record.get("message", ""))[:300],
                    "event": str(record.get("event", "")),
                    "requestId": str(record.get("requestId", "")),
                }
    return {"stats": stats, "scanLimited": budget.exhausted}


@router.get("/sections")
async def list_sections(
    hours: int = Query(24, ge=1, le=168),
    who: Principal = Depends(require_sysadmin),
):
    """Розділи журналу зі зведенням за останні години й правилами сповіщень.

    Відповідає на питання, з якого починається кожен розбір: де саме
    болить. Без цього доводилось відкривати кожен файл по черзі.
    """
    from shop.alerts import rules, target

    overview = await run_in_threadpool(_overview, hours)
    alert_rules = rules()
    sections = []
    for item in describe_sections():
        sections.append({
            **item,
            "stats": overview["stats"][item["id"]],
            "usage": _usage_for(item["files"]),
            "alert": alert_rules.get(item["id"]),
        })
    return {
        "hours": hours,
        "sections": sections,
        "scanLimited": overview["scanLimited"],
        "alerts": target(),
    }


# -------------------------------------------------------------- читання


@router.get("")
async def read_logs(
    service: str = Query("api"),
    section: str = Query("", description="Розділ: site, panel, bot… або all"),
    level: str = Query("", description="Мінімальний рівень"),
    event: str = Query("", description="Точна назва події"),
    request_id: str = Query("", alias="requestId"),
    since: str = Query("", description="Від дати, YYYY-MM-DD"),
    until: str = Query("", description="До дати включно, YYYY-MM-DD"),
    search: str = Query("", description="Підрядок у будь-якому полі"),
    severity: str = Query("", description="Критичність події безпеки і вище"),
    limit: int = Query(200, ge=1, le=2000),
    who: Principal = Depends(require_sysadmin),
):
    """Записи журналу з фільтрами, найновіші першими."""
    services, section_id = _scope(section, service)
    filters = dict(level=level, event=event, request_id=request_id,
                   since=since, until=until, search=search, limit=limit,
                   severity=severity)
    records, scanned, budget = await run_in_threadpool(
        _query, services, section_id, filters)

    from shop.paths import logs_dir

    directory = logs_dir()
    files = [str(path) for name in services for path in _files(name)]
    return {
        "service": service if not section else None,
        "section": section or None,
        # Коли записів нема, найчастіше питання не «де вони», а «чи вони
        # взагалі пишуться». Відповідаємо на нього одразу, щоб не гадати.
        "diagnostics": {
            "logDir": str(directory),
            "file": str(directory / f"{services[0]}.log"),
            "files": files,
            "services": list(services),
            "exists": bool(files),
            "linesInTail": budget.lines,
            "scanLimited": budget.exhausted,
            **_usage_for(services),
        },
        "records": records,
        "returned": len(records),
        "scanned": scanned,
        "truncated": len(records) >= limit,
        "scanLimited": budget.exhausted,
    }


# ------------------------------------------------------------ скачування


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M")


def _raw_chronological(service: str):
    """Файли сервісу як є, від найстарішого до поточного."""
    for path in reversed(_files(service)):
        with path.open("rb") as handle:
            while True:
                block = handle.read(_CHUNK)
                if not block:
                    break
                yield block


def _filtered_file(services, section, filters: dict, name: str):
    from fastapi.responses import Response

    records, _, _ = _query(services, section, filters)
    # Найстаріше вгорі: у файлі, який читатимуть очима або згодовуватимуть
    # jq, природний порядок — хронологічний.
    body = "\n".join(
        json.dumps(record, ensure_ascii=False) for record in reversed(records)
    )
    return Response(
        content=(body + "\n") if body else "",
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            # Скільки рядків насправді у файлі — щоб не рахувати вручну.
            "X-Records": str(len(records)),
        },
    )


@router.get("/{service}/download")
async def download(
    service: str,
    level: str = Query(""),
    event: str = Query(""),
    request_id: str = Query("", alias="requestId"),
    since: str = Query(""),
    until: str = Query(""),
    search: str = Query(""),
    severity: str = Query(""),
    limit: int = Query(200, ge=1, le=2000),
    full: bool = Query(False, description="Віддати журнал цілком, без фільтрів"),
    who: Principal = Depends(require_sysadmin),
):
    """Журнал сервісу файлом — рівно те, що видно на екрані.

    Повний журнал (full=1) — це всі файли сервісу підряд, від найстарішої
    прокрученої копії до поточного, без змін, включно з битими рядками.
    Раніше він віддавав лише поточний файл, і найцікавіше часто лежало
    якраз у вчорашній копії.
    """
    from fastapi.responses import StreamingResponse

    if not _files(service):
        raise HTTPException(404, f"Журнал сервісу {service} ще порожній")

    if full:
        return StreamingResponse(
            _raw_chronological(service),
            media_type="application/x-ndjson",
            headers={"Content-Disposition":
                     f'attachment; filename="{FILE_PREFIX}-{service}-{_stamp()}-full.log"',
                     "X-Files": str(len(_files(service)))},
        )
    filters = dict(level=level, event=event, request_id=request_id,
                   since=since, until=until, search=search, limit=limit,
                   severity=severity)
    return await run_in_threadpool(
        _filtered_file, (service,), "", filters,
        f"{FILE_PREFIX}-{service}-{_stamp()}.log")


@router.get("/sections/{section}/download")
async def download_section(
    section: str,
    level: str = Query(""),
    event: str = Query(""),
    request_id: str = Query("", alias="requestId"),
    since: str = Query(""),
    until: str = Query(""),
    search: str = Query(""),
    severity: str = Query(""),
    limit: int = Query(200, ge=1, le=2000),
    full: bool = Query(False, description="Увесь розділ з усіх файлів"),
    who: Principal = Depends(require_sysadmin),
):
    """Розділ файлом: показане на екрані або весь розділ цілком.

    Повний розділ збирається з усіх його файлів, разом із прокрученими,
    і йде в хронологічному порядку. Лише записи цього розділу: людині, що
    розбирає сайт, тисячі рядків панелі в тому ж файлі не потрібні.
    """
    from fastapi.responses import StreamingResponse

    services, section_id = _scope(section, "")
    if not any(_files(name) for name in services):
        raise HTTPException(404, "У цьому розділі ще немає записів")

    if full:
        def lines():
            streams = [_forward_records(name) for name in services]
            for record in heapq.merge(*streams, key=_time_key):
                if section_id and record.get("section") != section_id:
                    continue
                yield json.dumps(record, ensure_ascii=False) + "\n"

        return StreamingResponse(
            lines(),
            media_type="application/x-ndjson",
            headers={"Content-Disposition":
                     f'attachment; filename="{FILE_PREFIX}-{section}-{_stamp()}-full.log"'},
        )

    filters = dict(level=level, event=event, request_id=request_id,
                   since=since, until=until, search=search, limit=limit,
                   severity=severity)
    return await run_in_threadpool(
        _filtered_file, services, section_id, filters,
        f"{FILE_PREFIX}-{section}-{_stamp()}.log")


def _zip(services) -> tuple[str, int]:
    handle = tempfile.NamedTemporaryFile(prefix="logs-", suffix=".zip", delete=False)
    count = 0
    with handle, zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for service in services:
            for path in _files(service):
                archive.write(path, arcname=path.name)
                count += 1
    return handle.name, count


@router.get("/archive")
async def download_archive(
    scope: str = Query("all", description="all, назва розділу або сервісу"),
    who: Principal = Depends(require_sysadmin),
):
    """Сирі файли журналу архівом: поточні й прокручені, як лежать на диску.

    Для того, кому потрібен не відбір, а самі файли: передати розробнику,
    розібрати локально jq, зберегти перед чисткою.
    """
    import os

    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask

    if scope == "all":
        services = SERVICES
    elif scope in SECTION_BY_ID:
        services = SECTION_BY_ID[scope].files
    elif scope in SERVICES:
        services = (scope,)
    else:
        raise HTTPException(404, f"Невідомий розділ або сервіс: {scope}")

    name, count = await run_in_threadpool(_zip, services)
    if not count:
        os.unlink(name)
        raise HTTPException(404, "Файлів журналу ще немає")
    return FileResponse(
        name,
        filename=f"{FILE_PREFIX}-logs-{scope}-{_stamp()}.zip",
        media_type="application/zip",
        headers={"X-Files": str(count)},
        background=BackgroundTask(os.unlink, name),
    )


# ----------------------------------------------------------------- події


@router.get("/events")
async def list_events(
    service: str = Query("api"),
    section: str = Query(""),
    who: Principal = Depends(require_sysadmin),
):
    """Які події трапляються в цьому журналі — для випадного списку.

    Рахуємо на льоту, а не тримаємо перелік у коді: інакше нова подія
    з'явиться в журналі, але не у фільтрі, і знайти її буде нічим.
    """
    from shop.security_log import CATALOG, SEVERITIES, describe

    services, section_id = _scope(section, service)

    def collect() -> dict[str, int]:
        counts: dict[str, int] = {}
        budget = _Budget(8 * 1024 * 1024)
        for record in _stream(services, budget):
            if section_id and record.get("section") != section_id:
                continue
            if record.get("event"):
                name = str(record["event"])
                counts[name] = counts.get(name, 0) + 1
        return counts

    counts = await run_in_threadpool(collect)
    ordered = sorted(counts.items(), key=lambda item: -item[1])

    # Голий код події нічого не каже тому, хто його не писав. Віддаємо
    # разом із підписом.
    events = []
    for name, count in ordered[:50]:
        item = {"event": name, "count": count}
        if name.startswith("security."):
            described = describe(name)
            item["title"] = described.title
            item["severity"] = described.severity
        events.append(item)

    result = {"events": events}
    if (service == "security" and not section) or section == "security":
        # Увесь каталог, а не лише те, що вже трапилось: інакше подію,
        # якої ще не було, неможливо ані знайти, ані дізнатися, що
        # система її вміє помічати.
        result["catalog"] = [
            {"event": e.code, "severity": e.severity,
             "title": e.title, "detail": e.detail}
            for e in sorted(CATALOG.values(),
                            key=lambda e: (SEVERITIES.index(e.severity), e.code))
        ]
        result["severities"] = list(SEVERITIES)
    return result


# ------------------------------------------------------------ сповіщення


class AlertRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    level: str = "error"


class AlertRulesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: dict[str, AlertRuleIn]


class AlertTestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section: str = "system"


def _recent_alerts(limit: int = 20) -> list[dict]:
    budget = _Budget(16 * 1024 * 1024)
    found = []
    services = tuple(s for s in SERVICES if s not in ("security", "storefront"))
    for record in _stream(services, budget):
        if str(record.get("event", "")).startswith("alerts."):
            found.append({
                "time": record.get("time"),
                "event": record.get("event"),
                "service": record.get("service"),
                "section": record.get("alertSection") or "",
                "message": record.get("message"),
            })
            if len(found) >= limit:
                break
    return found


async def _alerts_state() -> dict:
    from shop.alerts import ALERT_LEVELS, rules, target
    from shop.security_log import SEVERITIES

    current = rules()
    return {
        "target": target(),
        "rules": [
            {"section": s.id, "title": s.title, **current[s.id],
             "levels": [x for x in SEVERITIES if x != "info"]
             if s.id == "security" else list(ALERT_LEVELS)}
            for s in SECTIONS
        ],
        "recent": await run_in_threadpool(_recent_alerts),
    }


@router.get("/alerts")
async def read_alerts(who: Principal = Depends(require_sysadmin)):
    """Куди йдуть сповіщення, що саме туди йде і як пройшли останні."""
    return await _alerts_state()


@router.put("/alerts")
async def save_alerts(
    body: AlertRulesIn,
    repo: Repository = Depends(get_repo),
    who: Principal = Depends(require_sysadmin),
):
    """Правила сповіщень за розділами. Канал і гілка — у налаштуваннях."""
    import logging

    from shop.alerts import normalize_rules
    from shop.services.shop_settings import save_shop_settings

    unknown = sorted(set(body.rules) - set(SECTION_BY_ID))
    if unknown:
        raise HTTPException(422, f"Невідомі розділи: {', '.join(unknown)}")
    rules = normalize_rules({k: v.model_dump() for k, v in body.rules.items()})
    await save_shop_settings(repo, {"log_alert_rules": json.dumps(rules, ensure_ascii=False)})
    logging.getLogger("alerts").info(
        "Правила сповіщень змінено", extra={
            "event": "alerts.rules.updated", "section": "system",
            "actor": who.login,
            "disabled": [k for k, v in rules.items() if not v["enabled"]]})
    return await _alerts_state()


@router.post("/alerts/test")
async def test_alerts(
    body: AlertTestIn,
    who: Principal = Depends(require_sysadmin),
):
    """Пробне сповіщення в канал і гілку помилок.

    Іде тим самим шляхом, що й справжні, тож успіх тут означає, що й
    помилка дійде. Результат Telegram повертаємо як є — «chat not found»
    або «message thread not found» одразу кажуть, що виправити.
    """
    import logging

    from shop.alerts import _escape, send_to_channel
    from shop.log_sections import title

    section = body.section if body.section in SECTION_BY_ID else "system"
    moment = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    text = (f"🧪 <b>{_escape(title(section))}</b> · перевірка\n\n"
            f"Пробне сповіщення з панелі. Якщо ви це бачите — помилки "
            f"розділу «{_escape(title(section))}» дійдуть сюди ж.\n\n"
            f"Надіслав: <code>{_escape(who.login)}</code> · {moment}")
    result = await send_to_channel(text)
    logging.getLogger("alerts").log(
        logging.INFO if result["ok"] else logging.WARNING,
        "Пробне сповіщення: %s", "доставлено" if result["ok"] else result.get("description", ""),
        extra={"event": "alerts.test", "section": "system", "alertSection": section,
               "actor": who.login, "ok": result["ok"]})
    return result
