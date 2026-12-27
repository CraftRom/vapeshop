"""Кошик, оформлення й кабінет публічного сайту ELFAR (механіка ACCORD).

Сайт працює без Telegram: гість отримує звичайний users-запис із
від'ємним tg_id, тож знижки, резерв залишків, CRM і панель обробляють
його замовлення тим самим shop_service, що й Mini App. Google-вхід
закріплює історію за людиною; Telegram-історію можна приєднати кодом із
Mini App або підписаним initData.

Захист: httpOnly-cookie сесії + double-submit CSRF і перевірка Origin на
кожному POST; ціни, знижки й наявність рахує лише сервер (quote_token).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlsplit

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select, update

from api.routers.shop import CheckoutIn, _orders_payload, order_summary, validate_destination
from api.webapp_auth import InitDataError, parse_any_init_data
from shop import models as m
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services import delivery_estimate
from shop.services import novaposhta as np
from shop.services import shop_service as svc
from shop.services.attribution import clean_attribution
from shop.services.shop_settings import get_shop_settings
from shop.services.website_identity import _owned_user_ids, attach_guest_identity

log = logging.getLogger(__name__)
router = APIRouter()
SESSION_NAME = "elfar_session"
CSRF_NAME = "elfar_csrf"
SESSION_DAYS = 30
_GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
_google_jwks = None
_google_jwks_until = 0.0
_google_refresh_after = 0.0
_google_keys_lock = asyncio.Lock()


def _money(value) -> str:
    """Гроші рядком з копійками: float у JSON губить точність."""
    return f"{(value or 0):.2f}"


def _now():
    return datetime.now(timezone.utc)


def _hash(raw: str):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _secure(request: Request):
    # X-Forwarded-Proto довіряємо лише від власного nginx: інакше клієнт
    # підробив би схему й зняв Secure із cookie.
    from api.request_log import trusted_proxy
    if trusted_proxy(request):
        return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    return request.url.scheme == "https"


def _session_cookie(request: Request):
    return "__Host-elfar_session" if _secure(request) else SESSION_NAME


def _csrf_cookie(request: Request):
    return "__Host-elfar_csrf" if _secure(request) else CSRF_NAME


def _website_origin(request: Request):
    return f"{'https' if _secure(request) else 'http'}://{request.headers.get('host', '')}"


def _site_host() -> str:
    """Хост сайту з .env (SITE_DOMAIN або ELFAR_SITE_URL); порожньо — не обмежуємо."""
    import os
    domain = os.getenv("SITE_DOMAIN", "").strip().lower().rstrip(".")
    if domain:
        return domain
    url = os.getenv("ELFAR_SITE_URL", "").strip()
    return (urlsplit(url if "://" in url else "https://" + url).hostname or "") if url else ""


def _local(request: Request) -> bool:
    return urlsplit(_website_origin(request)).hostname in {"localhost", "127.0.0.1"}


def _require_csrf(request: Request):
    # Origin і double-submit cookie обидва обовʼязкові, навіть для гостя.
    origin = request.headers.get("origin", "").rstrip("/")
    if not origin or not hmac.compare_digest(origin, _website_origin(request)):
        raise HTTPException(403, "Запит із непідтвердженого сайту")
    # Кабінет і оформлення працюють лише на домені сайту: головний домен
    # магазину, промо-домени й ACCORD не можуть стати «другим сайтом».
    site = _site_host()
    if site and not _local(request) and urlsplit(origin).hostname != site:
        raise HTTPException(403, "Сайт працює лише на своєму домені")
    cookie = request.cookies.get(_csrf_cookie(request), "")
    header = request.headers.get("x-csrf-token", "")
    if not cookie or not header or len(cookie) != 48 or not hmac.compare_digest(cookie, header):
        raise HTTPException(403, "Оновіть сторінку та повторіть дію")


def _set_csrf(request: Request, response: Response):
    existing = request.cookies.get(_csrf_cookie(request), "")
    token = existing if len(existing) == 48 and all(c in "0123456789abcdef" for c in existing) else secrets.token_hex(24)
    response.set_cookie(_csrf_cookie(request), token, path="/", max_age=SESSION_DAYS * 86400,
                        samesite="strict", secure=_secure(request), httponly=False)
    return token


async def _account(request: Request, repo: Repository):
    raw = request.cookies.get(_session_cookie(request), "")
    if not (32 <= len(raw) <= 128):
        return None
    entry = await repo.s.scalar(select(m.WebsiteSession).where(
        m.WebsiteSession.token_hash == _hash(raw), m.WebsiteSession.expires_at > _now()))
    if not entry:
        return None
    account = await repo.s.get(m.WebsiteAccount, entry.account_id)
    if not account:
        return None
    user = await repo.get_user(account.user_id)
    if not user or user.is_blocked:
        raise HTTPException(403, "Профіль заблоковано. Зверніться до підтримки")
    # Блокування в Telegram діє і на сайті: інакше заблокований покупець
    # привʼязав би свій Telegram до Google-профілю й далі оформлював замовлення.
    if account.linked_telegram_user_id and account.linked_telegram_user_id != account.user_id:
        linked = await repo.get_user(account.linked_telegram_user_id)
        if linked and linked.is_blocked:
            raise HTTPException(403, "Профіль заблоковано. Зверніться до підтримки")
    return account


async def _required_account(request: Request, repo: Repository):
    account = await _account(request, repo)
    if not account:
        raise HTTPException(401, "Увійдіть у кабінет або оформіть замовлення")
    return account


async def _new_session(repo: Repository, request: Request, response: Response, account: m.WebsiteAccount):
    token = secrets.token_urlsafe(48)
    repo.s.add(m.WebsiteSession(account_id=account.id, token_hash=_hash(token),
                                expires_at=_now() + timedelta(days=SESSION_DAYS)))
    await repo.s.commit()
    response.set_cookie(_session_cookie(request), token, path="/", max_age=SESSION_DAYS * 86400,
                        samesite="lax", secure=_secure(request), httponly=True)


async def _guest_account(request: Request, response: Response, repo: Repository,
                         *, issue_session=True, reuse_existing=True):
    # Перемикання Google-акаунтів завжди створює нового покупця: увійдений
    # Google-профіль не можна перезаписати наступним входом.
    if reuse_existing:
        existing = await _account(request, repo)
        if existing:
            return existing
    # Від'ємний tg_id зарезервовано для покупців сайту: бот ніколи не прийме
    # його за справжній чат, а схема замовлень і користувачів спільна.
    for _ in range(5):
        fake_tg = -(secrets.randbits(61) + 1)
        if not await repo.get_user_by_tg(fake_tg):
            break
    else:
        raise HTTPException(503, "Не вдалося створити профіль")
    user = await repo.create_user(fake_tg, None, None, None)
    # Telegram-чату в браузерного покупця немає.
    await repo.s.execute(update(m.User).where(m.User.id == user.id).values(bot_reachable=False))
    account = m.WebsiteAccount(user_id=user.id)
    repo.s.add(account)
    await repo.s.commit()
    await repo.s.refresh(account)
    if issue_session:
        await _new_session(repo, request, response, account)
    return account


def _display(account):
    if account is None:
        return {"signed_in": False, "has_session": False}
    return {
        "signed_in": bool(account.google_sub),
        "has_session": True,
        "name": account.display_name or "",
        "email": account.email if account.google_sub else None,
        "telegram_linked": bool(account.linked_telegram_user_id),
    }


@router.get("/session")
async def session(request: Request, response: Response, repo: Repository = Depends(get_repo)):
    csrf = _set_csrf(request, response)
    account = await _account(request, repo)
    shop = await get_shop_settings(repo)
    response.headers["Cache-Control"] = "no-store"
    return {"csrf": csrf, "account": _display(account), "google_client_id": shop.site("google_client_id")}


def _google_cache_ttl(headers) -> int:
    directives = {}
    for part in headers.get("cache-control", "").lower().split(","):
        name, _, value = part.strip().partition("=")
        directives[name.strip()] = value.strip().strip('"')
    if "no-store" in directives or "no-cache" in directives:
        return 0
    try:
        age = max(0, int(headers.get("age", 0)))
        return max(0, min(1800, int(directives.get("max-age", 1800)) - age))
    except ValueError:
        return 0


async def _google_signing_key(kid: str):
    global _google_jwks, _google_jwks_until, _google_refresh_after
    async with _google_keys_lock:
        now = time.monotonic()
        if _google_jwks is not None and now < _google_jwks_until:
            if kid in _google_jwks:
                return _google_jwks[kid]
            # Невідомий kid може означати ротацію. Не перечитуємо ключі
            # для кожного непідтвердженого токена з довільним kid.
            if now < _google_refresh_after:
                raise ValueError("Unknown Google signing key")
        _google_refresh_after = now + 30
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            fetched = await client.get(_GOOGLE_CERTS_URL)
            fetched.raise_for_status()
        data = fetched.json()
        if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
            raise ValueError("Google JWKS malformed")
        keys = {k["kid"]: k for k in data["keys"] if isinstance(k, dict)
                and isinstance(k.get("kid"), str) and k["kid"] and k.get("kty") == "RSA"
                and k.get("use", "sig") == "sig" and k.get("alg", "RS256") == "RS256"}
        if not keys:
            raise ValueError("No Google signing keys")
        ttl = _google_cache_ttl(fetched.headers)
        _google_jwks = keys if ttl else None
        _google_jwks_until = time.monotonic() + ttl
        return keys[kid]


async def _google_identity(token: str, client_id: str):
    client_id = (client_id or "").strip()
    if not client_id:
        raise HTTPException(503, "Вхід через Google ще не налаштовано")
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str) or not header["kid"]:
            raise ValueError("Unsupported signing algorithm")
        match = await _google_signing_key(header["kid"])
        public_key = jwt.PyJWK.from_dict(match).key
        claims = jwt.decode(token, public_key, algorithms=["RS256"], audience=client_id,
                            issuer=["accounts.google.com", "https://accounts.google.com"],
                            options={"require": ["iss", "aud", "exp", "iat", "sub"]}, leeway=30)
        if claims.get("email_verified") is not True or not claims.get("sub") or not claims.get("email"):
            raise ValueError("Google email is not verified")
        if claims.get("azp") and claims["azp"] != client_id:
            raise ValueError("Google authorized party mismatch")
        return claims
    except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError) as exc:
        log.warning("website.google.rejected", extra={"event": "website.google.rejected",
                                                      "reason": type(exc).__name__})
        raise HTTPException(401, "Не вдалося підтвердити Google-вхід") from None


class GoogleIn(BaseModel):
    credential: str = Field(min_length=100, max_length=8192)


@router.post("/auth/google")
async def google_login(data: GoogleIn, request: Request, response: Response,
                       repo: Repository = Depends(get_repo)):
    _require_csrf(request)
    if not _secure(request) and not _local(request):
        raise HTTPException(403, "Google-вхід доступний лише через HTTPS")
    identity = await _google_identity(data.credential, (await get_shop_settings(repo)).site("google_client_id"))
    sub = str(identity["sub"])
    account = await repo.s.scalar(select(m.WebsiteAccount).where(m.WebsiteAccount.google_sub == sub))
    previous = await _account(request, repo)
    email = str(identity["email"])[:255]
    name = str(identity.get("name") or email.split("@")[0])[:255]
    if account is None:
        if previous is not None and not previous.google_sub:
            account = previous
        else:
            account = await _guest_account(request, response, repo, issue_session=False, reuse_existing=False)
        account.google_sub = sub
    elif previous is not None and previous.id != account.id and not previous.google_sub:
        await attach_guest_identity(repo, account, previous)
    account.email = email
    account.display_name = name
    # Ротуємо лише сесію цього браузера: інші пристрої лишаються увійденими.
    old_raw = request.cookies.get(_session_cookie(request), "")
    if old_raw:
        await repo.s.execute(delete(m.WebsiteSession).where(m.WebsiteSession.token_hash == _hash(old_raw)))
    await repo.s.commit()
    await _new_session(repo, request, response, account)
    return {"account": _display(account)}


@router.post("/auth/logout")
async def logout(request: Request, response: Response, repo: Repository = Depends(get_repo)):
    _require_csrf(request)
    raw = request.cookies.get(_session_cookie(request), "")
    if raw:
        await repo.s.execute(delete(m.WebsiteSession).where(m.WebsiteSession.token_hash == _hash(raw)))
        await repo.s.commit()
    response.delete_cookie(_session_cookie(request), path="/")
    return {"ok": True}


# ------------------------------------------------------------- кошик і оформлення


class CartLineIn(BaseModel):
    product_id: int = Field(gt=0)
    qty: int = Field(ge=1, le=99)


class QuoteIn(BaseModel):
    items: list[CartLineIn] = Field(min_length=1, max_length=30)
    promo_code: str | None = Field(None, max_length=64)
    use_bonus: bool = False


async def _sync_cart(repo, user_id, items):
    if len({line.product_id for line in items}) != len(items):
        raise HTTPException(422, "Один товар вказано декілька разів")
    # Сайт продає лише те, що показує: прихована на сайті група чи незаповнена
    # картка не потрапляє в замовлення навіть зі старого кошика браузера.
    found = {p.id: p for p in await repo.products_by_ids([line.product_id for line in items])}
    hidden = [line.product_id for line in items if not (found.get(line.product_id) and found[line.product_id].published_in("site"))]
    if hidden:
        raise HTTPException(409, "Деякі товари більше недоступні на сайті — оновіть кошик")
    try:
        await repo.replace_cart(user_id, [(line.product_id, line.qty) for line in items])
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/cart/check")
async def cart_check(data: QuoteIn, repo: Repository = Depends(get_repo)):
    """Актуальні ціни й залишки для кошика браузера — без профілю й запису.

    Кошик сайту живе в localStorage; ця перевірка показує зміну ціни чи
    наявності ще до оформлення (вимога специфікації кошика).
    """
    ids = [line.product_id for line in data.items]
    found = {p.id: p for p in await repo.products_by_ids(ids)}
    lines = []
    for line in data.items:
        p = found.get(line.product_id)
        sellable = bool(p and p.published_in("site") and p.price and p.price > 0)
        stock = max(int(p.stock or 0), 0) if p else 0
        lines.append({"product_id": line.product_id, "qty": line.qty,
                      "available": sellable and stock > 0, "stock": stock if sellable else 0,
                      "price": f"{p.price:.2f}" if p else None,
                      "name": p.name if p else None})
    from shop.entities import CartLine
    eligible = [CartLine(row["product_id"], row["qty"], found[row["product_id"]])
                for row in lines if row["available"] and row["stock"] >= row["qty"]]
    return {"items": lines, "shipping_offers": await svc.shipping.progress(repo, eligible)}


@router.post("/checkout/quote")
async def quote(data: QuoteIn, request: Request, response: Response, repo: Repository = Depends(get_repo)):
    _require_csrf(request)
    account = await _guest_account(request, response, repo)
    user = await repo.get_user(account.user_id)
    await _sync_cart(repo, user.id, data.items)
    try:
        q = await svc.checkout_quote(repo, user, promo_code=data.promo_code, use_bonus=data.use_bonus, channel="site")
    except svc.CheckoutQuoteError as exc:
        raise HTTPException(409, str(exc)) from exc
    result = q.payload()
    result["items"] = [{"product_id": line.product_id, "qty": line.qty, "name": line.product.name,
                        "unit_price": f"{line.product.price:.2f}",
                        "line_total": f"{line.line_total:.2f}"} for line in q.lines]
    return result


class WebsiteCheckoutIn(CheckoutIn):
    # Сайт підтверджує серверний розрахунок і повторює запит із тим самим ключем.
    checkout_key: str = Field(min_length=12, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    quote_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    terms_accepted: bool = False
    age_confirmed: bool = False


@router.get("/checkout/status")
async def checkout_status(request: Request,
                          checkout_key: str = Query(min_length=12, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
                          repo: Repository = Depends(get_repo)):
    account = await _required_account(request, repo)
    owned = await _owned_user_ids(repo, account)
    order = await repo.get_order_by_checkout_key(checkout_key)
    if order is None or order.user_id not in owned:
        return {"found": False}
    return {"found": True, "order_id": order.id, "total": _money(order.total),
            "payment_method": order.payment_method, "replayed": True}


async def _payment_details(repo, payment_method):
    if payment_method != "card":
        return {}
    shop = await get_shop_settings(repo)
    return {"card_number": shop.card_number or None, "card_holder": shop.card_holder or None}


@router.post("/checkout")
async def checkout(data: WebsiteCheckoutIn, request: Request, repo: Repository = Depends(get_repo)):
    _require_csrf(request)
    account = await _required_account(request, repo)
    user = await repo.get_user(account.user_id)
    # create_order завершує транзакцію: ORM-обʼєкт акаунта після неї вже
    # не читається без нового запиту, тож потрібне беремо заздалегідь.
    signed_in = bool(account.google_sub)
    owned_ids = await _owned_user_ids(repo, account)
    if not data.terms_accepted:
        raise HTTPException(422, "Підтвердьте згоду з умовами замовлення")
    if not data.age_confirmed:
        raise HTTPException(422, "Підтвердьте, що вам виповнилося 18 років")
    # Повтор після обриву звʼязку повертає те саме замовлення, навіть коли
    # кошик уже очищено першим успішним запитом.
    existing = await repo.get_order_by_checkout_key(data.checkout_key)
    if existing:
        if existing.user_id not in owned_ids:
            raise HTTPException(409, "Ключ замовлення вже використано")
        return {"order_id": existing.id, "total": _money(existing.total),
                "payment_method": existing.payment_method, "replayed": True,
                "shipping_promotion": getattr(existing, "shipping_promotion", None),
                **await _payment_details(repo, existing.payment_method)}
    shop_now = await get_shop_settings(repo)
    if data.delivery_method == "courier" and not shop_now.delivery_courier_enabled:
        raise HTTPException(422, "Курʼєрська доставка недоступна")
    await validate_destination(data, shop_now.novaposhta_api_key)
    cart_ids = [line.product_id for line in await repo.get_cart(user.id)]
    on_site = {p.id for p in await repo.products_by_ids(cart_ids) if p.published_in("site")}
    if any(pid not in on_site for pid in cart_ids):
        raise HTTPException(409, "Деякі товари більше недоступні на сайті — оновіть кошик")
    if not user.age_confirmed:
        await repo.confirm_age(user)
        user = await repo.get_user(user.id) or user
    attribution = clean_attribution(data.attribution.model_dump() if data.attribution else
                                    {"source": "elfar_website", "medium": "website"})
    if attribution["source"] == "unknown":
        attribution = {**attribution, "source": "elfar_website", "medium": attribution["medium"] or "website"}
    order, error = await svc.create_order(
        repo, user, contact_surname=data.contact_surname, contact_name=data.contact_name,
        contact_patronymic=data.contact_patronymic, contact_phone=data.contact_phone,
        city=data.city, address=data.address, payment_method=data.payment_method,
        delivery_method=data.delivery_method or "warehouse",
        delivery_city_ref=data.delivery_city_ref, delivery_warehouse_ref=data.delivery_warehouse_ref,
        promo_code=data.promo_code, use_bonus=data.use_bonus, comment=data.comment,
        checkout_key=data.checkout_key, expected_quote=data.quote_token,
        attribution={**attribution, "channel": m.WEBSITE_CHANNEL},
    )
    if error or order is None:
        return JSONResponse(status_code=409, content={
            "detail": error or "Не вдалося оформити замовлення", "code": "checkout_changed"})
    replayed = bool(getattr(order, "checkout_replayed", False))
    if not replayed:
        # Той самий конвеєр сповіщень, що й у Mini App: панель отримує подію
        # завжди, Telegram-група — коли бот доступний.
        try:
            from shop.services.notifications import notify_new_order
            bot = None
            try:
                from api.routers.telegram import _instances
                bot, _ = _instances()
            except Exception:
                log.warning("Telegram недоступний для сповіщення про замовлення з сайту №%s", order.id)
            await notify_new_order(bot, repo, order, user)
        except Exception:
            log.exception("Замовлення з сайту №%s збережено, сповіщення не пішло", order.id)
        log.info("website.order.created", extra={"event": "website.order.created", "orderId": order.id,
                                                 "signedIn": signed_in})
    return {"order_id": order.id, "total": _money(order.total), "payment_method": order.payment_method,
            "shipping_promotion": getattr(order, "shipping_promotion", None), "replayed": replayed, **await _payment_details(repo, order.payment_method)}


# ------------------------------------------------------------- кабінет


@router.get("/orders")
async def orders(request: Request, limit: int = Query(20, ge=1, le=60),
                 offset: int = Query(0, ge=0, le=5000), repo: Repository = Depends(get_repo)):
    account = await _required_account(request, repo)
    ids = await _owned_user_ids(repo, account)
    result = await _orders_payload(repo, ids, limit=limit + 1, offset=offset)
    return {"items": result[:limit], "has_more": len(result) > limit}


@router.get("/orders/{order_id}")
async def order_detail(order_id: int, request: Request, repo: Repository = Depends(get_repo)):
    account = await _required_account(request, repo)
    row = await repo.get_order(order_id)
    if not row or row.user_id not in await _owned_user_ids(repo, account):
        raise HTTPException(404, "Замовлення не знайдено")
    # Статус і підказки — тим самим кодом, що й список (CRM-статус, кнопки).
    summary = order_summary(row)
    return {**summary, "id": row.id,
            "items": [{"name": i.name, "qty": i.qty, "price": _money(i.price)} for i in (row.items or [])],
            # shop_service.create_order stores the complete recipient name here.
            "contact_name": row.contact_name or "",
            "contact_phone": row.contact_phone, "city": row.delivery_city, "address": row.delivery_address,
            "delivery_method": row.delivery_method, "payment_method": row.payment_method,
            "subtotal": _money(row.subtotal), "discount": _money(row.discount), "total": _money(row.total),
            "tracking_number": row.tracking_number, "created_at": row.created_at,
            **await _payment_details(repo, row.payment_method if row.status.value == "new" else "")}


@router.get("/checkout/defaults")
async def checkout_defaults(request: Request, repo: Repository = Depends(get_repo)):
    account = await _required_account(request, repo)
    ids = await _owned_user_ids(repo, account)
    row = await repo.s.scalar(select(m.Order).where(m.Order.user_id.in_(ids))
                              .order_by(m.Order.created_at.desc()).limit(1))
    if not row:
        return {"contact_name": "", "contact_phone": ""}
    return {"contact_surname": row.contact_surname or "",
            "contact_name": ((row.contact_name or "").removeprefix((row.contact_surname or "") + " ")
                             .removesuffix(" " + (row.contact_patronymic or "")) if row.contact_surname
                             else row.contact_name or ""),
            "contact_patronymic": row.contact_patronymic or "",
            "contact_phone": row.contact_phone or "",
            "city": row.delivery_city or "", "address": row.delivery_address or "",
            "delivery_method": row.delivery_method or "warehouse",
            "delivery_city_ref": row.delivery_city_ref or "",
            "delivery_warehouse_ref": row.delivery_warehouse_ref or "",
            "payment_method": row.payment_method or "cod"}


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: int, request: Request, repo: Repository = Depends(get_repo)):
    _require_csrf(request)
    account = await _required_account(request, repo)
    row = await repo.get_order(order_id)
    if not row or row.user_id not in set(await _owned_user_ids(repo, account)):
        raise HTTPException(404, "Замовлення не знайдено")
    from shop.entities import OrderStatus
    if row.status == OrderStatus.CANCELLED:
        return {"cancelled": True}
    if row.status not in {OrderStatus.NEW, OrderStatus.ACCEPTED}:
        raise HTTPException(409, "Замовлення вже в роботі. Зверніться до менеджера")
    try:
        await svc.change_order_status(repo, row, OrderStatus.CANCELLED)
    except svc.OrderStateConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    try:
        from shop.services.notifications import notify_cancelled_by_client
        await notify_cancelled_by_client(None, repo, row, await repo.get_user(row.user_id))
    except Exception:
        log.warning("Замовлення №%s скасовано без сповіщення", order_id, exc_info=True)
    return {"cancelled": True}


@router.get("/profile")
async def profile(request: Request, repo: Repository = Depends(get_repo)):
    account = await _required_account(request, repo)
    ids = await _owned_user_ids(repo, account)
    recent = await _orders_payload(repo, ids, limit=3)
    total_orders = await repo.count_filtered_orders(user_id=ids)
    return {"account": _display(account), "orders_count": total_orders, "recent_orders": recent,
            "delivery": await checkout_defaults(request, repo)}


class ProfileIn(BaseModel):
    display_name: str = Field(min_length=2, max_length=100)

    @field_validator("display_name", mode="before")
    @classmethod
    def clean_name(cls, value):
        return " ".join(value.split()) if isinstance(value, str) else value


@router.patch("/profile")
async def patch_profile(data: ProfileIn, request: Request, repo: Repository = Depends(get_repo)):
    _require_csrf(request)
    account = await _required_account(request, repo)
    if not account.google_sub:
        raise HTTPException(401, "Для редагування профілю потрібен Google-вхід")
    account.display_name = data.display_name
    await repo.s.commit()
    return {"account": _display(account)}


class TelegramCodeIn(BaseModel):
    code: str = Field(min_length=18, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")


async def _attach_telegram(repo, account, tg):
    owner = await repo.s.scalar(select(m.WebsiteAccount).where(
        m.WebsiteAccount.linked_telegram_user_id == tg.id, m.WebsiteAccount.id != account.id))
    if owner:
        raise HTTPException(409, "Цей Telegram уже привʼязаний до іншого профілю")
    account.linked_telegram_user_id = tg.id


@router.post("/profile/link-code")
async def link_telegram_code(data: TelegramCodeIn, request: Request, repo: Repository = Depends(get_repo)):
    _require_csrf(request)
    account = await _required_account(request, repo)
    if not account.google_sub:
        raise HTTPException(401, "Увійдіть через Google")
    # Одноразовість атомарна: два одночасні запити не використають один код.
    row = await repo.s.scalar(select(m.WebsiteTelegramLink).where(
        m.WebsiteTelegramLink.code_hash == _hash(data.code),
        m.WebsiteTelegramLink.expires_at > _now()).with_for_update())
    if not row:
        raise HTTPException(422, "Код недійсний або вже використаний")
    tg = await repo.s.get(m.User, row.tg_user_id)
    if not tg or tg.tg_id <= 0:
        raise HTTPException(422, "Telegram-профіль не знайдено")
    await _attach_telegram(repo, account, tg)
    await repo.s.delete(row)
    await repo.s.commit()
    return {"telegram_linked": True, "note": "Історію покупок із Telegram підключено"}


class TelegramLinkIn(BaseModel):
    init_data: str = Field(min_length=20, max_length=8192)


@router.post("/profile/link-telegram")
async def link_telegram(data: TelegramLinkIn, request: Request, repo: Repository = Depends(get_repo)):
    """Сайт, відкритий усередині Telegram: підпис initData доводить профіль."""
    _require_csrf(request)
    account = await _required_account(request, repo)
    if not account.google_sub:
        raise HTTPException(401, "Увійдіть через Google")
    try:
        info, _profile = parse_any_init_data(data.init_data)
        tg_id = int((info.get("user") or {}).get("id") or 0)
    except (InitDataError, ValueError, TypeError):
        raise HTTPException(401, "Недійсне Telegram-підтвердження") from None
    if tg_id <= 0:
        raise HTTPException(401, "Недійсне Telegram-підтвердження")
    tg = await repo.get_user_by_tg(tg_id)
    if tg is None:
        raise HTTPException(404, "Покупок у цьому Telegram-профілі ще немає")
    await _attach_telegram(repo, account, tg)
    await repo.s.commit()
    return {"telegram_linked": True}


# ------------------------------------------------- повідомити про надходження


class StockAlertIn(BaseModel):
    product_id: int = Field(gt=0)
    phone: str | None = Field(None, max_length=32)


@router.get("/stock-alerts")
async def my_stock_alerts(request: Request, repo: Repository = Depends(get_repo)):
    """Товари, на які покупець чекає (щоб кнопка показувала «Ви в списку»)."""
    from shop.services import stock_alerts
    account = await _account(request, repo)
    if not account:
        return {"product_ids": [], "telegram": False}
    ids = await _owned_user_ids(repo, account)
    return {"product_ids": await stock_alerts.pending_for(repo.s, ids),
            "telegram": await stock_alerts._telegram_chat(repo.s, account.user_id) is not None}


@router.post("/stock-alerts")
async def create_stock_alert(data: StockAlertIn, request: Request, response: Response,
                             repo: Repository = Depends(get_repo)):
    from api.routers.site import site_product
    from shop.services import stock_alerts
    _require_csrf(request)
    product = await site_product(repo, data.product_id)
    if not product:
        raise HTTPException(404, "Товар не знайдено")
    account = await _guest_account(request, response, repo)
    telegram = await stock_alerts._telegram_chat(repo.s, account.user_id) is not None
    try:
        return await stock_alerts.subscribe(repo.s, product=product, user_id=account.user_id,
                                            phone=data.phone, telegram=telegram)
    except stock_alerts.StockAlertError as exc:
        raise HTTPException(422, str(exc)) from None


@router.delete("/stock-alerts/{product_id}")
async def cancel_stock_alert(product_id: int, request: Request, repo: Repository = Depends(get_repo)):
    from shop.services import stock_alerts
    _require_csrf(request)
    account = await _account(request, repo)
    if not account:
        return {"removed": 0}
    return {"removed": await stock_alerts.cancel(repo.s, product_id=product_id,
                                                 user_ids=await _owned_user_ids(repo, account))}


# ------------------------------------------------------------- доставка


@router.get("/delivery/cities")
async def delivery_cities(q: str = Query("", max_length=80), page: int = Query(1, ge=1, le=1000),
                          repo: Repository = Depends(get_repo)):
    """Той самий довідник Нової пошти, що й у Mini App.

    Збій або ключ не підключено — ``manual: True``: сайт пропонує ручне
    введення, оформлення не блокується.
    """
    shop = await get_shop_settings(repo)
    if not shop.novaposhta_api_key or len(q.strip()) < 2:
        return {"items": [], "manual": not shop.novaposhta_api_key, "page": page, "has_more": False}
    try:
        result = await np.search_settlements(shop.novaposhta_api_key, q, page=page, return_meta=True)
    except np.NovaPoshtaError:
        return {"items": [], "manual": True, "page": page, "has_more": False}
    return {"items": [{"ref": x.ref, "settlement_ref": x.settlement_ref, "label": x.label,
                       "name": x.name, "warehouses": x.warehouses} for x in result["items"]],
            "manual": False, "page": page, "has_more": result["has_more"]}


@router.get("/delivery/warehouses")
async def delivery_warehouses(city_ref: str = Query("", max_length=64), settlement_ref: str = Query("", max_length=64),
                              q: str = Query("", max_length=80), page: int = Query(1, ge=1, le=1000),
                              repo: Repository = Depends(get_repo)):
    shop = await get_shop_settings(repo)
    if not shop.novaposhta_api_key:
        return {"items": [], "manual": True, "page": page, "has_more": False}
    try:
        result = await np.warehouses(shop.novaposhta_api_key, city_ref, settlement_ref, q,
                                     page=page, return_meta=True)
    except np.NovaPoshtaError:
        return {"items": [], "manual": True, "page": page, "has_more": False}
    return {"items": [{"ref": x.ref, "label": x.label, "number": x.number, "short": x.short,
                       "is_postomat": x.is_postomat, "city_ref": x.city_ref} for x in result["items"]],
            "manual": False, "page": page, "has_more": result["has_more"]}


class DeliveryPriceIn(BaseModel):
    items: list[CartLineIn] = Field(min_length=1, max_length=30)
    city_ref: str = Field("", max_length=64)
    settlement_ref: str = Field("", max_length=64)
    method: str = Field("warehouse", pattern=r"^(warehouse|courier)$")
    payment_method: str = Field("card", pattern=r"^(card|cod)$")


@router.post("/delivery/price")
async def delivery_price(data: DeliveryPriceIn, repo: Repository = Depends(get_repo)):
    """Той самий попередній розрахунок доставки, що й у Mini App.

    Кошик сайту живе в браузері, тож сума береться з цін каталогу для
    товарів, які сайт справді продає, а не з запиту. Профіль і запис не
    потрібні: це довідка, як ``/cart/check``. Повторні запити з тими самими
    параметрами віддає кеш розрахунку Нової пошти.
    """
    shop = await get_shop_settings(repo)
    found = {p.id: p for p in await repo.products_by_ids([line.product_id for line in data.items])}
    subtotal = Decimal(0)
    quantity = 0
    for line in data.items:
        p = found.get(line.product_id)
        if not (p and p.published_in("site") and p.price and p.price > 0):
            continue
        subtotal += Decimal(p.price) * line.qty
        quantity += line.qty
    return await delivery_estimate.estimate(shop, subtotal, quantity, city_ref=data.city_ref,
                                            settlement_ref=data.settlement_ref, method=data.method,
                                            payment_method=data.payment_method)
