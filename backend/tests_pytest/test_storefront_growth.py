"""Етап 4: «з цим купують», відгуки покупців з AggregateRating, анонімна воронка, HTML до JavaScript."""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import auth
from api.routers import seo as seo_router, site as site_router, storefront, website_shop
from shop import models as m
from shop.config import settings
from shop.entities import OperatorRole as Role
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository
from shop.services import storefront_growth as growth

ORIGIN = 'http://test'
ROOT = Path(__file__).resolve().parents[2]
NOW = datetime.now(timezone.utc)


def order(id, user_id, items, *, status=m.OrderStatus.DONE, state='pending', days=3):
    return m.Order(id=id, user_id=user_id, status=status, business_state=state, total=Decimal('100'),
                   contact_name='Шевченко Тарас Григорович', contact_surname='Шевченко',
                   contact_phone='0671234567', created_at=NOW - timedelta(days=days),
                   items=[m.OrderItem(product_id=pid, name=f'P{pid}', price=Decimal('100'), qty=1) for pid in items])


@pytest_asyncio.fixture
async def env(monkeypatch):
    monkeypatch.setattr(settings, 'jwt_secret', 'unit-test-secret-' * 4)
    monkeypatch.setattr(settings, 'dashboard_login', 'root')
    growth.clear_together_cache()
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        def product(id, name, stock=5, **extra):
            return m.Product(id=id, sku=f'P{id}', name=name, name_lower=name.lower(), category_id=1, price=Decimal('300') + id,
                             stock=stock, photo_url=f'/media/p{id}.jpg', description='Опис товару для сайту. ' * 8, **extra)
        session.add_all([
            m.User(id=1, tg_id=-11, referral_code='W1'), m.User(id=2, tg_id=-12, referral_code='W2'),
            m.User(id=3, tg_id=33, referral_code='T3'),
            m.WebsiteAccount(id=1, user_id=1), m.WebsiteAccount(id=2, user_id=2),
            m.Category(id=1, name='Рідини', description='Сольові рідини для подів.'),
            m.Subcategory(id=1, name='Сольові', category_id=1),
            product(1, 'Рідина Манго', subcategory_id=1), product(2, 'Картридж'), product(3, 'Випарник'),
            product(4, 'Розпродано', stock=0), product(6, 'Ще одна рідина', subcategory_id=1),
            m.Product(id=5, sku='P5', name='Знятий', name_lower='знятий', category_id=1, price=Decimal('100'), stock=5,
                      is_active=False),
            # Картридж і випарник беруть із рідиною в кількох замовленнях; знятий і розпроданий — теж, але сайт їх не радить.
            order(10, 3, [1, 2, 3, 4, 5]), order(11, 3, [1, 2, 4, 5]), order(12, 3, [1, 3, 4, 5]),
            order(13, 3, [1, 2], status=m.OrderStatus.NEW),
            order(14, 3, [1, 6], status=m.OrderStatus.CANCELLED), order(15, 3, [1, 6], status=m.OrderStatus.CANCELLED),
            # Покупці сайту: виконане, продаж за CRM, ще в дорозі, скасоване.
            order(20, 1, [1, 2]), order(21, 1, [3], status=m.OrderStatus.SHIPPED, state='sale'),
            order(22, 1, [6], status=m.OrderStatus.SHIPPED), order(23, 2, [1]),
        ])
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(site_router.public, prefix='/api/public')
        app.include_router(storefront.public, prefix='/api/public')
        app.include_router(website_shop.router, prefix='/api/web')
        app.include_router(storefront.web, prefix='/api/web')
        app.include_router(storefront.admin, prefix='/api/storefront')
        app.include_router(seo_router.router, prefix='/api/public/seo')
        app.dependency_overrides[get_repo] = lambda: repo
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
            http.session = session
            http.repo = repo
            yield http
    await engine.dispose()


@pytest.fixture
def staff():
    return {'Authorization': 'Bearer ' + auth.create_token('root', Role.SYSADMIN, 0)}


async def sign_in(http, account_id):
    """Сесія кабінету сайту для акаунта + CSRF-заголовки."""
    token = secrets.token_urlsafe(48)
    http.session.add(m.WebsiteSession(account_id=account_id, token_hash=website_shop._hash(token),
                                      expires_at=NOW + timedelta(days=1)))
    await http.session.commit()
    http.cookies.set(website_shop.SESSION_NAME, token)
    csrf = (await http.get('/api/web/session')).json()['csrf']
    return {'Origin': ORIGIN, 'X-CSRF-Token': csrf}


@pytest.mark.asyncio
async def test_bought_together_uses_real_orders_and_only_sellable_products(env):
    data = (await env.get('/api/public/related?ids=1')).json()
    # 2 і 3 — по 2+ не скасованих замовлення; 6 — лише в скасованих; 4 розпродано; 5 знято з сайту.
    assert data == {'together': [2, 3]}
    # Кошик: пара рахується для будь-якого з товарів, самі товари кошика не радимо.
    assert (await env.get('/api/public/related?ids=1,2')).json()['together'] == [3]
    assert (await env.get('/api/public/related?ids=abc')).status_code == 422


@pytest.mark.asyncio
async def test_review_needs_received_own_order_and_csrf(env):
    payload = {'order_id': 20, 'product_id': 1, 'rating': 5, 'text': 'Смак яскравий, вистачає надовго.'}
    assert (await env.get('/api/web/reviews/pending')).status_code == 401
    headers = await sign_in(env, 1)
    assert (await env.post('/api/web/reviews', json=payload, headers={'Origin': ORIGIN})).status_code == 403
    pending = (await env.get('/api/web/reviews/pending')).json()['items']
    assert {(i['order_id'], i['product_id']) for i in pending} == {(20, 1), (20, 2), (21, 3)}
    created = await env.post('/api/web/reviews', json=payload, headers=headers)
    assert created.status_code == 201 and created.json()['status'] == 'pending'
    assert (await env.post('/api/web/reviews', json=payload, headers=headers)).status_code == 409
    # Продаж за CRM — теж отримане; «в дорозі» — ні; чуже замовлення не видно.
    assert (await env.post('/api/web/reviews', json={**payload, 'order_id': 21, 'product_id': 3}, headers=headers)).status_code == 201
    assert (await env.post('/api/web/reviews', json={**payload, 'order_id': 22, 'product_id': 6}, headers=headers)).status_code == 422
    assert (await env.post('/api/web/reviews', json={**payload, 'order_id': 23}, headers=headers)).status_code == 404
    assert (await env.post('/api/web/reviews', json={**payload, 'product_id': 3}, headers=headers)).status_code == 422
    assert (await env.post('/api/web/reviews', json={**payload, 'product_id': 2, 'rating': 6}, headers=headers)).status_code == 422
    assert (await env.post('/api/web/reviews', json={**payload, 'product_id': 2, 'text': 'ок'}, headers=headers)).status_code == 422
    assert {(i['order_id'], i['product_id']) for i in (await env.get('/api/web/reviews/pending')).json()['items']} == {(20, 2)}
    row = await env.session.scalar(select(m.ProductReview).where(m.ProductReview.order_id == 20))
    assert row.author == 'Тарас Ш.' and row.user_id == 1
    # Без модерації відгук не на сайті.
    assert (await env.get('/api/public/products/1/reviews')).json()['count'] == 0


@pytest.mark.asyncio
async def test_moderation_publishes_reviews_rating_and_json_ld(env, staff, monkeypatch):
    from shop.services import seo
    from shop.services.shop_settings import invalidate_cache
    headers = await sign_in(env, 1)
    review = (await env.post('/api/web/reviews', headers=headers, json={
        'order_id': 20, 'product_id': 1, 'rating': 4, 'text': 'Добрий смак <b>манго</b>, трохи солодкий.'})).json()
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    invalidate_cache()
    assert (await env.get('/api/storefront/reviews')).status_code == 401
    queue = (await env.get('/api/storefront/reviews', headers=staff)).json()
    assert queue['counts']['pending'] == 1 and queue['items'][0]['product_name'] == 'Рідина Манго'
    approved = await env.patch(f'/api/storefront/reviews/{review["id"]}', headers=staff,
                               json={'status': 'approved', 'reply': 'Дякуємо!'})
    assert approved.status_code == 200 and approved.json()['moderated_by'] == 'root'
    env.session.add(m.ProductReview(product_id=1, order_id=10, user_id=3, rating=5, text='', author='Олена К.',
                                    status='approved', created_at=NOW))
    await env.session.commit()
    public = (await env.get('/api/public/products/1/reviews')).json()
    assert public['count'] == 2 and public['average'] == 4.5 and public['distribution']['4'] == 1
    assert next(i for i in public['items'] if i['author'] == 'Тарас Ш.')['reply'] == 'Дякуємо!'
    assert all('contact_phone' not in i and 'order_id' not in i for i in public['items'])
    head = await seo.head_for(env.repo, '/product/1')
    assert '"aggregateRating":{"@type":"AggregateRating","ratingValue":4.5,"reviewCount":2' in head
    assert '"@type":"Review"' in head and '<b>' not in head and 'Тарас Ш.' in head
    # Відхилений — зникає з сайту й оцінки.
    await env.patch(f'/api/storefront/reviews/{review["id"]}', headers=staff, json={'status': 'rejected'})
    assert (await env.get('/api/public/products/1/reviews')).json()['count'] == 1
    assert (await env.patch('/api/storefront/reviews/999', headers=staff, json={'status': 'approved'})).status_code == 404
    assert (await env.patch(f'/api/storefront/reviews/{review["id"]}', headers=staff, json={'status': 'x'})).status_code == 422
    # Товар без відгуків — без AggregateRating (Google не приймає нульову оцінку).
    assert 'aggregateRating' not in await seo.head_for(env.repo, '/product/2')


@pytest.mark.asyncio
async def test_deleting_product_or_order_removes_its_reviews(env):
    env.session.add_all([m.ProductReview(product_id=2, order_id=20, rating=5, status='approved', created_at=NOW),
                         m.ProductReview(product_id=3, order_id=21, rating=5, status='approved', created_at=NOW)])
    await env.session.commit()
    assert await env.repo.purge_product(2)
    assert await env.repo.delete_order(21)
    assert await env.session.scalar(select(func.count(m.ProductReview.id))) == 0


@pytest.mark.asyncio
async def test_funnel_is_anonymous_deduplicated_and_reported(env, staff):
    visitor = 'tab-' + 'a' * 20
    for step in ('visit', 'view_item', 'view_item', 'add_to_cart'):
        assert (await env.post('/api/public/funnel', json={'step': step, 'visitor': visitor, 'source': 'Google'})).status_code == 204
    other = 'tab-' + 'b' * 20
    for step in ('visit', 'view_item', 'add_to_cart', 'begin_checkout', 'purchase'):
        await env.post('/api/public/funnel', json={'step': step, 'visitor': other})
    assert (await env.post('/api/public/funnel', json={'step': 'refund', 'visitor': visitor})).status_code == 422
    # Невалідний id просто не рахується (без помилки для браузера).
    assert (await env.post('/api/public/funnel', json={'step': 'visit', 'visitor': 'short'})).status_code == 204
    rows = (await env.session.scalars(select(m.SiteFunnelEvent))).all()
    assert len(rows) == 8 and all(visitor not in r.visitor and len(r.visitor) == 32 for r in rows)
    assert {r.source for r in rows if r.step == 'visit'} == {'google', ''}
    assert (await env.get('/api/storefront/funnel')).status_code == 401
    env.session.add(m.Operator(id=7, login='manager', password_hash='x', role=Role.MANAGER.value))
    await env.session.commit()
    manager = {'Authorization': 'Bearer ' + auth.create_token('manager', Role.MANAGER, 7)}
    # Менеджер модерує відгуки, але звіт воронки — лише для адміністраторів.
    assert (await env.get('/api/storefront/reviews', headers=manager)).status_code == 200
    assert (await env.get('/api/storefront/funnel', headers=manager)).status_code == 403
    report = (await env.get('/api/storefront/funnel?days=7', headers=staff)).json()
    steps = {s['step']: s for s in report['steps']}
    assert [s['visits'] for s in report['steps']] == [2, 2, 2, 1, 1]
    assert steps['purchase']['of_first'] == 50.0 and steps['begin_checkout']['of_previous'] == 50.0
    assert {s['source']: s['visits'] for s in report['sources']} == {'google': 1, 'direct': 1}
    # Той самий id наступного дня — інший хеш: візити між днями не зіставити.
    assert growth.visitor_key(visitor, date(2026, 1, 1)) != growth.visitor_key(visitor, date(2026, 1, 2))
    env.session.add(m.SiteFunnelEvent(day=date.today() - timedelta(days=500), step='visit', visitor='x' * 32))
    await env.session.commit()
    assert await env.repo.prune_site_funnel() == 1


@pytest.mark.asyncio
async def test_funnel_separates_channels_and_counts_field_errors_by_name_only(env, staff):
    tab = 'tab-' + 'c' * 20
    for step in ('visit', 'begin_checkout'):
        assert (await env.post('/api/public/funnel', json={'step': step, 'visitor': tab, 'channel': 'miniapp'})).status_code == 204
    # Той самий id вкладки на сайті — окремий візит іншого каналу.
    assert (await env.post('/api/public/funnel', json={'step': 'visit', 'visitor': tab})).status_code == 204
    for field in ('phone', 'phone', 'city'):
        assert (await env.post('/api/public/funnel', json={'step': 'field_error', 'visitor': tab, 'channel': 'miniapp', 'field': field})).status_code == 204
    # Невідоме поле, вміст замість назви чи невідомий канал — відмова.
    for bad in ({'field': '0671234567'}, {'field': ''}, {'field': 'phone', 'channel': 'ios'}):
        body = {'step': 'field_error', 'visitor': tab, 'channel': 'miniapp', **bad}
        assert (await env.post('/api/public/funnel', json=body)).status_code == 422
    rows = (await env.session.scalars(select(m.SiteFunnelEvent))).all()
    assert sorted((r.channel, r.step, r.detail) for r in rows) == [
        ('miniapp', 'begin_checkout', ''), ('miniapp', 'field_error', 'city'), ('miniapp', 'field_error', 'phone'),
        ('miniapp', 'visit', ''), ('site', 'visit', '')]
    for i, (channel, method, status) in enumerate([
        ('telegram_miniapp', 'card', m.OrderStatus.DONE), ('telegram_miniapp', 'card', m.OrderStatus.CANCELLED),
        ('telegram_miniapp', 'cod', m.OrderStatus.SHIPPED), ('elfar_website', 'cod', m.OrderStatus.NEW),
        ('telegram_bot', 'cod', m.OrderStatus.DONE)]):
        row = order(40 + i, 3, [1], status=status, days=1)
        row.payment_method, row.attribution = method, {'channel': channel}
        env.session.add(row)
    await env.session.commit()
    report = (await env.get('/api/storefront/funnel?days=7&channel=miniapp', headers=staff)).json()
    assert report['channel'] == 'miniapp' and [s['visits'] for s in report['steps']] == [1, 0, 0, 1, 0]
    # Повтор помилки того самого поля в тій самій вкладці за день не рахується.
    assert sorted(report['field_errors'], key=lambda e: e['field']) == [
        {'field': 'city', 'label': 'Населений пункт', 'visits': 1, 'of_checkout': 100.0},
        {'field': 'phone', 'label': 'Телефон', 'visits': 1, 'of_checkout': 100.0},
    ]
    assert report['orders'] == 3
    payments = {(p['channel'], p['payment_method']): p for p in report['payments']}
    # Замовлення з бота в звіт каналів не потрапляють.
    assert set(payments) == {('miniapp', 'card'), ('miniapp', 'cod'), ('site', 'cod')}
    assert payments[('miniapp', 'card')] == {'channel': 'miniapp', 'payment_method': 'card', 'label': 'Переказ на картку',
                                             'orders': 2, 'completed': 1, 'cancelled': 1, 'in_progress': 0, 'completion': 50.0}
    assert payments[('miniapp', 'cod')]['completion'] == 100.0
    assert payments[('site', 'cod')]['in_progress'] == 1 and payments[('site', 'cod')]['completion'] is None
    site = (await env.get('/api/storefront/funnel?days=7', headers=staff)).json()
    assert site['channel'] == 'site' and site['steps'][0]['visits'] == 1 and site['field_errors'] == [] and site['orders'] == 1
    assert (await env.get('/api/storefront/funnel?channel=ios', headers=staff)).status_code == 422


@pytest.mark.asyncio
async def test_page_html_before_javascript_lists_products_for_crawlers(env):
    from shop.services import seo
    category = await seo.body_for(env.repo, '/catalog/1-ridyny')
    assert '<h1>Рідини</h1>' in category and 'Сольові рідини для подів.' in category
    assert 'href="/product/1-ridyna-manho"' in category and '(немає в наявності)' in category
    assert 'href="/catalog/1-ridyny/1-solovi"' in category and 'Знятий' not in category
    product = await seo.body_for(env.repo, '/product/1')
    assert '<h1>Рідина Манго</h1>' in product and '301 грн' in product and '>В наявності<' in product
    assert 'href="/catalog/1-ridyny"' in product
    # Крихти в HTML — ті самі рівні, що в BreadcrumbList.
    assert 'href="/catalog/1-ridyny/1-solovi"' in product
    catalog = await seo.body_for(env.repo, '/catalog')
    assert 'href="/catalog/1-ridyny"' in catalog and 'href="/product/2-kartrydzh"' in catalog
    for path in ('/cart', '/profile/orders', '/product/5', '/product/999', '/catalog?page=2', '/no-such-page'):
        assert await seo.body_for(env.repo, path) == ''
    answer = await env.get('/api/public/seo/body', headers={'X-Site-Path': '/product/2'})
    assert answer.status_code == 200 and '<h1>Картридж</h1>' in answer.text and answer.headers['x-robots-tag'] == 'noindex'


def test_site_shell_and_nginx_insert_page_html_and_limit_funnel():
    from tests_pytest.test_website import _deploy_module
    config, _ = _deploy_module("domain_config")
    site = config.render("__SITE_SERVERS__", "elfar.pp.ua", [], "shop.example.com", edge_conf="/nonexistent")
    html = (ROOT / 'website' / 'index.html').read_text()
    assert '<div id="root"><!--# include virtual="/__seo_body" --></div>' in html
    assert 'location = /__seo_body' in site and 'proxy_pass $api_backend/api/public/seo/body;' in site
    funnel = site[site.index('location = /api/public/funnel'):][:400]
    assert 'client_max_body_size 1k;' in funnel and 'limit_req zone=storefront_log' in funnel


@pytest.mark.asyncio
async def test_preferred_payment_follows_closed_orders_and_defaults_to_cod(env):
    """Типовий спосіб оплати Mini App — за даними, без даних — накладений платіж."""
    growth.reset_payment_cache()
    now = datetime.now(timezone.utc)
    assert await growth.preferred_payment(env.session, 'miniapp', now=now) == 'cod'

    def add(start, count, method, status, channel='telegram_miniapp', days=1):
        for i in range(count):
            row = order(start + i, 3, [1], status=status, days=days)
            row.payment_method, row.attribution = method, {'channel': channel}
            env.session.add(row)
    # Картка доходить до продажу частіше, але закритих замовлень замало — висновку ще немає.
    add(100, 19, 'card', m.OrderStatus.DONE)
    add(200, 20, 'cod', m.OrderStatus.DONE)
    add(300, 10, 'cod', m.OrderStatus.CANCELLED)
    await env.session.commit()
    assert await growth.preferred_payment(env.session, 'miniapp', now=now) == 'cod'
    # Ще одне закрите — порівняння можливе, і картка (100%) краща за накладений (≈67%).
    add(400, 1, 'card', m.OrderStatus.SHIPPED)
    # Замовлення в роботі, інших каналів і старші за 90 днів не враховуються.
    add(500, 30, 'card', m.OrderStatus.NEW)
    add(600, 30, 'cod', m.OrderStatus.DONE, channel='elfar_website')
    add(700, 30, 'cod', m.OrderStatus.DONE, days=120)
    await env.session.commit()
    assert await growth.preferred_payment(env.session, 'miniapp', now=now) == 'card'
    assert await growth.preferred_payment(env.session, 'site', now=now) == 'cod'


@pytest.mark.asyncio
async def test_admin_reviews_sort_by_rating_and_date(env, staff):
    env.session.add_all([
        m.ProductReview(id=101, product_id=1, order_id=10, rating=4, status='approved', created_at=NOW - timedelta(days=3)),
        m.ProductReview(id=102, product_id=2, order_id=11, rating=1, status='approved', created_at=NOW - timedelta(days=1)),
        m.ProductReview(id=103, product_id=3, order_id=12, rating=5, status='approved', created_at=NOW - timedelta(days=2)),
    ])
    await env.session.commit()

    async def order(sort):
        response = await env.get('/api/storefront/reviews', params={'status': 'approved', 'sort': sort}, headers=staff)
        assert response.status_code == 200, response.text
        return [row['id'] for row in response.json()['items']]
    assert await order('') == [102, 103, 101]
    assert await order('created-asc') == [101, 103, 102]
    assert await order('rating-asc') == [102, 101, 103]
    assert await order('rating-desc') == [103, 101, 102]
    assert (await env.get('/api/storefront/reviews', params={'sort': 'rating'}, headers=staff)).status_code == 422
