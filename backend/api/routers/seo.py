"""SEO сайту Vapora: фрагмент <head> для SSI, перевірка сторінки, sitemap.xml, robots.txt.

Nginx сайту передає адресу відвідувача в X-Site-Path (див. deploy/domain_config.py);
параметр path — для ручної перевірки.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response

from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services import seo

router = APIRouter()


@router.get("/head", include_in_schema=False)
async def head(path: str = Query("/", max_length=600), x_site_path: str | None = Header(None, max_length=600),
               repo: Repository = Depends(get_repo)):
    body = await seo.head_for(repo, x_site_path or path)
    return Response(body, media_type="text/html; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=60", "X-Robots-Tag": "noindex"})


@router.get("/exists", include_in_schema=False)
async def exists(path: str = Query("/", max_length=600), x_site_path: str | None = Header(None, max_length=600),
                 repo: Repository = Depends(get_repo)):
    """Для nginx auth_request: 204 — сторінка є, 403 — nginx відповість 404."""
    found = await seo.page_exists(repo, x_site_path or path)
    return Response(status_code=204 if found else 403, headers={"Cache-Control": "no-store"})


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap(repo: Repository = Depends(get_repo)):
    try:
        body = await seo.sitemap(repo)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(body, media_type="application/xml; charset=utf-8", headers={"Cache-Control": "public, max-age=300"})


@router.get("/robots.txt", include_in_schema=False)
async def robots(repo: Repository = Depends(get_repo)):
    return PlainTextResponse(await seo.robots(repo), headers={"Cache-Control": "public, max-age=3600"})
