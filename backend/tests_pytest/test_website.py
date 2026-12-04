"""Публічний сайт ELFAR: каталог, гостьове оформлення, кабінет, блог, документи."""
from __future__ import annotations

from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import auth
from api.routers import blog as blog_router, site as site_router, website_shop
from shop import models as m
from shop.config import settings
from shop.entities import OperatorRole as Role
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository

ORIGIN = 'http://test'


@pytest_asyncio.fixture
async def env(monkeypatch):
    monkeypatch.setattr(settings, 'jwt_secret', 'unit-test-secret-' * 4)
    monkeypatch.setattr(settings, 'dashboard_login', 'root')
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([
            m.User(id=1, tg_id=111, referral_code='TG1', first_name='Олена'),
            m.Category(id=1, name='Рідини'), m.Category(id=2, name='Приховані', is_active=False),
            m.Subcategory(id=1, name='Сольові', category_id=1),
            m.Product(id=1, sku='P1', name='Рідина 30 мл', name_lower='рідина 30 мл', category_id=1,
                      subcategory_id=1, price=Decimal('600'), stock=5, description='Опис ' * 80),
            m.Product(id=2, sku='P2', name='Картридж', name_lower='картридж', category_id=1,
                      price=Decimal('400'), stock=1, is_new=True),
            m.Product(id=3, sku='P3', name='Знятий', name_lower='знятий', category_id=1,
                      price=Decimal('100'), stock=5, is_active=False),
            m.Product(id=4, sku='P4', name='Прихована категорія', name_lower='x', category_id=2,
                      price=Decimal('100'), stock=5),
        ])
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(site_router.public, prefix='/api/public')
        app.include_router(site_router.admin, prefix='/api/documents')
        app.include_router(blog_router.public, prefix='/api/public/blog')
        app.include_router(blog_router.admin, prefix='/api/blog')
        app.include_router(website_shop.router, prefix='/api/web')
        app.dependency_overrides[get_repo] = lambda: repo
        from shop.db import get_session
        app.dependency_overrides[get_session] = lambda: session
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
            http.session = session
            yield http
    await engine.dispose()


@pytest.fixture
def staff():
    return {'Authorization': 'Bearer ' + auth.create_token('root', Role.SYSADMIN, 0)}


async def csrf(http):
    token = (await http.get('/api/web/session')).json()['csrf']
    return {'Origin': ORIGIN, 'X-CSRF-Token': token}


def address(key='site-checkout-0001', **extra):
    return {'checkout_key': key, 'contact_surname': 'Шевченко', 'contact_name': 'Тарас',
            'contact_phone': '0671234567', 'city': 'Київ', 'address': 'Відділення №1',
            'payment_method': 'cod', 'terms_accepted': True, 'age_confirmed': True, **extra}


@pytest.mark.asyncio
async def test_catalog_shows_only_published_products(env):
    data = (await env.get('/api/public/catalog')).json()
    assert sorted(p['id'] for p in data['products']) == [1, 2]
    assert [c['id'] for c in data['categories']] == [1] and data['categories'][0]['count'] == 2
    assert data['subcategories'][0]['count'] == 1
    assert all(len(p['description']) <= 220 for p in data['products']), 'list carries a snippet, not the full text'
    full = (await env.get('/api/public/products/1')).json()
    assert len(full['description']) > 220 and full['price'] == '600.00'
    assert (await env.get('/api/public/products/3')).status_code == 404
    assert (await env.get('/api/public/products/4')).status_code == 404
    config = (await env.get('/api/public/site-config')).json()
    assert config['age_gate'] is True and config['min_age'] >= 18 and config['hero_title']


@pytest.mark.asyncio
async def test_cart_check_reports_stock_and_unavailable_items(env):
    data = (await env.post('/api/web/cart/check', json={'items': [
        {'product_id': 2, 'qty': 3}, {'product_id': 3, 'qty': 1}]})).json()['items']
    assert data[0] == {**data[0], 'available': True, 'stock': 1, 'price': '400.00'}
    assert data[1]['available'] is False and data[1]['stock'] == 0


@pytest.mark.asyncio
async def test_guest_checkout_is_csrf_protected_server_priced_and_idempotent(env):
    body = {'items': [{'product_id': 1, 'qty': 2}]}
    assert (await env.post('/api/web/checkout/quote', json=body)).status_code == 403
    assert (await env.post('/api/web/checkout/quote', json=body,
                           headers={'Origin': 'https://evil.example', 'X-CSRF-Token': 'x' * 48})).status_code == 403
    headers = await csrf(env)
    quote = (await env.post('/api/web/checkout/quote', json=body, headers=headers)).json()
    assert quote['total'] == '1200.00' and quote['items'][0]['qty'] == 2
    over = await env.post('/api/web/checkout/quote', json={'items': [{'product_id': 2, 'qty': 5}]}, headers=headers)
    assert over.status_code == 409 and 'залишилось 1' in over.json()['detail']
    quote = (await env.post('/api/web/checkout/quote', json=body, headers=headers)).json()

    refused = await env.post('/api/web/checkout', headers=headers,
                             json=address(quote_token=quote['quote_token'], terms_accepted=False))
    assert refused.status_code == 422
    no_age = await env.post('/api/web/checkout', headers=headers,
                            json=address(quote_token=quote['quote_token'], age_confirmed=False))
    assert no_age.status_code == 422
    placed = await env.post('/api/web/checkout', headers=headers, json=address(quote_token=quote['quote_token']))
    assert placed.status_code == 200, placed.text
    order_id = placed.json()['order_id']
    again = (await env.post('/api/web/checkout', headers=headers, json=address(quote_token=quote['quote_token']))).json()
    assert again['order_id'] == order_id and again['replayed'] is True

    order = await env.session.get(m.Order, order_id)
    assert order.attribution['channel'] == m.WEBSITE_CHANNEL and order.attribution['source'] == 'elfar_website'
    buyer = await env.session.get(m.User, order.user_id)
    assert buyer.tg_id < 0 and buyer.age_confirmed and buyer.bot_reachable is False
    assert (await env.session.get(m.Product, 1)).stock == 3, 'stock is reserved by the shared pipeline'

    history = (await env.get('/api/web/orders')).json()
    assert [o['id'] for o in history['items']] == [order_id]
    detail = (await env.get(f'/api/web/orders/{order_id}')).json()
    assert detail['items'] == [{'name': 'Рідина 30 мл', 'qty': 2, 'price': '600.00'}]
    assert (await env.post(f'/api/web/orders/{order_id}/cancel', headers=headers)).json() == {'cancelled': True}
    status = (await env.get('/api/web/checkout/status', params={'checkout_key': 'site-checkout-0001'})).json()
    assert status['found'] and status['order_id'] == order_id


@pytest.mark.asyncio
async def test_strangers_cannot_read_or_cancel_orders(env):
    headers = await csrf(env)
    quote = (await env.post('/api/web/checkout/quote', json={'items': [{'product_id': 2, 'qty': 1}]}, headers=headers)).json()
    order_id = (await env.post('/api/web/checkout', headers=headers, json=address(quote_token=quote['quote_token']))).json()['order_id']
    async with httpx.AsyncClient(transport=env._transport, base_url=ORIGIN) as stranger:
        assert (await stranger.get('/api/web/orders')).status_code == 401
        other = await csrf(stranger)
        await stranger.post('/api/web/checkout/quote', json={'items': [{'product_id': 1, 'qty': 1}]}, headers=other)
        assert (await stranger.get(f'/api/web/orders/{order_id}')).status_code == 404
        assert (await stranger.post(f'/api/web/orders/{order_id}/cancel', headers=other)).status_code == 404
        reused = await stranger.post('/api/web/checkout', headers=other, json=address(quote_token='a' * 64))
        assert reused.status_code == 409, 'a checkout key of another buyer is not replayed'


@pytest.mark.asyncio
async def test_telegram_link_code_is_single_use_and_needs_google(env):
    import hashlib
    from datetime import datetime, timedelta, timezone
    headers = await csrf(env)
    await env.post('/api/web/checkout/quote', json={'items': [{'product_id': 1, 'qty': 1}]}, headers=headers)
    code = 'L' * 20
    env.session.add(m.WebsiteTelegramLink(tg_user_id=1, code_hash=hashlib.sha256(code.encode()).hexdigest(),
                                          expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)))
    await env.session.commit()
    assert (await env.post('/api/web/profile/link-code', json={'code': code}, headers=headers)).status_code == 401
    account = await env.session.scalar(select(m.WebsiteAccount))
    account.google_sub, account.email = 'google-1', 'buyer@example.com'
    await env.session.commit()
    linked = await env.post('/api/web/profile/link-code', json={'code': code}, headers=headers)
    assert linked.status_code == 200 and linked.json()['telegram_linked']
    assert (await env.post('/api/web/profile/link-code', json={'code': code}, headers=headers)).status_code == 422
    profile = (await env.get('/api/web/profile')).json()
    assert profile['account']['telegram_linked'] and profile['account']['signed_in']


@pytest.mark.asyncio
async def test_documents_are_editable_and_render_seller_details(env, staff):
    assert (await env.get('/api/public/site-config')).json()['shop_name'] == 'Vapora'
    page = (await env.get('/api/public/pages/delivery')).json()
    assert page['title'] == 'Доставка' and '{{' not in page['body']
    assert (await env.put('/api/documents/about', json={'body': '## Хто ми\n\n{{SHOP_NAME}} працює{{?SELLER_CODE}} {{SELLER_CODE}}{{/SELLER_CODE}}.'})).status_code in (401, 403)
    saved = (await env.put('/api/documents/about', headers=staff,
                           json={'body': '## Хто ми\n\n{{SHOP_NAME}} працює{{?SELLER_CODE}} {{SELLER_CODE}}{{/SELLER_CODE}}.'})).json()
    assert saved['is_default'] is False
    body = (await env.get('/api/public/pages/about')).json()['body']
    assert 'Vapora' in body and settings.shop_name not in body and '{{' not in body
    reset = (await env.put('/api/documents/about', headers=staff, json={'body': ''})).json()
    assert reset['is_default'] is True
    assert (await env.get('/api/public/pages/unknown')).status_code == 422


@pytest.mark.asyncio
async def test_blog_publishing_versions_and_old_slugs(env, staff):
    draft = {'title': 'Як обрати рідину', 'excerpt': 'Коротко', 'rubric': 'Поради',
             'body': 'Текст статті ' * 10, 'status': 'draft'}
    post = (await env.post('/api/blog/posts', headers=staff, json=draft)).json()
    assert post['slug'] == 'як-обрати-рідину'
    assert (await env.get('/api/public/blog/як-обрати-рідину')).status_code == 404, 'drafts are hidden'
    published = (await env.put(f"/api/blog/posts/{post['id']}", headers=staff,
                               json={**draft, 'status': 'published', 'slug': 'vybir-ridyny', 'version': 1})).json()
    assert published['version'] == 2
    stale = await env.put(f"/api/blog/posts/{post['id']}", headers=staff, json={**draft, 'version': 1})
    assert stale.status_code == 409, 'a stale editor cannot overwrite a newer version'
    listing = (await env.get('/api/public/blog')).json()
    assert listing['total'] == 1 and listing['rubrics'] == ['Поради']
    old = (await env.get('/api/public/blog/як-обрати-рідину')).json()
    assert old['canonical_slug'] == 'vybir-ridyny', 'old address still resolves to the article'
    assert (await env.get('/api/public/blog', params={'q': 'рідин'})).json()['total'] == 1
    assert (await env.delete(f"/api/blog/posts/{post['id']}", headers=staff)).status_code == 204
    assert (await env.get('/api/public/blog')).json()['total'] == 0


def _deploy_module(name):
    import importlib.util
    import sys
    from pathlib import Path
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    sys.path.insert(0, str(deploy))
    try:
        spec = importlib.util.spec_from_file_location(name, deploy / f"{name.replace('_', '-') if name.startswith('check') else name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module, deploy
    finally:
        sys.path.remove(str(deploy))


def test_site_domain_nginx_exposes_only_storefront_api(tmp_path):
    """Домен сайту: лише /api/public і /api/web, власний сертифікат, унікальний upstream."""
    dc, deploy = _deploy_module("domain_config")
    env = tmp_path / ".env"
    env.write_text("PUBLIC_URL=https://elfar.pp.ua\nSITE_DOMAIN=Shop.Example.com\n")
    assert dc.load_site(env) == "shop.example.com"
    template = (deploy / "nginx/app.conf.template").read_text()
    edge = tmp_path / "accord-main.conf"
    edge.write_text("server { server_name accordniche.pp.ua shop.accordniche.pp.ua; }\n")
    out = dc.render(template, "elfar.pp.ua", [], "shop.example.com", edge)
    site = out.split("server_name shop.example.com;", 2)[2].split("\nserver {", 1)[0]
    assert "location ~ ^/api/(public|web)/" in site
    assert "location /api/ { return 404; }" in site
    assert "$website_static" in site and "$dashboard_static" not in site
    # Окремий сертифікат: збій сайту не чіпає elfar.pp.ua і перевірку ACCORD.
    assert "/live/shop.example.com/fullchain.pem" in site and "/live/elfar.pp.ua/" not in site
    assert 'default "http://vapora-website:80"' in out
    assert "__SITE_SERVERS__" not in dc.render(template, "elfar.pp.ua", [], "", edge)
    with pytest.raises(ValueError):
        dc.render(template, "elfar.pp.ua", [], "elfar.pp.ua", edge)
    with pytest.raises(ValueError, match="ACCORD"):
        dc.render(template, "elfar.pp.ua", [], "shop.accordniche.pp.ua", edge)


def test_site_domain_is_not_added_to_the_main_certificate(tmp_path, capsys, monkeypatch):
    dc, deploy = _deploy_module("domain_config")
    env = tmp_path / ".env"
    env.write_text("PUBLIC_URL=https://elfar.pp.ua\nSITE_DOMAIN=shop.example.com\n")
    monkeypatch.chdir(deploy)
    for action, expected in (("domains", "elfar.pp.ua\nwww.elfar.pp.ua\n"), ("site", "shop.example.com\n")):
        monkeypatch.setattr("sys.argv", ["domain_config.py", action, "--env", str(env)])
        exec(compile((deploy / "domain_config.py").read_text(), "domain_config.py", "exec"), {"__name__": "__main__"})
        assert capsys.readouterr().out == expected


def test_compose_and_shared_edge_reserve_the_site_service():
    from pathlib import Path
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    compose = (deploy / "docker-compose.prod.yml").read_text()
    assert "\n  vapora-website:\n    build: ../website\n" in compose
    assert "depends_on: [dashboard, miniapp, vapora-website, api]" in compose
    edge = (deploy / "shared-edge.sh").read_text()
    assert " website vapora-website " in edge.split("RESERVED_ALIASES=", 1)[1].split("\n", 1)[0]
    script = (deploy / "deploy.sh").read_text()
    assert "up -d --no-deps vapora-website" in script and "check-public-routes.py\" --env \"$ENV_FILE\" --site" in script


def test_site_route_check_detects_wrong_upstream_and_open_panel_api(tmp_path):
    routes, _ = _deploy_module("check_public_routes")
    html = b'<div id="root"></div><script type="module" src="/assets/index-1.js"></script>'
    answers = {
        ("/", False): (308, {"location": "https://shop.example.com/"}, b""),
        ("/", True): (200, {"content-type": "text/html"}, html),
        ("/assets/index-1.js", True): (200, {"content-type": "text/javascript"}, b""),
        ("/api/public/site-config", True): (200, {"content-type": "application/json"}, b'{"shop_name": "Vapora"}'),
        ("/api/orders", True): (404, {}, b""),
    }

    def require(ok, host, path, result):
        if not ok:
            raise RuntimeError(path)

    routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/api/orders", True)] = (401, {}, b"")
    with pytest.raises(RuntimeError, match="must be closed"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/api/orders", True)] = (404, {}, b"")
    answers[("/", True)] = (200, {"content-type": "text/html"}, b"<html>ACCORD</html>")
    with pytest.raises(RuntimeError, match="wrong upstream"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)


def test_promo_domain_cannot_take_the_site_domain(monkeypatch):
    from api.routers.landing_pages import _domain
    monkeypatch.setenv("SITE_DOMAIN", "shop.example.com")
    assert _domain("promo.example.com") == "promo.example.com"
    with pytest.raises(ValueError, match="Vapora"):
        _domain("https://SHOP.example.com/")


def test_site_actions_only_accept_the_site_domain(monkeypatch):
    from starlette.requests import Request as StarletteRequest
    from fastapi import HTTPException
    from api.routers import website_shop as ws

    def req(host):
        token = "a" * 48
        headers = [(b"host", host.encode()), (b"origin", f"http://{host}".encode()),
                   (b"x-csrf-token", token.encode()), (b"cookie", f"elfar_csrf={token}".encode())]
        return StarletteRequest({"type": "http", "method": "POST", "path": "/", "headers": headers,
                                 "client": ("10.0.0.9", 1), "scheme": "http", "query_string": b""})

    monkeypatch.setenv("SITE_DOMAIN", "shop.example.com")
    ws._require_csrf(req("shop.example.com"))
    ws._require_csrf(req("localhost"))
    with pytest.raises(HTTPException) as exc:
        ws._require_csrf(req("elfar.pp.ua"))
    assert "своєму домені" in exc.value.detail
