"""Довідник Нової пошти: населені пункти й відділення.

Звертаємось зі свого сервера, а не з вітрини. Причин дві. Ключ приватний —
ним створюють накладні від нашого імені, а в браузері він видимий кожному,
хто відкриє інструменти розробника. І політика безпеки вітрини дозволяє
запити лише на власний домен, тож прямий виклик просто не пішов би.

Відповіді кешуються на півдоби. Людина, набираючи «Дніпро», шле запит на
кожну літеру; без кешу одне місто коштувало б шести звернень до перевізника.
Довідник міняється рідко — нове відділення зʼявляється не щохвилини.
"""
from __future__ import annotations

import asyncio
import logging
import json
import sqlite3
from contextlib import closing
import math
import re
import time
import hashlib
from urllib.parse import urljoin, urlsplit
from weakref import WeakValueDictionary
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import httpx

from shop.paths import DATA_ROOT

log = logging.getLogger(__name__)

API_URL = "https://api.novaposhta.ua/v2.0/json/"

# Півдоби. Довідник оновлюється рідко, а помилитись тут дешево: найгірше,
# що станеться, — щойно відкрите відділення зʼявиться в списку за 12 годин.
CACHE_TTL_SECONDS = 12 * 3600
# Під час короткого outage краще показати вчорашній довідник, ніж змусити
# кожного покупця переходити на ручний ввід. Stale використовується тільки
# якщо свіжий запит до провайдера справді впав.
STALE_CACHE_SECONDS = 72 * 3600
OUTAGE_COOLDOWN_SECONDS = 20
# Пауза перед єдиним повтором після обриву з'єднання або 5xx перевізника.
RETRY_DELAY_SECONDS = 0.3
# «To many requests; Try again after 0.5 seconds» приходить як success=false.
# Скільки разів чекаємо вказану паузу й повторюємо, і найдовша пауза.
THROTTLE_RETRIES = 2
THROTTLE_MAX_DELAY = 1.5
_THROTTLE = re.compile(r"to+ many requests", re.I)
_THROTTLE_AFTER = re.compile(r"after\s+([0-9]+(?:\.[0-9]+)?)\s*sec", re.I)
# Відмова через сам ключ (прострочений, недійсний). Таке не минає саме:
# у грудні ключ пролежав простроченим кілька днів, і про це ніхто не знав,
# бо в журналі це лише warning.
_KEY_PROBLEM = re.compile(r"\bapi[ _-]*key\b|\bключ(?:а|ем|у)?\b", re.I)
KEY_RECHECK_SECONDS = 300
KEY_ALERT_INTERVAL = 6 * 3600
_key_alert_at: float | None = None


def _alert_key_problem(detail: str) -> None:
    """Раз на 6 годин пише адміністраторам, що Нова пошта не приймає ключ."""
    global _key_alert_at
    now = time.monotonic()
    if _key_alert_at is not None and now - _key_alert_at < KEY_ALERT_INTERVAL:
        return
    _key_alert_at = now
    from shop import alerts
    alerts.notify(
        f"Нова пошта не приймає API-ключ: {detail}. Пошук міст і відділень не працює. "
        "Новий ключ: кабінет Нової пошти → Налаштування → Безпека, далі панель → "
        "Налаштування → Доставка.", "novaposhta-key", icon="🔴")
# Скільки різних запитів тримаємо. Кожен набраний рядок — окремий ключ,
# тож без межі кеш ріс би разом із фантазією покупців.
CACHE_MAX_ENTRIES = 512

CITY_LIMIT = 20
WAREHOUSE_LIMIT = 50
REQUEST_TIMEOUT = 8.0


class NovaPoshtaError(RuntimeError):
    """Довідник не відповів або відмовив."""


class NovaPoshtaUnavailable(NovaPoshtaError):
    """Перевізник не відповів: мережа, 5xx, 429 або пауза після такого збою.

    Відрізняємо від відмови (success=false): відмову спричиняє конкретний
    запит, і інший варіант (SettlementRef замість CityRef) може пройти.
    Недоступність стосується всіх запитів, і вітрина має одразу
    запропонувати ручне введення, а не повторювати те саме.
    """

    def __init__(self, message: str, retry_after: int = 0):
        super().__init__(message)
        self.retry_after = max(1, int(retry_after or 0)) if retry_after else 0


class NovaPoshtaRejected(NovaPoshtaError):
    """Перевізник відповів, але відмовив саме цьому запиту."""


class NovaPoshtaKeyRejected(NovaPoshtaRejected):
    """Зміна параметрів адреси не допоможе, доки ключ не прийнято."""

    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Settlement:
    """Населений пункт.

    ref — те, що йде в getWarehouses як CityRef. Для сіл і селищ його може
    не бути зовсім; тоді відділення шукаються за settlement_ref. Тримаємо
    обидва, бо вгадати наперед, який знадобиться, неможливо.
    """

    ref: str
    settlement_ref: str
    name: str
    area: str
    region: str
    label: str
    warehouses: int


@dataclass
class Price:
    """Попередній розрахунок доставки.

    Саме попередній, і це не обережність у формулюваннях. Перевізник
    рахує за фактичною вагою й габаритами, а їх ніхто не знає, поки
    посилку не зважать на відділенні. Ми підставляємо припущену вагу з
    налаштувань — тож число показуємо як орієнтир, а не як ціну.
    """

    cost: float
    redelivery: float
    weight: float


@dataclass
class Warehouse:
    ref: str
    number: int
    label: str
    short: str
    is_postomat: bool
    # CityRef населеного пункту відділення. У сіл пошук пункту не дає
    # CityRef (лише SettlementRef), а накладна й розрахунок ціни приймають
    # тільки CityRef. Відділення його знає, тож беремо звідси.
    city_ref: str = ""


# ------------------------------------------------------------------- кеш

_cache: dict[str, tuple[float, list | dict]] = {}
_locks = WeakValueDictionary()
_disk_retry_at: dict[Path, float] = {}
_key_rejected_until: dict[str, float] = {}
_provider_unavailable_until: dict[str, float] = {}


def reset_cache() -> None:
    """Скидає кеш. Викликається при зміні ключа в налаштуваннях.

    Без цього магазин ще півдоби працював би на відповідях, отриманих
    старим ключем, і людина, яка щойно вписала новий, вирішила б, що він
    не застосувався.
    """
    _disk_retry_at.clear()
    _cache.clear()
    _disk_cache("")
    _locks.clear()
    _provider_unavailable_until.clear()
    _key_rejected_until.clear()
    global _key_alert_at
    _key_alert_at = None


def _cached(key: str, *, allow_stale: bool = False):
    found = _cache.get(key)
    if not found:
        return None
    stamp, value = found
    age = time.monotonic() - stamp
    if age <= CACHE_TTL_SECONDS:
        return value
    if allow_stale and age <= STALE_CACHE_SECONDS:
        return value
    if age > STALE_CACHE_SECONDS:
        _cache.pop(key, None)
    return None


def _key_lock(key: str) -> asyncio.Lock:
    lock = _locks.get(key)
    if lock is None:
        # Weak references release idle locks while active readers keep theirs.
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


def _store(key: str, value: list | dict, *, age: float = 0) -> None:
    if len(_cache) >= CACHE_MAX_ENTRIES:
        # Викидаємо найстаріший запис, а не весь кеш: скидати все через
        # переповнення означало б віддати перевізнику й ті запити, які
        # щойно приходили і прийдуть знову.
        oldest = min(_cache, key=lambda k: _cache[k][0])
        _cache.pop(oldest, None)
    _cache[key] = (time.monotonic() - age, value)


# --------------------------------------------------------------- виклики


# Один транспорт POST використовується і для довідників, і для запису.
# Новий метод за замовчуванням не отримує автоматичних повторів.
_READ_METHODS = {
    ("Address", "searchSettlements"), ("Address", "getWarehouses"),
    ("Address", "searchSettlementStreets"), ("InternetDocument", "getDocumentPrice"),
    ("Counterparty", "getCounterparties"), ("Counterparty", "getCounterpartyContactPersons"),
}


async def _post(payload: dict) -> dict:
    """Один HTTP-запит до довідника. Винесено окремо — так набір
    перевірок підставляє свої відповіді, не чіпаючи логіки навколо."""
    # The provider may redirect with 303; implicit HTTP redirect handling
    # would turn the original POST into GET and discard its JSON body.
    # Preserve the JSON POST across bounded, same-origin redirects. Never
    # forward an apiKey to an arbitrary redirect target or downgrade HTTPS.
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, follow_redirects=False) as client:
        url = API_URL
        for _ in range(3):
            response = await client.post(url, json=payload)
            if response.status_code not in {301, 302, 303, 307, 308}:
                response.raise_for_status()
                try:
                    return response.json()
                except ValueError:
                    raise NovaPoshtaError('Нова пошта повернула нечитабельну JSON-відповідь') from None
            if (payload.get("modelName"), payload.get("calledMethod")) not in _READ_METHODS:
                raise NovaPoshtaError("Нова пошта перенаправила запит на запис")
            target = urljoin(url, response.headers.get('Location', ''))
            parsed = urlsplit(target)
            origin = urlsplit(API_URL)
            if (not response.headers.get('Location') or parsed.scheme != 'https'
                    or parsed.netloc != origin.netloc or parsed.username or parsed.password):
                raise NovaPoshtaError('Нова пошта повернула неприпустиме перенаправлення')
            url = target
        raise NovaPoshtaError('Нова пошта повернула забагато перенаправлень')


def _scope(api_key):
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]


def _check_pause(scope: str) -> None:
    now = time.monotonic()
    for deadlines, error in ((_key_rejected_until, NovaPoshtaKeyRejected),
                             (_provider_unavailable_until, NovaPoshtaUnavailable)):
        remaining = deadlines.get(scope, 0) - now
        if remaining > 0:
            raise error("Довідник Нової пошти тимчасово недоступний",
                        retry_after=math.ceil(remaining))
        deadlines.pop(scope, None)


def _pause_provider(scope: str, delay: int) -> int:
    now = time.monotonic()
    until = max(_provider_unavailable_until.get(scope, 0), now + delay)
    _provider_unavailable_until[scope] = until
    return math.ceil(until - now)


async def _call(api_key: str, model: str, method: str, properties: dict) -> list[dict]:
    if not api_key:
        raise NovaPoshtaError("Ключ API Нової пошти не заданий у налаштуваннях")
    scope = _scope(api_key)
    payload = {
        "apiKey": api_key,
        "modelName": model,
        "calledMethod": method,
        "methodProperties": properties,
    }
    for throttled in range(THROTTLE_RETRIES + 1):
        _check_pause(scope)
        data = await _post_with_retry(payload, scope, model, method)
        detail = _rejection(data, api_key)
        if detail is None or not _THROTTLE.search(detail):
            break
        # Ліміт частоти перевізника — не відмова саме цьому запиту. Раніше
        # пошук відділень одразу пробував наступний варіант (SettlementRef,
        # WarehouseId), ще більше перевищував ліміт і віддавав покупцю 502.
        match = _THROTTLE_AFTER.search(detail)
        requested = min(3600, float(match.group(1))) if match else 0.5
        if (model, method) not in _READ_METHODS or throttled == THROTTLE_RETRIES or requested > THROTTLE_MAX_DELAY:
            delay = _pause_provider(scope, max(3, math.ceil(requested)))
            log.warning("novaposhta.throttled %s.%s: %s", model, method, detail)
            raise NovaPoshtaUnavailable("Нова пошта просить повторити запит трохи пізніше",
                                        retry_after=delay)
        pause = min(THROTTLE_MAX_DELAY, max(0.5, requested) * (throttled + 1))
        log.info("novaposhta.throttle_wait %s.%s: %.1fs", model, method, pause)
        await asyncio.sleep(pause)

    if detail is not None:
        # Найчастіша причина — прострочений або чужий ключ. Пишемо саме
        # текст перевізника: він відрізняє «ключ недійсний» від
        # «перевищено ліміт», а це різні дії адміністратора.
        log.warning("novaposhta.rejected %s.%s: %s", model, method, detail)
        if _KEY_PROBLEM.search(detail):
            _key_rejected_until[scope] = time.monotonic() + KEY_RECHECK_SECONDS
            _alert_key_problem(detail)
            raise NovaPoshtaKeyRejected(f"Нова пошта відмовила: {detail}", KEY_RECHECK_SECONDS)
        raise NovaPoshtaRejected(f"Нова пошта відмовила: {detail}")

    result = data.get('data')
    if not isinstance(result, list) or any(not isinstance(row, dict) for row in result):
        log.warning("novaposhta.invalid_data method=%s", method)
        raise NovaPoshtaError("Нова пошта повернула некоректний список даних")
    if method in ("searchSettlements", "searchSettlementStreets"):
        for row in result:
            addresses = row.get("Addresses")
            if not isinstance(addresses, list) or any(not isinstance(x, dict) for x in addresses):
                log.warning("novaposhta.invalid_addresses method=%s", method)
                raise NovaPoshtaError("Нова пошта повернула некоректний список адрес")
    return result


def _rejection(data, api_key: str) -> str | None:
    """Текст відмови перевізника (success != true) або None."""
    if not isinstance(data, dict):
        raise NovaPoshtaError('Нова пошта повернула некоректну структуру відповіді')
    if data.get("success") is True:
        return None
    reasons = []
    for field in ("errors", "warnings", "info"):
        value = (data or {}).get(field)
        if isinstance(value, str) and value:
            reasons.append(value)
        elif isinstance(value, list):
            reasons += [str(v) for v in value if v]
        elif isinstance(value, dict):
            reasons += [str(v) for v in value.values() if v]
    return ('; '.join(reasons) or 'невідома причина').replace(api_key, '[redacted]')[:500]


async def _post_with_retry(payload: dict, scope: str, model: str, method: str):
    for attempt in (1, 2):
        try:
            data = await _post(payload)
            break
        except (httpx.HTTPError, NovaPoshtaError) as exc:
            # Одиничний обрив з'єднання або 502/503 перевізника трапляється
            # кілька разів на день. Раніше перший же збій ставив довідник на
            # паузу, і всі покупці наступні 20 секунд отримували 502, а
            # повтори вітрини гарантовано падали. Один швидкий повтор
            # прибирає більшість таких випадків. Тайм-аут і 429 не
            # повторюємо: це лише подовжило б очікування покупця.
            read_only = (model, method) in _READ_METHODS
            retryable = (read_only and attempt == 1 and not isinstance(exc, httpx.TimeoutException)
                         and (not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code >= 500))
            if retryable:
                log.info("novaposhta.retry %s.%s: %s", model, method, type(exc).__name__)
                await asyncio.sleep(RETRY_DELAY_SECONDS)
                _check_pause(scope)
                continue
            delay = OUTAGE_COOLDOWN_SECONDS
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                from shop.http_utils import retry_after_seconds
                delay = max(delay, retry_after_seconds(exc.response.headers.get('Retry-After'), default=60))
            delay = _pause_provider(scope, delay)
            # Мережа лягла або перевізник віддав 5xx. Для покупця це не
            # відрізняється від «нічого не знайшлося», але в журналі має
            # лишитися саме причина, інакше шукатимемо помилку в себе.
            log.warning("novaposhta.unreachable %s.%s: %s", model, method, type(exc).__name__)
            message = ("Довідник Нової пошти зараз недоступний" if read_only else
                       "Нова пошта не підтвердила операцію. Перед повтором перевірте результат у кабінеті.")
            raise NovaPoshtaUnavailable(message, retry_after=delay) from exc

    return data


# ------------------------------------------------------------- довідники


def _int(value) -> int:
    try:
        return int(str(value).strip() or 0)
    except (TypeError, ValueError):
        return 0


# Окремий змонтований каталог: контейнер api працює з read_only, і файл
# у самому /data не створюється (OperationalError на кожному запиті).
def _cache_file():
    return DATA_ROOT / "cache" / "novaposhta.sqlite3"


def _disk_cache(key: str, value: dict | None = None):
    """Спільний кеш довідника. Помилка диска не блокує оформлення."""
    # Збій одного тому не повинен завадити запису зв’язку між
    # відділенням і містом у новому каталозі після зміни сховища.
    path = _cache_file()
    if key and time.monotonic() < _disk_retry_at.get(path, 0.0):
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS addresses "
                       "(id TEXT PRIMARY KEY, saved REAL NOT NULL, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS warehouse_cities "
                       "(scope TEXT, ref TEXT, city TEXT NOT NULL, saved REAL NOT NULL, PRIMARY KEY(scope, ref))")
            if not key:
                db.execute("DELETE FROM warehouse_cities")
                db.execute("DELETE FROM addresses")
                return
            digest = hashlib.sha256(key.encode()).hexdigest()
            if value is None:
                row = db.execute("SELECT saved, payload FROM addresses WHERE id=?", (digest,)).fetchone()
                if not row:
                    return
                age = time.time() - row[0]
                if not 0 <= age <= STALE_CACHE_SECONDS:
                    return
                result = json.loads(row[1])
                kind = key.split(":", 2)[1]
                cls = {"settlements": Settlement, "wh": Warehouse}.get(kind)
                if not isinstance(result["items"], list) or not isinstance(result["has_more"], bool):
                    raise ValueError
                if kind == "settlements" and not isinstance(result.get("total"), int):
                    raise ValueError
                if not cls and any(not isinstance(item, dict) or not item.get("name")
                                   for item in result["items"]):
                    raise ValueError
                if cls:
                    result["items"] = [cls(**item) for item in result["items"]]
                return age, result

            now = time.time()
            db.execute("INSERT OR REPLACE INTO addresses VALUES (?, ?, ?)",
                       (digest, now, json.dumps(value, default=asdict, ensure_ascii=False)))
            scope, kind, _ = key.split(":", 2)
            if kind == 'wh':
                db.executemany("INSERT OR REPLACE INTO warehouse_cities VALUES (?, ?, ?, ?)",
                               [(scope, w.ref, w.city_ref, now) for w in value["items"] if w.city_ref])
                db.execute("DELETE FROM warehouse_cities WHERE saved < ?", (now - STALE_CACHE_SECONDS,))
            db.execute("DELETE FROM addresses WHERE saved < ?", (now - STALE_CACHE_SECONDS,))
            db.execute("DELETE FROM addresses WHERE rowid IN "
                       "(SELECT rowid FROM addresses ORDER BY rowid DESC LIMIT -1 OFFSET ?)",
                       (4096,))
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        # Після відмови диска використовуємо памʼять. Зіпсований окремий
        # рядок чи коротке блокування SQLite не вимикають весь кеш.
        if isinstance(exc, OSError) or getattr(exc, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_FULL, sqlite3.SQLITE_READONLY):
            _disk_retry_at[path] = time.monotonic() + OUTAGE_COOLDOWN_SECONDS
        log.warning("novaposhta.disk_cache_error %s: %s (%s)", type(exc).__name__, exc, path.parent)


def _warehouse_city(scope: str, ref: str) -> str | None:
    path = _cache_file()
    try:
        if not path.is_file():
            return None
        with closing(sqlite3.connect(path, timeout=0.5)) as db:
            row = db.execute("SELECT city FROM warehouse_cities WHERE scope=? AND ref=? AND saved >= ?",
                             (scope, ref, time.time() - STALE_CACHE_SECONDS)).fetchone()
            return row[0] if row else None
    except (OSError, sqlite3.Error) as exc:
        log.warning("novaposhta.warehouse_city_cache_error %s: %s", type(exc).__name__, exc)
        return None


async def cached_warehouse_city(api_key: str, ref: str) -> str | None:
    """Validate known destinations even during an outage, without a live request."""
    if not api_key or not ref:
        return None
    scope = _scope(api_key)
    city = await asyncio.to_thread(_warehouse_city, scope, ref)
    if city:
        return city
    # A read-only disk or an older cache may still have the directory page in RAM.
    for key, (stamp, page) in sorted(_cache.items(), key=lambda entry: -entry[1][0]):
        if not key.startswith(scope + ":wh:") or time.monotonic() - stamp > STALE_CACHE_SECONDS:
            continue
        for point in page["items"]:
            if point.ref == ref and point.city_ref:
                return point.city_ref
    return None


async def _directory_cache(key: str, *, allow_stale=False):
    kind = key.split(":", 2)[1]
    value = _cached(key)
    source = "memory"
    if value is None:
        saved = await asyncio.to_thread(_disk_cache, key)
        if saved and (allow_stale or saved[0] <= CACHE_TTL_SECONDS):
            age, value = saved
            _store(key, value, age=age)
            source = "disk"
        elif allow_stale:
            value = _cached(key, allow_stale=True)
    if value is not None:
        log.info("novaposhta.cache_hit kind=%s source=%s fallback=%s count=%d",
                 kind, source, allow_stale, len(value["items"]))
    elif allow_stale:
        log.warning("novaposhta.fallback_miss kind=%s", kind)
    return value


async def _save_directory(key: str, value: dict):
    _store(key, value)
    log.info("novaposhta.api_result kind=%s count=%d", key.split(":", 2)[1], len(value["items"]))
    await asyncio.to_thread(_disk_cache, key, value)


async def search_settlements(api_key: str, query: str,
                             limit: int = CITY_LIMIT, page: int = 1,
                             return_meta: bool = False):
    """Посторінковий пошук населених пунктів, включно з однойменними селами.

    За замовчуванням повертає список, щоб старі внутрішні виклики й бот
    залишилися сумісними. Для WebView повертаємо items/has_more/total.
    """
    query = (query or "").strip()[:120]
    limit = max(1, min(int(limit), 50))
    page = max(1, min(int(page), 1000))
    empty = {"items": [], "has_more": False, "total": 0}
    if len(query) < 2:
        return empty if return_meta else []

    key = f"{_scope(api_key)}:settlements:{query.casefold()}:{limit}:{page}"
    cached = _cached(key)
    if cached is None:
        async with _key_lock(key):
            cached = await _directory_cache(key)
            if cached is None:
                try:
                    rows = await _call(api_key, "Address", "searchSettlements", {
                        "CityName": query, "Limit": str(limit), "Page": str(page),
                    })
                except NovaPoshtaError:
                    cached = await _directory_cache(key, allow_stale=True)
                    if cached is None:
                        raise
                    log.info("novaposhta.stale_cache settlements page=%s", page)
                else:
                    addresses = []
                    total = 0
                    for row in rows:
                        if isinstance(row.get("Addresses"), list):
                            addresses.extend(x for x in row["Addresses"] if isinstance(x, dict))
                        total = max(total, _int(row.get("TotalCount")))
                    found = []
                    for row in addresses:
                        count = _int(row.get("Warehouses"))
                        if count <= 0:
                            continue
                        name = str(row.get("MainDescription") or "").strip()
                        area = str(row.get("Area") or "").strip()
                        region = str(row.get("Region") or "").strip()
                        ref = str(row.get("DeliveryCity") or "").strip()
                        settlement_ref = str(row.get("SettlementRef") or row.get("Ref") or "").strip()
                        if not name or not (ref or settlement_ref):
                            continue
                        found.append(Settlement(
                            ref=ref, settlement_ref=settlement_ref,
                            name=name, area=area, region=region,
                            label=str(row.get("Present") or "").strip() or ", ".join(
                                part for part in (name, region and f"{region} р-н", area and f"{area} обл.") if part
                            ), warehouses=count,
                        ))
                    has_more = page * limit < total if total else len(addresses) >= limit
                    cached = {"items": found, "has_more": has_more, "total": total}
                    await _save_directory(key, cached)
    return cached if return_meta else cached["items"]


# Апостроф у назвах вулиць Нова пошта й покупці пишуть по-різному:
# «Обʼїзна», «Об'їзна», «Об’їзна». Без зведення локальний фільтр
# відкидав відділення, які провайдер уже знайшов.
_APOSTROPHES = str.maketrans({"'": "ʼ", "’": "ʼ", "`": "ʼ", "‘": "ʼ"})


def _fold(value) -> str:
    return " ".join(str(value or "").casefold().translate(_APOSTROPHES).split())


def _warehouse_row(row: dict) -> Warehouse | None:
    ref = str(row.get("Ref") or "").strip()
    if not ref:
        return None
    description = str(row.get("Description") or "").strip()
    category = str(row.get("CategoryOfWarehouse") or "").strip().casefold()
    return Warehouse(
        ref=ref, number=_int(row.get("Number")), label=description,
        short=str(row.get("ShortAddress") or "").strip(),
        is_postomat=category == "postomat" or "оштомат" in description.casefold(),
        city_ref=str(row.get("CityRef") or "").strip(),
    )


async def warehouses(api_key: str, city_ref: str, settlement_ref: str = "",
                     query: str = "", limit: int = WAREHOUSE_LIMIT,
                     page: int = 1, return_meta: bool = False):
    """Пошук у провайдера: номер/вулиця і сторінки, а не перші 50 локально.

    Номер перевіряється додатковим WarehouseId, коли звичайний пошук
    нічого не знайшов. Якщо CityRef не дає результату, пробуємо
    SettlementRef. Помилка мережі не перетворюється на порожній список.
    """
    city_ref = (city_ref or "").strip()
    settlement_ref = (settlement_ref or "").strip()
    query = (query or "").strip()[:120]
    page = max(1, min(int(page), 1000))
    limit = max(1, min(int(limit), 100))
    empty = {"items": [], "has_more": False}
    if not city_ref and not settlement_ref:
        return empty if return_meta else []

    cache_key = f"{_scope(api_key)}:wh:" + json.dumps([city_ref, settlement_ref, query.casefold(), page, limit])
    result = _cached(cache_key)
    if result is None:
        async with _key_lock(cache_key):
            result = await _directory_cache(cache_key)
            if result is None:
                base_refs = ([{"CityRef": city_ref}] if city_ref else [])
                if settlement_ref:
                    base_refs.append({"SettlementRef": settlement_ref})
                # Provider filtering is essential in cities with thousands of points.
                # Never silently truncate the unfiltered result before searching.
                best_rows = []
                # Pagination belongs to the provider result, not to our post-filter.
                # A full provider page may contain fewer locally matched items.
                provider_has_more = False
                last_error = None
                answered = False
                for ref_props in base_refs:
                    variants = [{"FindByString": query}] if query else [{}]
                    if query.isdecimal():
                        variants.append({"WarehouseId": query})
                    for variant in variants:
                        props = {**ref_props, **variant, "Page": str(page), "Limit": str(limit)}
                        try:
                            rows = await _call(api_key, "Address", "getWarehouses", props)
                        except NovaPoshtaKeyRejected as exc:
                            last_error = exc
                            break
                        except NovaPoshtaRejected as exc:
                            # Відмова стосується саме цього запиту: для сіл
                            # CityRef часто «невалідний», а SettlementRef
                            # працює. Раніше відмова зупиняла пошук, і
                            # покупець бачив 502 замість відділень.
                            last_error = exc
                            continue
                        except NovaPoshtaError as exc:
                            last_error = exc
                            # Do not try another query kind after transport failure;
                            # keep the provider failure visible to the buyer.
                            break
                        answered = True
                        # «Є ще» береться з тієї відповіді, яку показуємо.
                        # Раніше повна сторінка варіанта, який після фільтра
                        # нічого не дав, вмикала «Показати ще» для зовсім
                        # іншого (WarehouseId) результату з одного рядка.
                        page_full = len(rows) >= limit
                        if query:
                            needle = _fold(query)
                            rows = [w for w in rows if (
                                (query.isdecimal() and _int(w.get("Number")) == int(query))
                                or (not query.isdecimal() and (needle in _fold(w.get("Description"))
                                     or needle in _fold(w.get("ShortAddress"))))
                            )]
                        if rows:
                            best_rows = rows
                            provider_has_more = page_full
                            break
                    if best_rows or isinstance(last_error, (NovaPoshtaUnavailable, NovaPoshtaKeyRejected)):
                        break
                if best_rows or (answered and isinstance(last_error, NovaPoshtaRejected)
                                 and not isinstance(last_error, NovaPoshtaKeyRejected)):
                    # Хоч один варіант відповів: «нічого не знайдено» чесніше
                    # за помилку з іншого варіанта.
                    last_error = None
                if last_error is not None:
                    result = await _directory_cache(cache_key, allow_stale=True)
                    if result is None:
                        raise last_error
                    log.info("novaposhta.stale_cache warehouses page=%s", page)
                else:
                    found = [w for row in best_rows if (w := _warehouse_row(row)) is not None]
                    unique = {w.ref: w for w in found}
                    items = sorted(unique.values(), key=lambda w: (w.number == 0, w.number, w.label))
                    result = {"items": items, "has_more": provider_has_more}
                    await _save_directory(cache_key, result)
    return result if return_meta else result["items"]


async def search_streets(api_key: str, settlement_ref: str, query: str,
                         page: int = 1, limit: int = 20) -> dict:
    """Необов'язкові підказки кур'єрських вулиць (ручне введення дозволено)."""
    settlement_ref = (settlement_ref or "").strip()
    query = (query or "").strip()[:120]
    page = max(1, min(int(page), 1000))
    if not settlement_ref or len(query) < 2:
        return {"items": [], "has_more": False}
    key = f"{_scope(api_key)}:streets:" + json.dumps([settlement_ref, query.casefold(), page, limit])
    cached = _cached(key)
    if cached is not None:
        return cached
    async with _key_lock(key):
        cached = await _directory_cache(key)
        if cached is not None:
            return cached
        try:
            rows = await _call(api_key, "Address", "searchSettlementStreets", {
                "SettlementRef": settlement_ref, "StreetName": query,
                "Page": str(page), "Limit": str(limit),
            })
        except NovaPoshtaError:
            stale = await _directory_cache(key, allow_stale=True)
            if stale is not None:
                return stale
            raise
        addresses = []
        total = 0
        for row in rows:
            addresses.extend(x for x in (row.get("Addresses") or []) if isinstance(x, dict))
            total = max(total, _int(row.get("TotalCount")))
        result = {"items": [
            {"ref": str(x.get("Ref") or ""),
             "name": str(x.get("SettlementStreetDescription") or x.get("Description") or x.get("Present") or "").strip()}
            for x in addresses if x.get("SettlementStreetDescription") or x.get("Description") or x.get("Present")
        ], "has_more": page * limit < total if total else len(addresses) >= limit}
        await _save_directory(key, result)
        return result


# ----------------------------------------------------------- розрахунок


async def city_ref_by_name(api_key: str, name: str) -> str:
    """Код міста відправлення за назвою з налаштувань.

    Адміністратор вписує «Хмельницький», а не набір із тридцяти шести
    символів: код відправника нікого не цікавить, і помилитись у ньому
    легше, ніж у назві міста.
    """
    found = await search_settlements(api_key, name, limit=1)
    return found[0].ref or found[0].settlement_ref if found else ""


def _money_amount(value, *, minimum: str = "0") -> Decimal:
    """Finite, nonnegative amount with two decimal places for Nova Poshta JSON.

    Do not truncate to whole hryvnias: declared value, COD, provider prices and
    our cache key must agree even if they differ only by a kopeck.
    """
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not amount.is_finite() or amount < 0:
            raise InvalidOperation
    except (InvalidOperation, ValueError, TypeError):
        raise NovaPoshtaError("Некоректна сума для розрахунку доставки") from None
    return max(amount, Decimal(minimum))


async def document_price(api_key: str, sender_ref: str, recipient_ref: str,
                         to_door: bool, declared: float, weight: float,
                         cash_on_delivery: float = 0) -> Price:
    """Preliminary delivery quote using the same parcel cargo type as the waybill.

    The real order may apply bonuses/promos later. This is an estimate, not a
    promise about the carrier's final tariff or acceptance of COD for a parcel.
    """
    declared_value = _money_amount(declared, minimum="1")
    cod = _money_amount(cash_on_delivery)
    props = {
        "CitySender": sender_ref,
        "CityRecipient": recipient_ref,
        "ServiceType": "WarehouseDoors" if to_door else "WarehouseWarehouse",
        # The generated waybill is CargoType=Parcel, not Cargo.
        "CargoType": "Parcel",
        "Cost": format(declared_value.normalize(), "f"),
        "Weight": str(weight),
        "SeatsAmount": "1",
    }
    if cod > 0:
        props["RedeliveryCalculate"] = {
            "CargoType": "Money", "Amount": format(cod.normalize(), "f"),
        }

    key = (f"{_scope(api_key)}:price:{sender_ref}:{recipient_ref}:"
           f"{int(to_door)}:{declared_value}:{weight}:{cod}")
    hit = _cached(key)
    if hit is not None:
        return hit[0]

    rows = await _call(api_key, "InternetDocument", "getDocumentPrice", props)
    if not rows:
        raise NovaPoshtaError("Перевізник не повернув розрахунку")

    row = rows[0]
    # Providers may return decimal price strings such as "82.50". Using int()
    # would silently turn them into zero (or drop the fraction).
    price = Price(
        cost=float(_money_amount(row.get("Cost"))),
        redelivery=float(_money_amount(row.get("CostRedelivery") or 0)),
        weight=weight,
    )
    _store(key, [price])
    return price
