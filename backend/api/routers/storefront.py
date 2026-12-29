"""Сайт: «з цим купують», відгуки покупців і воронка продажів.

public — без входу (/api/public), web — кабінет покупця (/api/web, cookie +
CSRF), admin — модерація відгуків (команда) і звіт воронки (адміністратори) в панелі.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from api.auth import Principal, require_admin, require_staff
from shop import models as m
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services import storefront_growth as growth

log = logging.getLogger(__name__)
public = APIRouter()
web = APIRouter()
# Відгуки модерує будь-хто з команди (це робота з покупцями); воронку бачать адміністратори.
admin = APIRouter(dependencies=[Depends(require_staff)])

RELATED_CACHE = "public, max-age=300"
REVIEWS_CACHE = "public, max-age=120"


def _ids(raw: str, limit=20) -> list[int]:
    out = []
    for part in (raw or "").split(",")[:limit]:
        part = part.strip()
        if part.isdigit() and 0 < int(part) < 10**10:
            out.append(int(part))
    return out


@public.get("/related")
async def related(response: Response, ids: str = Query("", max_length=240),
                  repo: Repository = Depends(get_repo)):
    """«З цим купують» для товару чи кошика: id у порядку популярності пари."""
    wanted = _ids(ids)
    if not wanted:
        raise HTTPException(422, "Вкажіть товари")
    result = [p.id for p in await growth.together_products(repo, wanted)]
    response.headers["Cache-Control"] = RELATED_CACHE
    return {"together": result}


@public.get("/products/{product_id}/reviews")
async def product_reviews(product_id: int, response: Response, offset: int = Query(0, ge=0, le=5000),
                          limit: int = Query(10, ge=1, le=30), repo: Repository = Depends(get_repo)):
    from api.routers.site import site_product
    if not await site_product(repo, product_id):
        raise HTTPException(404, "Товар не знайдено")
    rows = await growth.approved_reviews(repo.s, product_id, offset=offset, limit=limit + 1)
    response.headers["Cache-Control"] = REVIEWS_CACHE
    return {**await growth.rating_summary(repo.s, product_id),
            "items": [growth.public_review(r) for r in rows[:limit]], "has_more": len(rows) > limit}


class FunnelIn(BaseModel):
    step: str = Field(max_length=16)
    visitor: str = Field(max_length=64)
    source: str = Field("", max_length=40)
    # site — сайт, miniapp — Mini App у Telegram. Старі клієнти сайту поля не шлють.
    channel: str = Field("site", max_length=8)
    # Для field_error — назва поля зі списку growth.CHECKOUT_FIELDS, без вмісту.
    field: str = Field("", max_length=24)


@public.post("/funnel", status_code=204)
async def funnel(data: FunnelIn, repo: Repository = Depends(get_repo)):
    """Анонімний крок воронки: без cookies, IP і даних покупця."""
    known = data.step in growth.FUNNEL_STEPS or (data.step == growth.FIELD_ERROR and data.field in growth.CHECKOUT_FIELDS)
    if not known or data.channel not in growth.FUNNEL_CHANNELS:
        raise HTTPException(422, "Невідомий крок")
    await growth.record_step(repo.s, data.step, data.visitor, data.source, channel=data.channel, field=data.field)
    return Response(status_code=204)


# ------------------------------------------------------------------ кабінет


async def _owned(request: Request, repo: Repository):
    from api.routers.website_shop import _required_account
    from shop.services.website_identity import _owned_user_ids
    account = await _required_account(request, repo)
    return await _owned_user_ids(repo, account)


@web.get("/reviews/pending")
async def reviews_pending(request: Request, repo: Repository = Depends(get_repo)):
    """Товари з отриманих замовлень, про які покупець ще не написав."""
    return {"items": await growth.pending_for(repo.s, await _owned(request, repo))}


@web.get("/reviews")
async def my_reviews(request: Request, repo: Repository = Depends(get_repo)):
    ids = await _owned(request, repo)
    rows = (await repo.s.execute(
        select(m.ProductReview, m.Product.name).join(m.Product, m.Product.id == m.ProductReview.product_id)
        .where(m.ProductReview.user_id.in_(list(ids)))
        .order_by(m.ProductReview.created_at.desc()).limit(50))).all()
    return {"items": [{**growth.public_review(r), "product_id": r.product_id, "product_name": name,
                       "status": r.status} for r, name in rows]}


class ReviewIn(BaseModel):
    order_id: int = Field(gt=0)
    product_id: int = Field(gt=0)
    rating: int = Field(ge=1, le=5)
    text: str = Field("", max_length=growth.REVIEW_TEXT_LIMIT)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value):
        value = " ".join(line.strip() for line in (value or "").replace("\r", "").split("\n")).strip()
        if 0 < len(value) < 10:
            raise ValueError("Напишіть хоча б кілька слів або залиште лише оцінку")
        return value


@web.post("/reviews", status_code=201)
async def create_review(data: ReviewIn, request: Request, repo: Repository = Depends(get_repo)):
    from api.routers.website_shop import _require_csrf
    _require_csrf(request)
    return await _save_review(repo, await _owned(request, repo), data)


async def _save_review(repo: Repository, user_ids, data: ReviewIn) -> dict:
    row, error = await growth.create_review(repo.s, user_ids, order_id=data.order_id,
                                            product_id=data.product_id, rating=data.rating, text=data.text)
    if row is None:
        raise HTTPException(409 if "вже" in error else 404 if "не знайдено" in error else 422, error)
    try:
        from shop.services.panel_notifications import safe_publish
        await safe_publish(repo, "review.created", f"Новий відгук: {'★' * row.rating}",
                           row.text or "Без тексту", href="/reviews", entity_id=row.id)
    except Exception:
        log.warning("Відгук №%s збережено без сповіщення панелі", row.id, exc_info=True)
    log.info("website.review.created", extra={"event": "website.review.created", "reviewId": row.id})
    return {"id": row.id, "status": row.status}


# Посилання із запрошення в Telegram (shop/services/review_invites.py): ключ замість входу.
# Він іде в тілі запиту, щоб не лишатися в журналах, і діє лише для свого замовлення.
InviteToken = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{20,64}$")]


class InviteIn(BaseModel):
    token: InviteToken


class InviteReviewIn(ReviewIn):
    token: InviteToken


def _site_request(request: Request) -> None:
    """Перевірка CSRF залежністю: чужий запит відхиляється ще до розбору тіла."""
    from api.routers.website_shop import _require_csrf
    _require_csrf(request)


async def _invited_order(repo: Repository, token: str):
    from shop.services.review_invites import order_for
    order = await order_for(repo.s, token)
    if order is None:
        raise HTTPException(404, "Посилання недійсне або застаріло")
    return order


@web.post("/review-invites", dependencies=[Depends(_site_request)])
async def open_review_invite(data: InviteIn, repo: Repository = Depends(get_repo)):
    order = await _invited_order(repo, data.token)
    return {"items": await growth.pending_for(repo.s, [order.user_id], order_id=order.id)}


@web.post("/review-invites/reviews", status_code=201, dependencies=[Depends(_site_request)])
async def create_invited_review(data: InviteReviewIn, repo: Repository = Depends(get_repo)):
    order = await _invited_order(repo, data.token)
    if data.order_id != order.id:
        raise HTTPException(404, "Замовлення не знайдено")
    return await _save_review(repo, [order.user_id], data)


# ------------------------------------------------------------------ панель


def _admin_review(r, product_name, order) -> dict:
    return {**growth.public_review(r), "product_id": r.product_id, "product_name": product_name,
            "order_id": r.order_id, "status": r.status, "moderated_at": r.moderated_at,
            "moderated_by": r.moderated_by, "contact_phone": order.contact_phone if order else None}


# Порядок відгуків у модерації; «спершу низькі оцінки» — щоб швидше реагувати на проблеми.
REVIEW_SORTS = {
    "": (m.ProductReview.created_at.desc(), m.ProductReview.id.desc()),
    "created-asc": (m.ProductReview.created_at.asc(), m.ProductReview.id.asc()),
    "rating-asc": (m.ProductReview.rating.asc(), m.ProductReview.created_at.desc(), m.ProductReview.id.desc()),
    "rating-desc": (m.ProductReview.rating.desc(), m.ProductReview.created_at.desc(), m.ProductReview.id.desc()),
}


@admin.get("/reviews")
async def admin_reviews(status: str = Query("pending"), offset: int = Query(0, ge=0, le=100000),
                        limit: int = Query(25, ge=1, le=100),
                        sort: Literal["", "created-asc", "rating-asc", "rating-desc"] = "",
                        repo: Repository = Depends(get_repo)):
    if status not in (*growth.REVIEW_STATUSES, "all"):
        raise HTTPException(422, "Невідомий статус")
    clause = [] if status == "all" else [m.ProductReview.status == status]
    total = await repo.s.scalar(select(func.count(m.ProductReview.id)).where(*clause))
    rows = (await repo.s.execute(
        select(m.ProductReview, m.Product.name, m.Order)
        .join(m.Product, m.Product.id == m.ProductReview.product_id)
        .join(m.Order, m.Order.id == m.ProductReview.order_id)
        .where(*clause).order_by(*REVIEW_SORTS.get(sort, REVIEW_SORTS[""]))
        .offset(offset).limit(limit))).all()
    counts = dict((await repo.s.execute(
        select(m.ProductReview.status, func.count(m.ProductReview.id)).group_by(m.ProductReview.status))).all())
    return {"total": int(total or 0), "counts": {s: int(counts.get(s, 0)) for s in growth.REVIEW_STATUSES},
            "items": [_admin_review(r, name, order) for r, name, order in rows]}


class ModerateIn(BaseModel):
    status: str | None = None
    reply: str | None = Field(None, max_length=growth.REVIEW_REPLY_LIMIT)


@admin.patch("/reviews/{review_id}")
async def moderate_review(review_id: int, data: ModerateIn, who: Principal = Depends(require_staff),
                          repo: Repository = Depends(get_repo)):
    row = await repo.s.get(m.ProductReview, review_id)
    if not row:
        raise HTTPException(404, "Відгук не знайдено")
    if data.status is not None:
        if data.status not in growth.REVIEW_STATUSES:
            raise HTTPException(422, "Невідомий статус")
        row.status = data.status
    if data.reply is not None:
        row.reply = data.reply.strip()
    row.moderated_at = datetime.now(timezone.utc)
    row.moderated_by = (getattr(who, "login", "") or "")[:64]
    await repo.s.commit()
    try:
        from shop.services import seo
        seo.invalidate()
    except Exception:
        pass
    order = await repo.s.get(m.Order, row.order_id)
    product = await repo.s.get(m.Product, row.product_id)
    return _admin_review(row, product.name if product else "", order)


@admin.delete("/reviews/{review_id}", status_code=204)
async def delete_review(review_id: int, repo: Repository = Depends(get_repo)):
    row = await repo.s.get(m.ProductReview, review_id)
    if row:
        await repo.s.delete(row)
        await repo.s.commit()
    return Response(status_code=204)


@admin.get("/health")
async def storefront_health(repo: Repository = Depends(get_repo)):
    """Здоров'я вітрини: каталог, помилки JS, замовлення, трафік, оформлення (лише читання)."""
    from shop.services import storefront_health as health
    return await health.report(repo)


@admin.get("/funnel", dependencies=[Depends(require_admin)])
async def funnel_report(days: int = Query(30, ge=1, le=366), channel: str = Query("site", pattern="^(site|miniapp)$"),
                        repo: Repository = Depends(get_repo)):
    until = datetime.now(timezone.utc).date()
    report = await growth.funnel_report(repo.s, until - timedelta(days=days - 1), until, channel)
    # Справжні замовлення каналу за той самий період — звірка з кроком «purchase».
    since = datetime.combine(until - timedelta(days=days - 1), datetime.min.time(), tzinfo=timezone.utc)
    raw_channel = next(raw for raw, name in growth.ORDER_CHANNELS.items() if name == channel)
    orders = await repo.s.scalar(
        select(func.count(m.Order.id)).where(
            m.Order.created_at >= since, m.Order.attribution["channel"].as_string() == raw_channel))
    payments = await growth.payment_report(repo.s, since, datetime.now(timezone.utc) + timedelta(minutes=1))
    return {**report, "orders": int(orders or 0), "payments": payments}
