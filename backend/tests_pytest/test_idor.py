"""Чужі замовлення (IDOR): покупець не бачить і не змінює замовлень іншого.

Перевіряється кожна дія над замовленням за його номером: на сайті (сесія
кабінету) і в Mini App (initData Telegram). Чуже замовлення має відповідати
так само, як неіснуюче, — інакше перебором номерів можна дізнатися, які
замовлення є, — і нічого не змінювати.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlencode

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.routers import shop as shop_router
from api.routers import storefront, website_shop
from shop import models as m
from shop.config import settings
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository

ORIGIN = "http://test"
TOKEN = "123456:" + "i" * 35
NOW = datetime.now(timezone.utc)
MISSING = 999_999

# user 1 — власник сайту (акаунт 1) і Mini App (tg 101); user 2 — сторонній.
OWNER_TG, OTHER_TG = 101, 202
WEB_ORDER, TG_ORDER = 10, 11


def order(id, user_id, status=m.OrderStatus.NEW):
    return m.Order(id=id, user_id=user_id, status=status, total=Decimal("300"),
                   contact_name="Шевченко Тарас", contact_surname="Шевченко", contact_phone="0671234567",
                   delivery_city="Київ", delivery_address="Відділення 1", created_at=NOW,
                   items=[m.OrderItem(product_id=1, name="Рідина", price=Decimal("300"), qty=1)])


@pytest_asyncio.fixture
async def env(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", TOKEN)
    monkeypatch.setattr(settings, "jwt_secret", "idor-test-secret-" * 4)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([
            m.User(id=1, tg_id=OWNER_TG, referral_code="O1", age_confirmed=True),
            m.User(id=2, tg_id=OTHER_TG, referral_code="X2", age_confirmed=True),
            m.WebsiteAccount(id=1, user_id=1), m.WebsiteAccount(id=2, user_id=2),
            m.Category(id=1, name="Рідини"),
            m.Product(id=1, sku="P1", name="Рідина", name_lower="рідина", category_id=1,
                      price=Decimal("300"), stock=5),
            order(WEB_ORDER, 1), order(TG_ORDER, 1),
        ])
        await session.flush()
        session.add(m.OrderMessage(order_id=TG_ORDER, user_id=1, direction="out", author="Олена",
                                   text="Реквізити для оплати", file_id="FILE", file_kind="photo"))
        await session.commit()
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(shop_router.router, prefix="/api/shop")
        app.include_router(website_shop.router, prefix="/api/web")
        app.include_router(storefront.web, prefix="/api/web")
        app.dependency_overrides[get_repo] = lambda: repo
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
            http.session = session
            yield http
    await engine.dispose()


def init_data(tg_id):
    fields = {"user": json.dumps({"id": tg_id, "first_name": "К"}), "auth_date": str(int(time.time()))}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return {"X-Telegram-Init-Data": urlencode(fields)}


async def sign_in(http, account_id):
    token = secrets.token_urlsafe(48)
    http.session.add(m.WebsiteSession(account_id=account_id, token_hash=website_shop._hash(token),
                                      expires_at=NOW + timedelta(days=1)))
    await http.session.commit()
    http.cookies.set(website_shop.SESSION_NAME, token)
    csrf = (await http.get("/api/web/session")).json()["csrf"]
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf}


async def snapshot(session):
    session.expire_all()
    orders = {o.id: o.status for o in (await session.scalars(select(m.Order))).all()}
    messages = await session.scalar(select(func.count(m.OrderMessage.id)))
    unread = await session.scalar(select(func.count(m.OrderMessage.id)).where(m.OrderMessage.is_read.is_(False)))
    return orders, messages, unread


async def same_as_missing(http, method, template, order_id, **kwargs):
    """Відповідь на чуже замовлення = відповідь на неіснуюче, і це не 2xx."""
    foreign = await http.request(method, template.format(order_id), **kwargs)
    missing = await http.request(method, template.format(MISSING), **kwargs)
    assert foreign.status_code == missing.status_code, (template, foreign.status_code, missing.status_code)
    assert foreign.status_code in (403, 404), (template, foreign.status_code, foreign.text[:200])
    assert foreign.json() == missing.json(), (template, foreign.text[:200])
    return foreign


MINIAPP_ACTIONS = [
    ("GET", "/api/shop/orders/{}/chat", {}),
    ("POST", "/api/shop/orders/{}/chat/read", {"json": {"message_ids": [1]}}),
    ("GET", "/api/shop/orders/{}/chat/access", {}),
    ("GET", "/api/shop/orders/{}/chat/1/file", {}),
    ("POST", "/api/shop/orders/{}/chat", {"json": {"text": "Скасуйте, будь ласка"}}),
    ("POST", "/api/shop/orders/{}/chat/photo", {"files": {"file": ("a.jpg", b"\xff\xd8\xff" + b"0" * 64, "image/jpeg")}}),
    ("POST", "/api/shop/orders/{}/chat/media", {"files": {"file": ("a.jpg", b"\xff\xd8\xff" + b"0" * 64, "image/jpeg")}}),
    ("POST", "/api/shop/orders/{}/cancel", {}),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("method, template, kwargs", MINIAPP_ACTIONS, ids=[f"{a} {b}" for a, b, _ in MINIAPP_ACTIONS])
async def test_miniapp_foreign_order_is_indistinguishable_and_untouched(env, method, template, kwargs):
    before = await snapshot(env.session)
    await same_as_missing(env, method, template, TG_ORDER, headers=init_data(OTHER_TG), **kwargs)
    assert await snapshot(env.session) == before


@pytest.mark.asyncio
async def test_miniapp_owner_still_has_access(env):
    # Контроль: ті самі запити від власника працюють, тож 404 вище — це саме перевірка власника.
    own = await env.get(f"/api/shop/orders/{TG_ORDER}/chat", headers=init_data(OWNER_TG))
    assert own.status_code == 200 and own.json()[0]["text"] == "Реквізити для оплати"
    listed = await env.get("/api/shop/orders", headers=init_data(OTHER_TG))
    assert listed.status_code == 200 and listed.json() == []


@pytest.mark.asyncio
async def test_web_foreign_order_is_indistinguishable_and_untouched(env):
    headers = await sign_in(env, 2)
    before = await snapshot(env.session)
    detail = await same_as_missing(env, "GET", "/api/web/orders/{}", WEB_ORDER)
    assert "0671234567" not in detail.text and "Шевченко" not in detail.text
    await same_as_missing(env, "POST", "/api/web/orders/{}/cancel", WEB_ORDER, headers=headers)
    assert await snapshot(env.session) == before
    listed = (await env.get("/api/web/orders")).json()
    ids = [o["id"] for o in (listed["items"] if isinstance(listed, dict) else listed)]
    assert WEB_ORDER not in ids and TG_ORDER not in ids
    defaults = (await env.get("/api/web/checkout/defaults")).json()
    assert defaults.get("contact_phone", "") == "", "дані чужого замовлення не підставляються в оформлення"


@pytest.mark.asyncio
async def test_web_owner_still_has_access(env):
    await sign_in(env, 1)
    own = await env.get(f"/api/web/orders/{WEB_ORDER}")
    assert own.status_code == 200 and own.json()["contact_phone"] == "0671234567"


@pytest.mark.asyncio
async def test_web_review_for_foreign_order_is_refused(env):
    headers = await sign_in(env, 2)
    response = await env.post("/api/web/reviews", headers=headers,
                              json={"order_id": WEB_ORDER, "product_id": 1, "rating": 1, "text": "Погано"})
    assert response.status_code in (403, 404, 409, 422), response.text[:200]
    env.session.expire_all()
    assert await env.session.scalar(select(func.count(m.ProductReview.id))) == 0
