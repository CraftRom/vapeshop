"""Файли для пошукових роботів відповідають на HEAD так само, як на GET.

Google Search Console показувала «Не вдалось отримати» для /sitemap.xml, а HEAD
на нього давав 405: GET-маршрут FastAPI сам HEAD не приймає.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import seo as seo_router
from shop.repo.factory import get_repo
from shop.services import seo


@pytest.fixture
def client(monkeypatch):
    async def document(repo, name):
        if name not in ("index", "pages", "products", "blog", "rss", "llms"):
            raise LookupError(name)
        return f"<{name}/>", "etag-" + name

    async def robots(repo):
        return "User-agent: *\n"

    monkeypatch.setattr(seo, "document", document)
    monkeypatch.setattr(seo, "robots", robots)
    app = FastAPI()
    app.include_router(seo_router.router)
    app.dependency_overrides[get_repo] = lambda: None
    return TestClient(app)


@pytest.mark.parametrize("path", ["/sitemap.xml", "/sitemap-products.xml", "/robots.txt", "/llms.txt"])
def test_head_matches_get(client, path):
    get = client.get(path)
    head = client.head(path)
    assert get.status_code == 200
    assert head.status_code == 200
    assert head.content == b""
    assert head.headers["content-type"] == get.headers["content-type"]


def test_head_unknown_section_is_404(client):
    assert client.head("/sitemap-nope.xml").status_code == 404
