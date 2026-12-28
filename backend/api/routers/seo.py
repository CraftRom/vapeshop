"""SEO сайту Vaporka: фрагмент <head> для SSI, перевірка сторінки, sitemap, RSS, llms.txt, IndexNow, robots.txt.

Nginx сайту передає адресу відвідувача в X-Site-Path (див. deploy/domain_config.py);
параметр path — для ручної перевірки.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response

from api.auth import require_admin
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services import indexnow, seo

log = logging.getLogger("api.seo")

router = APIRouter()
# Панель: автоматичний SEO-аудит (лише читання).
admin = APIRouter(dependencies=[Depends(require_admin)])

# Файли для пошукових роботів відповідають і на HEAD: Google Search Console та інші
# перевірки іноді спершу питають HEAD, а GET-маршрут FastAPI давав би на нього 405.


@router.get("/head", include_in_schema=False)
async def head(path: str = Query("/", max_length=600), x_site_path: str | None = Header(None, max_length=600),
               repo: Repository = Depends(get_repo)):
    body = await seo.head_for(repo, x_site_path or path)
    return Response(body, media_type="text/html; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=60", "X-Robots-Tag": "noindex"})


@router.get("/body", include_in_schema=False)
async def body(path: str = Query("/", max_length=600), x_site_path: str | None = Header(None, max_length=600),
               repo: Repository = Depends(get_repo)):
    """HTML сторінки до JavaScript (SSI у #root): посилання на товари для пошуковиків."""
    html = await seo.body_for(repo, x_site_path or path)
    return Response(html, media_type="text/html; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=60", "X-Robots-Tag": "noindex"})


@router.get("/exists", include_in_schema=False)
async def exists(path: str = Query("/", max_length=600), x_site_path: str | None = Header(None, max_length=600),
                 repo: Repository = Depends(get_repo)):
    """Для nginx auth_request: 204 — сторінка є, 403 — nginx відповість 404,
    401 з X-Seo-Redirect — nginx відповість 301 на канонічну адресу."""
    found, redirect = await seo.resolve(repo, x_site_path or path)
    if found and redirect:
        return Response(status_code=401, headers={"X-Seo-Redirect": redirect, "Cache-Control": "no-store"})
    if not found:
        # Сама адреса приходить заголовком, тож у журналі запиту її не видно.
        # Без неї не відрізнити видалений товар від зламаного посилання.
        log.info("Сторінку сайту не знайдено: %s", (x_site_path or path)[:200],
                 extra={"event": "seo.page_missing", "sitePath": (x_site_path or path)[:200]})
    return Response(status_code=204 if found else 403, headers={"Cache-Control": "no-store"})


async def _document(repo, name: str, media_type: str, if_none_match: str | None):
    try:
        body, etag = await seo.document(repo, name)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    headers = {"Cache-Control": "public, max-age=300", "ETag": f'"{etag}"'}
    if if_none_match and etag in if_none_match:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type=media_type, headers=headers)


@router.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def sitemap_index(if_none_match: str | None = Header(None, max_length=200),
                        repo: Repository = Depends(get_repo)):
    """Індекс: /sitemap-pages.xml, /sitemap-products.xml, /sitemap-blog.xml."""
    return await _document(repo, "index", "application/xml; charset=utf-8", if_none_match)


@router.api_route("/sitemap-{section}.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def sitemap_section(section: str, if_none_match: str | None = Header(None, max_length=200),
                          repo: Repository = Depends(get_repo)):
    if section not in seo.SECTIONS:
        raise HTTPException(404, "Not found")
    return await _document(repo, section, "application/xml; charset=utf-8", if_none_match)


@router.api_route("/blog-rss.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def blog_rss(if_none_match: str | None = Header(None, max_length=200),
                   repo: Repository = Depends(get_repo)):
    """RSS 2.0 блогу (https://<домен>/blog/rss.xml). Вимкнений блог — 404."""
    return await _document(repo, "rss", "application/rss+xml; charset=utf-8", if_none_match)


@router.api_route("/llms.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def llms_txt(if_none_match: str | None = Header(None, max_length=200),
                   repo: Repository = Depends(get_repo)):
    """https://<домен>/llms.txt: опис магазину й посилання на каталог і документи для ШІ-агентів."""
    return await _document(repo, "llms", "text/plain; charset=utf-8", if_none_match)


@router.api_route("/indexnow/{name}.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def indexnow_key(name: str):
    """Підтвердження власника для IndexNow: https://<домен>/<ключ>.txt повертає сам ключ."""
    key = indexnow.key()
    if not key or name != key:
        raise HTTPException(404, "Not found")
    return PlainTextResponse(key, headers={"Cache-Control": "public, max-age=86400"})


@router.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def robots(repo: Repository = Depends(get_repo)):
    return PlainTextResponse(await seo.robots(repo), headers={"Cache-Control": "public, max-age=3600"})


@admin.get("/audit")
async def audit(repo: Repository = Depends(get_repo)):
    """Що заважає індексації й сніпетам: дублікати, тонкий вміст, биті посилання, налаштування."""
    from shop.services import seo_audit
    return await seo_audit.audit(repo)
