"""IndexNow: одразу повідомити Bing, Yandex, Seznam, Naver… що сторінка змінилася.

Як і в ACCORD. Google IndexNow не використовує, а його «ping» для sitemap
вимкнено у 2023 році — для Google шлях один: sitemap.xml у Search Console
(lastmod там точний). IndexNow працює лише з ключем INDEXNOW_KEY (8–128
символів: латиниця, цифри, дефіс); ключ публікується за адресою
https://<домен сайту>/<ключ>.txt, як вимагає протокол.

Змінені адреси збираються кілька секунд і йдуть одним запитом, тож масовий
імпорт не робить сотні викликів. Збої лише пишуться в журнал і ніколи не
заважають зберегти товар чи статтю.
"""
from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import urlsplit

log = logging.getLogger(__name__)
ENDPOINT = "https://api.indexnow.org/indexnow"
DEBOUNCE_SECONDS = 5.0
URL_LIMIT = 10000
_KEY = re.compile(r"^[A-Za-z0-9-]{8,128}$")
_pending: dict[str, set[str]] = {}
_task: asyncio.Task | None = None


def key() -> str | None:
    from shop.config import settings
    value = (getattr(settings, "indexnow_key", "") or "").strip()
    return value if _KEY.fullmatch(value) else None


def _origin(origin: str) -> str | None:
    parts = urlsplit(origin or "")
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.path not in ("", "/"):
        return None
    return f"https://{parts.netloc}"


def urls(origin: str, *paths: str) -> list[str]:
    """Свої адреси для відправки; sitemap.xml додається завжди."""
    base = _origin(origin)
    if not base:
        return []
    clean = {base + path for path in paths if path and path.startswith("/") and not path.startswith("//")}
    return sorted(clean | {base + "/sitemap.xml"}) if clean else []


async def send(origin: str, url_list: list[str]) -> None:
    secret, base = key(), _origin(origin)
    if not secret or not base or not url_list:
        return
    import httpx
    body = {"host": urlsplit(base).hostname, "key": secret, "keyLocation": f"{base}/{secret}.txt"}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            for start in range(0, len(url_list), URL_LIMIT):
                batch = url_list[start:start + URL_LIMIT]
                response = await client.post(ENDPOINT, json={**body, "urlList": batch})
                if response.status_code not in (200, 202):
                    log.warning("indexnow rejected %s urls: HTTP %s", len(batch), response.status_code)
                    if response.status_code == 429:
                        break
                else:
                    log.info("indexnow accepted %s urls: HTTP %s", len(batch), response.status_code)
    except Exception as exc:  # мережа не має ламати збереження
        log.warning("indexnow unavailable: %s", type(exc).__name__)


async def _flush_later() -> None:
    global _task
    try:
        while _pending:
            await asyncio.sleep(DEBOUNCE_SECONDS)
            batch = {origin: sorted(items) for origin, items in _pending.items()}
            _pending.clear()
            for origin, items in batch.items():
                await send(origin, items)
    finally:
        _task = None


def notify(origin: str, *paths: str) -> None:
    """Поставити в чергу змінені публічні адреси сайту (шляхи від кореня)."""
    global _task
    if not key():
        return
    batch = urls(origin, *paths)
    if not batch:
        return
    _pending.setdefault(_origin(origin), set()).update(batch)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _task is None or _task.done():
        _task = loop.create_task(_flush_later())
