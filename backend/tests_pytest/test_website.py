"""Публічний сайт ELFAR: каталог, гостьове оформлення, кабінет, блог, документи."""
from __future__ import annotations

from decimal import Decimal

import re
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
                      subcategory_id=1, price=Decimal('600'), stock=5, description='Опис ' * 80,
                      photo_url='/media/p1.jpg'),
            m.Product(id=2, sku='P2', name='Картридж', name_lower='картридж', category_id=1,
                      price=Decimal('400'), stock=1, is_new=True, photo_url='/media/p2.jpg',
                      description='Змінний картридж для подів: сумісність, обʼєм і поради щодо заміни. ' * 2),
            # Старий товар без фото й опису: є в Mini App, але не на сайті.
            m.Product(id=5, sku='P5', name='Старий товар', name_lower='старий товар', category_id=1,
                      price=Decimal('100'), stock=5),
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
async def test_catalog_is_cacheable_with_etag_but_private_api_stays_no_store(env):
    first = await env.get('/api/public/catalog')
    assert first.status_code == 200
    assert first.headers['cache-control'] == 'public, max-age=30, stale-while-revalidate=60'
    etag = first.headers['etag']
    again = await env.get('/api/public/catalog', headers={'If-None-Match': etag})
    assert again.status_code == 304 and again.content == b'' and again.headers['etag'] == etag
    assert (await env.get('/api/public/catalog', headers={'If-None-Match': 'W/' + etag})).status_code == 304
    assert (await env.get('/api/public/catalog', headers={'If-None-Match': '"other"'})).status_code == 200
    # Дані покупця не кешуються ніде, навіть якщо шлях схожий.
    assert (await env.get('/api/web/session')).headers['cache-control'] == 'no-store'
    assert (await env.post('/api/public/catalog')).headers.get('cache-control', 'no-store') == 'no-store'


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
    assert isinstance(config['festive'], bool), 'сайт сам не рахує сезон: сервер віддає готове рішення'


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
    assert detail['contact_name'] == 'Шевченко Тарас'
    defaults = (await env.get('/api/web/checkout/defaults')).json()
    assert (defaults['contact_surname'], defaults['contact_name']) == ('Шевченко', 'Тарас')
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
    assert (await env.get('/api/public/site-config')).json()['shop_name'] == 'Vaporka'
    page = (await env.get('/api/public/pages/delivery')).json()
    assert page['title'] == 'Доставка' and '{{' not in page['body']
    assert (await env.put('/api/documents/about', json={'body': '## Хто ми\n\n{{SHOP_NAME}} працює{{?SELLER_CODE}} {{SELLER_CODE}}{{/SELLER_CODE}}.'})).status_code in (401, 403)
    saved = (await env.put('/api/documents/about', headers=staff,
                           json={'body': '## Хто ми\n\n{{SHOP_NAME}} працює{{?SELLER_CODE}} {{SELLER_CODE}}{{/SELLER_CODE}}.'})).json()
    assert saved['is_default'] is False
    body = (await env.get('/api/public/pages/about')).json()['body']
    assert 'Vaporka' in body and settings.shop_name not in body and '{{' not in body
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
    site = out.split("server_name shop.example.com;", 1)[1].split("\nserver {", 1)[0]
    # www — лише 308 на голий домен, з тим самим сертифікатом (Origin CA покриває *.домен).
    www = out.split("server_name www.shop.example.com;", 1)[1].split("\n}", 1)[0]
    assert "return 308 https://shop.example.com$request_uri;" in www
    assert "server_name shop.example.com www.shop.example.com;" in out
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
        exec(compile((deploy / "domain_config.py").read_text(), "domain_config.py", "exec"),
             {"__name__": "__main__", "__file__": str(deploy / "domain_config.py")})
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


MANAGED = (b"# BEGIN Cloudflare Managed content\nUser-agent: *\n"
           b"Content-Signal: search=yes,ai-train=no,use=reference\nAllow: /\n\n"
           b"User-agent: GPTBot\nDisallow: /\n# END Cloudflare Managed Content\n\n")
SITE_ROBOTS = (b"User-agent: *\nAllow: /\nAllow: /api/public/\nDisallow: /api/\n\n"
               b"Sitemap: https://shop.example.com/sitemap.xml\n")
PLAIN = {"content-type": "text/plain; charset=utf-8"}


def test_panel_robots_is_plain_text_before_dashboard_fallback():
    dc, deploy = _deploy_module("domain_config")
    routes, _ = _deploy_module("check_public_routes")
    out = dc.render((deploy / "nginx/app.conf.template").read_text(), "panel.example.com", [])
    panel = out.rsplit("server_name panel.example.com;", 1)[1]
    assert "location = /robots.txt {" in panel
    block = panel.split("location = /robots.txt {", 1)[1].split("}", 1)[0]
    assert "default_type text/plain;" in block
    body = re.search(r'return 200 "([^"]+)";', block).group(1).replace(r"\n", "\n").encode()
    for prefix in (b"", MANAGED):
        assert routes.valid_robots((200, PLAIN, prefix + body))
        assert not routes.valid_robots((200, PLAIN, prefix + body + b"<!doctype html><html>"))
    assert not routes.valid_robots((200, PLAIN, MANAGED + b"<!doctype html><html>"))
    assert not routes.valid_robots((200, PLAIN, MANAGED + b"User-agent: GPTBot\nDisallow: /api/\n"))
    for location in ("location /app {", "location / {"):
        assert 'add_header X-Robots-Tag "noindex, nofollow" always;' in panel.split(location)[1].split("}")[0]


def test_site_robots_with_cloudflare_and_staging():
    routes, _ = _deploy_module("check_public_routes")
    site = "shop.example.com"
    staging = b"User-agent: *\nDisallow: /\n"
    assert routes.valid_robots((200, PLAIN, staging), site, staging=True)
    assert not routes.valid_robots((200, PLAIN, MANAGED + staging), site, staging=True)
    assert not routes.valid_robots((200, PLAIN, staging), site)
    for prefix in (b"", MANAGED):
        body = prefix + SITE_ROBOTS
        assert routes.valid_robots((200, PLAIN, body), site)
        assert not routes.valid_robots((200, {"content-type": "text/html"}, body), site)
        assert not routes.valid_robots((404, PLAIN, body), site)
        for bad in (body.replace(b"example.com/", b"example.com.evil/"),
                    body.replace(b"Allow: /api/public/", b""),
                    body.replace(b"Disallow: /api/", b""),
                    body + b"Allow: /api/\n", body + staging, body + b"<html>"):
            assert not routes.valid_robots((200, PLAIN, bad), site)


def test_site_route_check_detects_wrong_upstream_and_open_panel_api(tmp_path):
    routes, _ = _deploy_module("check_public_routes")
    html = b'<div id="root"></div><script type="module" src="/assets/index-1.js"></script>'
    answers = {
        ("/", False): (308, {"location": "https://shop.example.com/"}, b""),
        ("/", True): (200, {"content-type": "text/html"}, html),
        ("/assets/index-1.js", True): (200, {"content-type": "text/javascript"}, b""),
        ("/api/public/site-config", True): (200, {"content-type": "application/json"}, b'{"shop_name": "Vaporka"}'),
        ("/api/orders", True): (404, {}, b""),
        ("/robots.txt", True): (200, PLAIN, MANAGED + SITE_ROBOTS),
        ("/sitemap.xml", True): (200, {}, b"<sitemapindex><sitemap><loc>https://shop.example.com/sitemap-products.xml</loc>"
                                          b"</sitemap></sitemapindex>"),
        ("/sitemap-products.xml", True): (200, {}, b"<urlset></urlset>"),
        ("/product/999999999-check", True): (404, {}, b""),
        ("/cart", True): (200, {}, b'<meta name="robots" content="noindex, follow" />'),
    }

    def require(ok, host, path, result):
        if not ok:
            raise RuntimeError(path)

    routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    production = answers[("/robots.txt", True)]
    answers[("/robots.txt", True)] = (200, PLAIN, b"User-agent: *\nDisallow: /\n")
    routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require, staging=True)
    with pytest.raises(RuntimeError, match="/robots.txt"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/robots.txt", True)] = production
    # Без ssi on nginx віддає директиви як є — теги <head> не підставлено.
    answers[("/", True)] = (200, {"content-type": "text/html"}, html + b'<!--# include virtual="/__seo_head" -->')
    with pytest.raises(RuntimeError, match="SSI is off"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/", True)] = (200, {"content-type": "text/html"}, html)
    # Старий плоский sitemap або розділ, що пішов у статику сайту, — провал.
    flat = answers[("/sitemap.xml", True)]
    answers[("/sitemap.xml", True)] = (200, {}, b"<urlset></urlset>")
    with pytest.raises(RuntimeError, match="/sitemap.xml"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/sitemap.xml", True)] = flat
    answers[("/sitemap-products.xml", True)] = (200, {"content-type": "text/html"}, html)
    with pytest.raises(RuntimeError, match="sitemap-products"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/sitemap-products.xml", True)] = (200, {}, b"<urlset></urlset>")
    answers[("/product/999999999-check", True)] = (200, {}, b"")
    with pytest.raises(RuntimeError, match="HTTP 404"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/product/999999999-check", True)] = (404, {}, b"")
    cart = answers[("/cart", True)]
    answers[("/cart", True)] = (200, {}, b'<meta name="robots" content="index, follow" />')
    with pytest.raises(RuntimeError, match="must be noindex"):
        routes.check_site_routes("shop.example.com", lambda h, p, secure=True: answers[(p, secure)], require)
    answers[("/cart", True)] = cart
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
    with pytest.raises(ValueError, match="Vaporka"):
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


@pytest.mark.asyncio
async def test_old_products_without_key_data_stay_off_the_site_but_get_flagged(env):
    """Старий товар без фото й опису: є в Mini App, на сайті — ні, у панелі — «Потребує уваги»."""
    from api.schemas import ProductOut
    repo = SqlRepository(env.session)
    assert 5 not in [p['id'] for p in (await env.get('/api/public/catalog')).json()['products']]
    assert (await env.get('/api/public/products/5')).status_code == 404
    assert 5 in [p.id for p in await repo.list_products(channel='miniapp')]
    old = ProductOut.model_validate(await repo.get_product(5))
    assert old.site_issues == ['photo', 'description'] and 'seo_title' in old.seo_hints
    assert ProductOut.model_validate(await repo.get_product(1)).site_issues == []
    flagged = await repo.list_products(inventory='attention')
    assert [p.id for p in flagged] == [4, 5]  # 4 — активний товар у прихованій категорії
    assert await repo.count_products(only_active=False, inventory='attention') == 2
    # Покупець не купить його на сайті навіть зі старого кошика браузера.
    headers = await csrf(env)
    response = await env.post('/api/web/checkout/quote', headers=headers, json={'items': [{'product_id': 5, 'qty': 1}]})
    assert response.status_code == 409 and 'недоступні на сайті' in response.json()['detail']
    check = (await env.post('/api/web/cart/check', json={'items': [{'product_id': 5, 'qty': 1}]})).json()['items'][0]
    assert check['available'] is False


@pytest.mark.asyncio
async def test_category_channels_hide_groups_separately_on_site_and_in_miniapp(env):
    repo = SqlRepository(env.session)
    await repo.update_category(1, {'show_on_site': False})
    data = (await env.get('/api/public/catalog')).json()
    assert data['products'] == [] and data['categories'] == []
    assert sorted(p.id for p in await repo.list_products(channel='miniapp')) == [1, 2, 5]
    await repo.update_category(1, {'show_on_site': True, 'show_in_miniapp': False})
    assert await repo.list_products(channel='miniapp') == [] and await repo.list_categories(channel='miniapp') == []
    assert sorted(p['id'] for p in (await env.get('/api/public/catalog')).json()['products']) == [1, 2]
    product = await repo.get_product(1)
    assert product.published_in('site') and not product.published_in('miniapp') and product.is_published
    # Субкатегорія з прихованою для Mini App батьківською категорією теж прихована.
    assert await repo.list_subcategories(channel='miniapp') == []


@pytest.mark.asyncio
async def test_seo_head_canonical_404_and_sitemap(env, monkeypatch):
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    repo = SqlRepository(env.session)
    head = await seo.head_for(repo, '/product/1-old-name?utm_source=x')
    assert '<link rel="canonical" href="https://shop.example.com/product/1-ridyna-30-ml" />' in head
    assert '"@type":"Product"' in head and '"price":"600.00"' in head and 'og:image' in head
    assert '<title>Рідина 30 мл — купити за 600 грн | Vaporka</title>' in head
    await repo.update_product(1, {'seo_title': 'Рідина <script>alert(1)</script>', 'seo_description': 'Свій опис'})
    head = await seo.head_for(repo, '/product/1')
    assert '<script>alert' not in head and 'Свій опис' in head
    assert await seo.page_exists(repo, '/product/1-x') and not await seo.page_exists(repo, '/product/5')
    assert not await seo.page_exists(repo, '/catalog/2') and await seo.page_exists(repo, '/catalog/1-ridyny')
    assert await seo.page_exists(repo, '/cart') and 'noindex' in await seo.head_for(repo, '/checkout')
    assert not await seo.page_exists(repo, '/no-such-page')
    sitemap = await seo.sitemap(repo)
    assert '/product/1-' in sitemap and '/product/2-' in sitemap and '/product/5-' not in sitemap
    robots = await seo.robots(repo)
    assert 'Sitemap: https://shop.example.com/sitemap.xml' in robots
    # Рендерер Google мусить отримати дані SPA: site-config, каталог, документи, блог.
    assert 'Allow: /api/public/\n' in robots and 'Disallow: /api/\n' in robots
    # noindex діє лише там, куди роботу дозволено зайти: PRIVATE не в Disallow.
    assert robots.count('Disallow:') == 1
    for path in seo.PRIVATE:
        assert 'content="noindex, follow"' in await seo.head_for(repo, path), path
    assert await seo.resolve(repo, '/index.html') == (True, 'https://shop.example.com/')
    assert await seo.resolve(repo, '/index.html?utm_source=x') == (True, 'https://shop.example.com/?utm_source=x')
    routes, _ = _deploy_module("check_public_routes")
    assert routes.valid_robots((200, PLAIN, MANAGED + robots.encode()), "shop.example.com")
    assert 'content="index, follow' in head
    monkeypatch.setattr(settings, "staging", True)
    assert 'content="noindex, follow"' in await seo.head_for(repo, '/product/1')
    assert seo.slugify("Рідина Ґудзик з'їсти 30 мл") == 'ridyna-gudzyk-zisty-30-ml'


@pytest.mark.asyncio
async def test_blog_can_be_switched_off_in_settings(env, monkeypatch):
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache, save_shop_settings
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    repo = SqlRepository(env.session)
    assert (await env.get('/api/public/blog')).status_code == 200
    await save_shop_settings(repo, {'blog_enabled': False})
    invalidate_cache()
    assert (await env.get('/api/public/blog')).status_code == 404
    assert (await env.get('/api/public/site-config')).json()['blog_enabled'] is False
    assert not await seo.page_exists(repo, '/blog') and '/blog' not in await seo.sitemap(repo)
    await save_shop_settings(repo, {'blog_enabled': True})
    invalidate_cache()


def test_site_nginx_block_inserts_seo_head_and_answers_real_404():
    config, _ = _deploy_module("domain_config")
    block = config.render("__SITE_SERVERS__", "elfar.pp.ua", [], "shop.example.com", edge_conf="/nonexistent")
    assert "auth_request /__page_exists;" in block and "error_page 403 =404 /__page_missing;" in block
    assert "ssi on;" in block and 'proxy_set_header X-Site-Path $request_uri;' in block
    assert "/api/public/seo/sitemap.xml" in block and "/api/public/seo/robots.txt" in block
    assert "location = /llms.txt" in block and "/api/public/seo/llms.txt" in block
    # Збій API не ламає сторінку: 500 auth_request — сторінка без перевірки, помилка head — типові теги.
    assert "error_page 500 = /__page_unchecked;" in block and "= /__seo_empty;" in block


async def _seo_client(env):
    from api.routers import seo as seo_router
    app = FastAPI()
    app.include_router(seo_router.router, prefix='/api/public/seo')
    repo = SqlRepository(env.session)
    app.dependency_overrides[get_repo] = lambda: repo
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN), repo


@pytest.mark.asyncio
async def test_seo_head_parity_with_accord(env, staff, monkeypatch):
    """x-default, og:title, RSS, @id-звʼязки, CollectionPage, BlogPosting, noindex пошуку й статті."""
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    repo = SqlRepository(env.session)
    home = await seo.head_for(repo, '/')
    assert 'hreflang="x-default" href="https://shop.example.com/"' in home
    assert 'type="application/rss+xml"' in home and 'https://shop.example.com/blog/rss.xml' in home
    assert '"@id":"https://shop.example.com/#website"' in home and '"inLanguage":"uk-UA"' in home
    assert '"publisher":{"@id":"https://shop.example.com/#organization"}' in home and '"EntryPoint"' in home
    product = await seo.head_for(repo, '/product/1')
    title = product.split("<title>")[1].split("</title>")[0]
    assert title.startswith("Рідина 30 мл") and f'<meta property="og:title" content="{title}" />' in product
    assert '"@id":"https://shop.example.com/product/1-ridyna-30-ml#product"' in product
    assert 'content="new"' in product and 'product:condition' in product
    category = await seo.head_for(repo, '/catalog/1-ridyny')
    assert '"@type":"CollectionPage"' in category and '"ItemList"' in category
    assert '/product/1-ridyna-30-ml' in category and '/product/5-' not in category
    search = await seo.head_for(repo, '/catalog?q=рідина')
    assert 'noindex' in search and 'rel="canonical"' not in search
    assert 'rel="canonical"' in await seo.head_for(repo, '/catalog?sort=price')

    draft = {'title': 'Як обрати рідину', 'excerpt': 'Коротко', 'rubric': 'Поради', 'body': 'Текст статті ' * 30,
             'status': 'published', 'author_name': 'Олена Коваль', 'focus_keyword': 'вибір рідини'}
    post = (await env.post('/api/blog/posts', headers=staff, json=draft)).json()
    assert post['focus_keyword'] == 'вибір рідини' and post['noindex'] is False
    article = await seo.head_for(repo, f"/blog/{post['slug']}")
    assert '"@type":"BlogPosting"' in article and '"keywords":"вибір рідини"' in article
    assert '"author":{"@type":"Person","name":"Олена Коваль"}' in article and '"wordCount":60' in article
    assert 'article:modified_time' in article and '"isPartOf":{"@type":"Blog"' in article
    assert 'index, follow' in article
    hidden = (await env.put(f"/api/blog/posts/{post['id']}", headers=staff,
                            json={**draft, 'noindex': True, 'version': post['version']})).json()
    assert hidden['noindex'] is True
    article = await seo.head_for(repo, f"/blog/{post['slug']}")
    assert 'noindex, follow' in article and await seo.page_exists(repo, f"/blog/{post['slug']}")
    from urllib.parse import quote
    assert '/blog/' + quote(hidden['slug']) not in await seo.sitemap(repo), 'noindex articles stay out of the sitemap'


@pytest.mark.asyncio
async def test_llms_txt_describes_shop_and_links_catalog_docs_and_blog(env, staff, monkeypatch):
    """llms.txt (llmstxt.org): Markdown-текст, а не HTML SPA; лише категорії з товарами на сайті."""
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    seo.invalidate()
    client, repo = await _seo_client(env)
    async with client:
        await env.post('/api/blog/posts', headers=staff, json={
            'title': 'Поради [новачкам]', 'excerpt': 'Коротко', 'body': 'Текст статті ' * 10, 'status': 'published'})
        seo.invalidate()
        response = await client.get('/api/public/seo/llms.txt')
        assert response.status_code == 200 and response.headers['content-type'].startswith('text/plain')
        text = response.text
        assert text.startswith('# Vaporka\n\n> ')
        assert '- [Рідини](https://shop.example.com/catalog/1-ridyny): ' in text and '/catalog/2' not in text
        assert '- [Політика конфіденційності](https://shop.example.com/privacy)' in text
        assert '- [Контакти та підтримка](https://shop.example.com/contacts)' in text
        assert '## Блог' in text and '[Поради (новачкам)](https://shop.example.com/blog/' in text
        assert 'від 18 років' in text and '<html' not in text
        etag = response.headers['etag']
        assert (await client.get('/api/public/seo/llms.txt', headers={'If-None-Match': etag})).status_code == 304


@pytest.mark.asyncio
async def test_sitemap_index_sections_rss_etag_and_cache(env, staff, monkeypatch):
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache, save_shop_settings
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    seo.invalidate()
    client, repo = await _seo_client(env)
    async with client:
        index = await client.get('/api/public/seo/sitemap.xml')
        assert index.status_code == 200 and '<sitemapindex' in index.text
        for name in ('pages', 'products', 'blog'):
            assert f'https://shop.example.com/sitemap-{name}.xml' in index.text
        etag = index.headers['etag']
        assert (await client.get('/api/public/seo/sitemap.xml', headers={'If-None-Match': etag})).status_code == 304
        products = (await client.get('/api/public/seo/sitemap-products.xml')).text
        assert '/product/1-ridyna-30-ml' in products and '<image:loc>https://shop.example.com/media/p1.jpg' in products
        assert re.search(r'<lastmod>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', products), 'full ISO lastmod as in ACCORD'
        pages = (await client.get('/api/public/seo/sitemap-pages.xml')).text
        assert '/catalog/1-ridyny' in pages and '/contacts' in pages
        assert (await client.get('/api/public/seo/sitemap-nope.xml')).status_code == 404

        post = (await env.post('/api/blog/posts', headers=staff, json={
            'title': 'Новини магазину', 'excerpt': 'Що нового', 'body': 'Текст статті ' * 10, 'status': 'published'})).json()
        blog = (await client.get('/api/public/seo/sitemap-blog.xml')).text
        from urllib.parse import quote
        assert '/blog/' + quote(post['slug']) in blog, 'saving an article invalidates the cache'
        rss = await client.get('/api/public/seo/blog-rss.xml')
        assert rss.status_code == 200 and 'application/rss+xml' in rss.headers['content-type']
        assert '<title>Новини магазину</title>' in rss.text and '<atom:link href="https://shop.example.com/blog/rss.xml"' in rss.text

        # Майбутня стаття: її немає зараз, а кеш спливає до часу її виходу.
        from datetime import datetime, timedelta, timezone
        later = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
        await env.post('/api/blog/posts', headers=staff, json={
            'title': 'Заплановано', 'body': 'Текст статті ' * 10, 'status': 'published', 'published_at': later})
        await client.get('/api/public/seo/sitemap.xml')
        cached = next(iter(seo._CACHE.values()))
        assert cached['expires'] - __import__('time').monotonic() <= 31
        assert '/blog/' + quote('заплановано') not in cached['docs']['blog']

        await save_shop_settings(repo, {'blog_enabled': False})
        invalidate_cache()
        index = (await client.get('/api/public/seo/sitemap.xml')).text
        assert 'sitemap-blog' not in index, 'settings fingerprint drops the stale cache'
        assert (await client.get('/api/public/seo/sitemap-blog.xml')).status_code == 404
        assert (await client.get('/api/public/seo/blog-rss.xml')).status_code == 404
        assert 'rss+xml' not in await seo.head_for(repo, '/')
        await save_shop_settings(repo, {'blog_enabled': True})
        invalidate_cache()


@pytest.mark.asyncio
async def test_indexnow_key_file_and_debounced_notify(env, monkeypatch):
    from shop.services import indexnow, seo
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    client, repo = await _seo_client(env)
    async with client:
        monkeypatch.setattr(settings, 'indexnow_key', '')
        assert indexnow.key() is None
        assert (await client.get('/api/public/seo/indexnow/abcdef12.txt')).status_code == 404
        monkeypatch.setattr(settings, 'indexnow_key', 'bad_key!')
        assert indexnow.key() is None, 'only [A-Za-z0-9-]{8,128}'
        monkeypatch.setattr(settings, 'indexnow_key', 'abcdef1234567890')
        assert (await client.get('/api/public/seo/indexnow/abcdef1234567890.txt')).text == 'abcdef1234567890'
        assert (await client.get('/api/public/seo/indexnow/someoneelse1.txt')).status_code == 404

    sent = []

    async def fake_send(origin, urls):
        sent.append((origin, urls))
    monkeypatch.setattr(indexnow, 'send', fake_send)
    monkeypatch.setattr(indexnow, 'DEBOUNCE_SECONDS', 0.01)
    await seo.announce(repo, '/product/1-ridyna-30-ml')
    await seo.announce(repo, '/product/2-kartrydzh', '//evil.example/x')
    import asyncio
    await asyncio.sleep(0.1)
    assert sent == [('https://shop.example.com', ['https://shop.example.com/product/1-ridyna-30-ml',
                                                  'https://shop.example.com/product/2-kartrydzh',
                                                  'https://shop.example.com/sitemap.xml'])]
    assert indexnow.urls('http://shop.example.com', '/x') == [], 'only https origins'


def test_indexnow_key_is_editable_and_generated_in_the_env_panel():
    from shop import env_catalog
    from shop.config import Settings
    item = next(i for i in env_catalog.describe(Settings) if i['field'] == 'indexnow_key')
    assert item['group'] == 'site' and item['generate'] and not item['secret']
    assert re.fullmatch(r'[0-9a-f]{32}', env_catalog.generate('indexnow_key'))
    field = Settings.model_fields['indexnow_key']
    assert env_catalog.normalize('indexnow_key', 'abc-DEF-123', field) == 'abc-DEF-123'
    with pytest.raises(env_catalog.EnvValueError):
        env_catalog.normalize('indexnow_key', 'has_underscore', field)


def test_site_nginx_routes_sitemap_sections_rss_and_indexnow_before_static():
    config, _ = _deploy_module("domain_config")
    block = config.render("__SITE_SERVERS__", "elfar.pp.ua", [], "shop.example.com", edge_conf="/nonexistent")
    sections = block.index('location ~ "^/sitemap-(pages|products|blog)\\.xml$"')
    key = block.index('location ~ "^/([A-Za-z0-9-]{8,128})\\.txt$"')
    static = block.index('location ~ "^/[A-Za-z0-9._-]+\\.(?:svg|png')
    assert sections < static and key < static, 'regex locations match in order: API routes must come first'
    assert "location = /blog/rss.xml" in block and "/api/public/seo/blog-rss.xml" in block
    assert 'location ~ "^/sitemap[^/]*\\.xml$" { return 404; }' in block


def test_site_nginx_sends_one_copy_of_security_headers_on_api_answers():
    """robots.txt, sitemap і /api/public/ мали по два nosniff і два різні Referrer-Policy:
    їх ставив і бекенд, і nginx. Копії бекенду приховано на рівні сервера сайту."""
    config, _ = _deploy_module("domain_config")
    block = config.render("__SITE_SERVERS__", "elfar.pp.ua", [], "shop.example.com", edge_conf="/nonexistent")
    site = block[block.index("server_name shop.example.com;"):]
    assert "proxy_hide_header X-Content-Type-Options;" in site and "proxy_hide_header Referrer-Policy;" in site
    assert 'add_header Referrer-Policy "strict-origin-when-cross-origin" always;' in site


@pytest.mark.asyncio
async def test_cached_destination_checked_before_checkout(env, monkeypatch, tmp_path):
    from shop.services import novaposhta as np, shop_settings
    monkeypatch.setattr(shop_settings, '_cache', None)
    monkeypatch.setattr(settings, 'novaposhta_api_key', 'qa-directory')
    monkeypatch.setattr(np, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(np, '_cache', {})

    async def provider(payload):
        return {'success': True, 'data': [{'Ref': 'wh1', 'Number': '1', 'CityRef': 'kyiv',
                                         'Description': 'Відділення №1'}]}

    monkeypatch.setattr(np, '_post', provider)
    response = await env.get('/api/web/delivery/warehouses?city_ref=kyiv&q=1')
    assert response.json()['items'][0]['ref'] == 'wh1'
    np._cache.clear()
    assert await np.cached_warehouse_city('other-key', 'wh1') is None
    headers = await csrf(env)
    quote = await env.post('/api/web/checkout/quote', headers=headers, json={'items': [{'product_id': 1, 'qty': 2}]})
    data = address(quote_token=quote.json()['quote_token'], delivery_city_ref='lviv', delivery_warehouse_ref='wh1')
    assert (await env.post('/api/web/checkout', headers=headers, json=data)).status_code == 422
    assert await env.session.scalar(select(m.Order)) is None
    data['delivery_city_ref'] = 'kyiv'
    assert (await env.post('/api/web/checkout', headers=headers, json=data)).status_code == 200
    saved = await env.session.scalar(select(m.Order))
    assert saved.delivery_city_ref == 'kyiv' and saved.delivery_warehouse_ref == 'wh1'


@pytest.mark.asyncio
async def test_products_with_only_a_subcategory_belong_to_its_category(env):
    """Панель дозволяє товар лише з субкатегорією: сайт мав показувати «0 позицій»."""
    env.session.add_all([
        m.Subcategory(id=6, name='Elf Bar DUKE 30000', category_id=1, description='## DUKE\n\nТекст'),
        m.Product(id=6, sku='P6', name='Elf Bar DUKE Grape', name_lower='elf bar duke grape', category_id=None,
                  subcategory_id=6, price=Decimal('500'), stock=0, photo_url='/media/p6.jpg',
                  description='Одноразка з великим ресурсом затяжок і зручним екраном заряду. ' * 2),
    ])
    await env.session.commit()
    data = (await env.get('/api/public/catalog')).json()
    duke = next(p for p in data['products'] if p['id'] == 6)
    assert duke['category_id'] == 1 and duke['category_name'] == 'Рідини'
    assert data['categories'][0]['count'] == 3
    sub = next(s for s in data['subcategories'] if s['id'] == 6)
    assert sub['count'] == 1 and sub['description'].startswith('## DUKE')
    assert (await env.get('/api/public/products/6')).json()['category_id'] == 1

    from shop.services import seo
    repo = SqlRepository(env.session)
    assert 6 in [p.id for p in await seo._site_products(repo) if p.category_id == 1], 'SEO, sitemap and JSON-LD see it'
    assert (await seo.site_product(repo, 6)).category_name == 'Рідини'


@pytest.mark.asyncio
async def test_back_in_stock_alert_by_phone_then_panel_notification(env):
    from shop.services import stock_alerts
    env.session.add(m.Product(id=7, sku='P7', name='Чекаю', name_lower='чекаю', category_id=1, price=Decimal('300'),
                              stock=0, photo_url='/media/p7.jpg', description='Опис товару для сайту. ' * 5))
    await env.session.commit()
    headers = await csrf(env)
    assert (await env.post('/api/web/stock-alerts', json={'product_id': 7}, headers=headers)).status_code == 422
    assert (await env.post('/api/web/stock-alerts', json={'product_id': 7, 'phone': '123'}, headers=headers)).status_code == 422
    assert (await env.post('/api/web/stock-alerts', json={'product_id': 1, 'phone': '0671234567'}, headers=headers)).status_code == 422, 'in stock'
    assert (await env.post('/api/web/stock-alerts', json={'product_id': 7, 'phone': '0671234567'})).status_code == 403, 'CSRF'
    first = await env.post('/api/web/stock-alerts', json={'product_id': 7, 'phone': '067 123 45 67'}, headers=headers)
    assert first.status_code == 200 and first.json()['created'] and first.json()['phone'] == '+380671234567'
    again = await env.post('/api/web/stock-alerts', json={'product_id': 7, 'phone': '0671234567'}, headers=headers)
    assert again.json()['created'] is False
    assert (await env.get('/api/web/stock-alerts')).json()['product_ids'] == [7]

    repo = SqlRepository(env.session)
    sent = []

    async def send(tg_id, text, bot_id):
        sent.append(tg_id)
        return True

    assert (await stock_alerts.notify_restocked(repo, send=send))['products'] == 0, 'still out of stock'
    await repo.set_stock(7, 4)
    result = await stock_alerts.notify_restocked(repo, send=send)
    assert result == {'products': 1, 'alerts': 1, 'telegram': 0, 'phones': 1} and sent == []
    note = await env.session.scalar(select(m.PanelNotification).where(m.PanelNotification.kind == 'stock.back'))
    assert note and '+380671234567' in note.body and note.href == '/catalog/products/7'
    assert (await stock_alerts.notify_restocked(repo, send=send))['products'] == 0, 'notified once'
    assert (await env.get('/api/web/stock-alerts')).json()['product_ids'] == []


@pytest.mark.asyncio
async def test_back_in_stock_alert_goes_to_linked_telegram(env):
    from shop.services import stock_alerts
    env.session.add(m.Product(id=8, sku='P8', name='Telegram', name_lower='telegram', category_id=1, price=Decimal('300'),
                              stock=0, photo_url='/media/p8.jpg', description='Опис товару для сайту. ' * 5))
    await env.session.commit()
    headers = await csrf(env)
    await env.post('/api/web/stock-alerts', json={'product_id': 8, 'phone': '0671234567'}, headers=headers)
    account = await env.session.scalar(select(m.WebsiteAccount))
    account.linked_telegram_user_id = 1
    await env.session.commit()
    assert (await env.get('/api/web/stock-alerts')).json()['telegram'] is True
    repo = SqlRepository(env.session)
    await repo.set_stock(8, 2)
    sent = []

    async def send(tg_id, text, bot_id):
        sent.append((tg_id, text))
        return True

    result = await stock_alerts.notify_restocked(repo, send=send)
    assert result['telegram'] == 1 and result['phones'] == 0
    assert sent[0][0] == 111 and 'Telegram' in sent[0][1]


def test_markdown_from_panel_becomes_telegram_html():
    from shop.telegram_text import markdown_html
    text = '## Як це працює\n\nОдноразка – **це** <просто>.\n\n- Vozol\n- [Elf](https://x.ua)'
    assert markdown_html(text) == ('<b>Як це працює</b>\n\nОдноразка – <b>це</b> &lt;просто&gt;.\n\n'
                                   '• Vozol\n• <a href="https://x.ua">Elf</a>')
    assert markdown_html(text, lead_only=True) == 'Одноразка – <b>це</b> &lt;просто&gt;.'


@pytest.mark.asyncio
async def test_seo_subcategory_pages_and_canonical_redirects(env, monkeypatch):
    """Субкатегорія — окрема сторінка для пошуку; дублікати адрес — 301 на канонічну."""
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    seo.invalidate()
    repo = SqlRepository(env.session)
    # Сторінка субкатегорії: власні title, canonical, хлібні крихти з 4 рівнів і список товарів.
    head = await seo.head_for(repo, '/catalog/1-ridyny/1-solovi')
    assert '<title>Сольові — Рідини: купити, ціна від 600 грн | Vaporka</title>' in head
    assert '<link rel="canonical" href="https://shop.example.com/catalog/1-ridyny/1-solovi" />' in head
    assert '"@type":"CollectionPage"' in head and '/product/1-ridyna-30-ml' in head and '/product/2-' not in head
    assert head.count('"@type":"ListItem"') >= 5  # 4 крихти + товар
    # Без власного тексту — автоопис з кількістю й ціною, а не порожнє місце.
    assert '1 позиція' in head and 'від 600 грн' in head
    assert await seo.page_exists(repo, '/catalog/1-ridyny/1-solovi')
    assert not await seo.page_exists(repo, '/catalog/1-ridyny/2')  # немає такої субкатегорії
    assert not await seo.page_exists(repo, '/catalog/2/1')  # категорія прихована
    await seo.document(repo, 'pages')
    pages, _ = await seo.document(repo, 'pages')
    assert 'https://shop.example.com/catalog/1-ridyny/1-solovi' in pages
    # Канонічні адреси — без переадресації.
    for path in ('/', '/catalog', '/product/1-ridyna-30-ml', '/catalog/1-ridyny', '/catalog/1-ridyny/1-solovi', '/delivery'):
        assert await seo.resolve(repo, path) == (True, None), path
    # Дублікати — 301 на канонічну, параметри (utm, фільтри) переносяться.
    assert await seo.resolve(repo, '/product/1-old-name?utm_source=x') == (True, 'https://shop.example.com/product/1-ridyna-30-ml?utm_source=x')
    assert await seo.resolve(repo, '/product/1') == (True, 'https://shop.example.com/product/1-ridyna-30-ml')
    assert await seo.resolve(repo, '/catalog/') == (True, 'https://shop.example.com/catalog')
    assert await seo.resolve(repo, '/catalog/1-ridyny?sub=1&sort=name') == (True, 'https://shop.example.com/catalog/1-ridyny/1-solovi?sort=name')
    assert await seo.resolve(repo, '/catalog/1/1-x') == (True, 'https://shop.example.com/catalog/1-ridyny/1-solovi')
    # Прихований товар — 404, а не переадресація: він може повернутися.
    assert await seo.resolve(repo, '/product/5-staryi-tovar') == (False, None)


@pytest.mark.asyncio
async def test_seo_exists_endpoint_answers_redirect_for_nginx(env, monkeypatch):
    from api.routers import seo as seo_router
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    repo = SqlRepository(env.session)
    app = FastAPI()
    app.include_router(seo_router.router, prefix='/api/public/seo')
    app.dependency_overrides[get_repo] = lambda: repo
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
        moved = await http.get('/api/public/seo/exists', headers={'X-Site-Path': '/product/1-old?utm=1'})
        assert moved.status_code == 401 and moved.headers['x-seo-redirect'] == 'https://shop.example.com/product/1-ridyna-30-ml?utm=1'
        ok = await http.get('/api/public/seo/exists', headers={'X-Site-Path': '/product/1-ridyna-30-ml'})
        assert ok.status_code == 204
        assert (await http.get('/api/public/seo/exists', headers={'X-Site-Path': '/product/99'})).status_code == 403


def test_site_nginx_block_turns_redirect_answer_into_301():
    config, _ = _deploy_module("domain_config")
    block = config.render("__SITE_SERVERS__", "elfar.pp.ua", [], "shop.example.com", edge_conf="/nonexistent")
    assert "auth_request_set $seo_redirect $upstream_http_x_seo_redirect;" in block
    assert "error_page 401 =301 $seo_redirect;" in block


@pytest.mark.asyncio
async def test_seo_audit_finds_real_problems(env, monkeypatch):
    from shop.services import seo, seo_audit
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    repo = SqlRepository(env.session)
    await repo.update_product(2, {'name': 'Рідина 30 мл', 'price': Decimal('600'),
                                   'description': 'Див. [каталог](/catalog/1) і [старе](/product/77). ' * 8})
    seo.invalidate()
    report = await seo_audit.audit(repo)
    checks = {c['key']: c for c in report['checks']}
    # Два товари з однаковими назвою й ціною — однаковий title.
    assert checks['duplicate_titles']['count'] == 2
    # Посилання: /catalog/1 — стара адреса (301), /product/77 — 404.
    details = ' '.join(i['detail'] for i in checks['links']['items'])
    assert '/product/77: сторінки немає' in details and '/catalog/1: стара адреса, правильна /catalog/1-ridyny' in details
    # Старий товар без фото й опису активний, але не на сайті.
    assert any(i['href'] == '/catalog/products/5' for i in checks['not_on_site']['items'])
    # Категорія й субкатегорія без тексту.
    labels = [i['label'] for i in checks['thin_groups']['items']]
    assert 'Рідини' in labels and 'Рідини › Сольові' in labels
    assert checks['setup']['count'] >= 2 and 0 <= report['score'] < 100
    assert report['sitemap'] == {'products': 2, 'categories': 1, 'subcategories': 1}


@pytest.mark.asyncio
async def test_home_head_names_site_categories_and_has_preview_image(env, monkeypatch):
    """Без власного hero головна каже пошуку, що продається, і має фото для прев'ю в месенджерах."""
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    home = await seo.head_for(SqlRepository(env.session), '/')
    title = home.split('<title>', 1)[1].split('</title>', 1)[0]
    assert 'Каталог магазину' not in title and 'рідини' in title.lower() and 'Україні' in title
    assert '18+' in home.split('name="description" content="', 1)[1].split('"', 1)[0]
    assert '<meta property="og:image"' in home and 'summary_large_image' in home


def test_product_photo_preload_matches_the_website_img_exactly():
    """preload і <img> з однаковими URL/srcset/sizes, інакше браузер качає фото двічі."""
    import re
    from pathlib import Path
    from shop.services import seo
    ui = (Path(__file__).resolve().parents[2] / 'website/src/ui.jsx').read_text(encoding='utf-8')
    assert 'const WIDTHS = [' + ', '.join(map(str, seo.PHOTO_WIDTHS)) + ']' in ui
    assert f"big: '{seo.BIG_PHOTO_SIZES}'" in ui
    assert seo._MEDIA.pattern.removeprefix('^').removesuffix('$') in ui.replace('\\/', '/')  # у JS-регулярці «/» екрановано
    link = seo.preload_photo('/media/products/abc_1.jpg')
    assert 'href="/api/public/media/products/abc_1.jpg?w=960"' in link and 'fetchpriority="high"' in link
    assert '/api/public/media/products/abc_1.jpg?w=1600 1600w' in link and 'imagesizes=' in link
    assert seo.preload_photo('/api/public/products/3/photo') == '<link rel="preload" as="image" href="/api/public/products/3/photo" fetchpriority="high" />'
    assert seo.preload_photo('https://cdn.example.com/a.jpg') == '' and seo.preload_photo('') == ''


@pytest.mark.asyncio
async def test_product_head_preloads_its_main_photo(env, monkeypatch):
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    repo = SqlRepository(env.session)
    product = await seo.head_for(repo, '/product/1')
    photo = await seo.site_product(repo, 1)
    expected = seo.preload_photo(seo._photo(photo))
    assert (expected in product) if expected else 'rel="preload"' not in product
    assert 'rel="preload"' not in await seo.head_for(repo, '/catalog')


def test_category_preloads_the_photo_of_its_first_card_with_card_sizes():
    """Категорія: preload фото першої картки (товари в наявності першими, як у Listing) з sizes сітки."""
    from pathlib import Path
    from types import SimpleNamespace as P
    from shop.services import seo
    ui = (Path(__file__).resolve().parents[2] / 'website/src/ui.jsx').read_text(encoding='utf-8')
    assert f"'': '{seo.CARD_PHOTO_SIZES}'" in ui
    shop = lambda **kw: P(id=kw.get('id', 1), stock=kw.get('stock', 1), photo_url=kw.get('photo', ''), photo_file_id=None)
    out, first = shop(id=1, stock=0, photo='/media/products/a_1.jpg'), shop(id=2, photo='/media/products/b_2.jpg')
    meta = seo._first_card_preload([out, first])
    assert meta == {"preload_image": "/media/products/b_2.jpg", "preload_sizes": seo.CARD_PHOTO_SIZES}
    assert seo._first_card_preload([shop(photo='')]) == {} and seo._first_card_preload([]) == {}
    link = seo.preload_photo(meta["preload_image"], meta["preload_sizes"])
    assert 'imagesizes="(max-width: 900px) calc(50vw - 40px)' in link


@pytest.mark.asyncio
async def test_site_js_errors_land_in_the_storefront_log_with_server_side_context(env, monkeypatch):
    from shop import client_logging
    records = []

    class Capture:
        def __getattr__(self, level):
            return lambda message, extra=None: records.append((level, message, extra))
    monkeypatch.setattr(client_logging, 'get_logger', lambda: Capture())
    event = {'event': 'site.runtime.error', 'level': 'error', 'message': 'boom', 'error_name': 'TypeError',
             'path': '/catalog', 'session_id': 's1', 'app_version': 'website+abc',
             'details': {'file': '/assets/index-1.js', 'line': 3}}
    response = await env.post('/api/public/client-log', json=event, headers={'User-Agent': 'UA-test'})
    assert response.status_code == 204
    level, message, extra = records[-1]
    assert (level, message) == ('error', 'boom')
    assert extra['channel'] == 'site' and extra['event'] == 'site.runtime.error' and extra['userAgent'] == 'UA-test'
    assert extra['file'] == '/assets/index-1.js' and 'bot' not in extra
    # Лише події сайту, лише поля схеми, лише 16 КБ.
    assert (await env.post('/api/public/client-log', json={**event, 'event': 'storefront.launch'})).status_code == 422
    assert (await env.post('/api/public/client-log', json={**event, 'init_data_raw': 'x'})).status_code == 422
    assert (await env.post('/api/public/client-log', content=b'{' + b' ' * 17000 + b'}',
                           headers={'Content-Type': 'application/json'})).status_code == 413
    assert len(records) == 1


def test_site_nginx_limits_the_client_log_like_the_miniapp_one(tmp_path):
    dc, deploy = _deploy_module("domain_config")
    edge = tmp_path / "accord-main.conf"
    edge.write_text("server { server_name accordniche.pp.ua; }\n")
    out = dc.render((deploy / "nginx/app.conf.template").read_text(), "elfar.pp.ua", [], "shop.example.com", edge)
    site = out.split("server_name shop.example.com;", 1)[1].split("\nserver {", 1)[0]
    block = site.split("location = /api/public/client-log {", 1)[1].split("}", 1)[0]
    assert "client_max_body_size 16k;" in block and "limit_req zone=storefront_log burst=10 nodelay;" in block


@pytest.mark.asyncio
async def test_delivery_price_uses_catalog_prices_not_the_request(env, monkeypatch):
    """Сайт показує ту саму оцінку доставки, що й Mini App, із сумою з каталогу."""
    from types import SimpleNamespace
    from shop.services import delivery_estimate, novaposhta as np
    shop = SimpleNamespace(delivery_weight_per_item=0.5, delivery_cost_from=Decimal('70'),
                           volume_discount_enabled=False, volume_discount_min=Decimal('0'),
                           volume_discount_percent=0, novaposhta_api_key='k', novaposhta_sender_city='Київ',
                           delivery_courier_enabled=False)

    async def settings_stub(repo):
        return shop
    monkeypatch.setattr(website_shop, 'get_shop_settings', settings_stub)
    seen = {}

    async def city(key, name):
        return 'sender-ref'

    async def price(key, sender, recipient, to_door, declared, weight, cash_on_delivery=0):
        seen.update(declared=declared, weight=weight, cod=cash_on_delivery, recipient=recipient)
        return np.Price(cost=95.0, redelivery=32.0, weight=weight)
    monkeypatch.setattr(delivery_estimate.np, 'city_ref_by_name', city)
    monkeypatch.setattr(delivery_estimate.np, 'document_price', price)

    body = {'items': [{'product_id': 1, 'qty': 2}, {'product_id': 3, 'qty': 4}],
            'city_ref': 'c-kyiv', 'payment_method': 'cod'}
    data = (await env.post('/api/web/delivery/price', json=body)).json()
    assert data == {**data, 'source': 'novaposhta', 'cost': 95.0, 'redelivery': 32.0, 'approximate': True}
    # Знятий товар (id 3) не входить ні в суму, ні у вагу.
    assert seen == {'declared': 1200.0, 'weight': 1.0, 'cod': 1200.0, 'recipient': 'c-kyiv'}

    # Без CityRef — лише «від» із налаштувань, запиту до перевізника немає.
    seen.clear()
    data = (await env.post('/api/web/delivery/price', json={**body, 'city_ref': '', 'settlement_ref': 's'})).json()
    assert data['source'] == 'settings' and data['cost'] is None and data['cost_from'] == 70.0 and not seen

    # Збій Нової пошти не ламає оформлення.
    async def broken(*args, **kwargs):
        raise np.NovaPoshtaError('down')
    monkeypatch.setattr(delivery_estimate.np, 'document_price', broken)
    assert (await env.post('/api/web/delivery/price', json=body)).json()['source'] == 'settings'

    bad = await env.post('/api/web/delivery/price', json={**body, 'payment_method': 'bitcoin'})
    assert bad.status_code == 422
