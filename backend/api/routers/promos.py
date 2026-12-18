from __future__ import annotations

from datetime import date, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.auth import Principal, require_admin, require_staff
from api.schemas import PromoIn, PromoOut
from shop import security_log as security
from shop.repo.base import PromoCodeConflict, Repository
from shop.repo.factory import get_repo
from shop.services import shipping_promotions as shipping

router = APIRouter(dependencies=[Depends(require_staff)])


async def validate_categories(data: PromoIn, repo: Repository):
    if data.category_ids:
        existing = {category.id for category in await repo.list_categories()}
        if set(data.category_ids) - existing:
            raise HTTPException(422, "Деякі категорії вже видалені. Оновіть вибір категорій")


@router.get("", response_model=list[PromoOut])
async def list_promos(repo: Repository = Depends(get_repo)):
    return await repo.list_promos()


@router.post("", response_model=PromoOut, status_code=201)
async def create_promo(data: PromoIn, repo: Repository = Depends(get_repo)):
    await validate_categories(data, repo)
    if await repo.get_promo_by_code(data.code):
        raise HTTPException(409, "Промокод із таким кодом уже існує")
    try:
        return await repo.create_promo(data.model_dump())
    except PromoCodeConflict:
        raise HTTPException(409, "Промокод із таким кодом уже існує") from None



class ShippingIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    starts_on: date
    ends_on: date
    min_qty: int = Field(ge=1, le=2970, strict=True)
    min_amount: int = Field(default=0, ge=0, le=100000000, strict=True)
    category_ids: list[Annotated[int, Field(gt=0, le=2147483647, strict=True)]] = Field(default_factory=list, max_length=30)
    enabled: bool = True


class ShippingCreate(ShippingIn):
    origin: Literal["dashboard", "broadcast"] = "dashboard"


class ShippingEdit(ShippingIn):
    enabled: bool
    revision: int = Field(gt=0, le=2147483647)


def shipping_view(row, links=None):
    day = shipping.today()
    if row.archived:
        status = "archived"
    elif row.ends_on < day:
        status = "ended"
    elif not row.enabled:
        status = "paused"
    else:
        status = "scheduled" if day < row.starts_on else "active"
    return {"id": row.id, "title": row.title, "min_qty": row.min_qty,
            "min_amount": row.min_amount, "categories": row.categories,
            "starts_on": row.starts_on, "ends_on": row.ends_on,
            "enabled": row.enabled, "description": shipping.describe(row),
            "status": status, "origin": row.origin, "revision": row.revision,
            "broadcasts": (links or {}).get(row.id, [])}


async def shipping_terms(data, repo):
    if data.ends_on < max(data.starts_on, shipping.today()):
        raise HTTPException(422, "Перевірте дати акції за київським часом")
    if not data.title.strip() or not data.title.isprintable():
        raise HTTPException(422, "Введіть назву акції одним рядком")
    categories = {}
    if data.category_ids:
        categories = {str(c.id): c.name for c in await repo.list_categories() if c.id in data.category_ids}
        if len(categories) != len(set(data.category_ids)):
            raise HTTPException(422, "Оновіть категорії акції")
    return {**data.model_dump(exclude={"category_ids", "revision"}), "title": data.title.strip(),
            "categories": categories}


async def shipping_row(repo, offer_id):
    row = await repo.get_shipping_promotion(offer_id) if 0 < offer_id <= 2147483647 else None
    if not row:
        raise HTTPException(404, "Акцію не знайдено")
    return row


async def change_shipping(repo, row, revision, changes):
    links = await repo.shipping_broadcasts(row.id)
    for link in links.get(row.id, []):
        if link["status"] == "sending" and ("title" in changes or "starts_on" in changes):
            raise HTTPException(409, "Дочекайтеся завершення розсилки перед зміною умов")
        if changes.get("enabled"):
            when = link["scheduled_at"]
            if link["status"] == "scheduled" and when:
                day = shipping.today(when if when.tzinfo else when.replace(tzinfo=timezone.utc))
                if day > changes.get("ends_on", row.ends_on):
                    raise HTTPException(409, f"Розсилка №{link['id']} запланована після завершення акції")
    updated = await repo.update_shipping_promotion(row.id, revision, changes)
    if not updated:
        raise HTTPException(409, "Акцію вже змінили. Оновіть список і повторіть дію")
    return shipping_view(updated, links)


@router.get("/shipping")
async def shipping_list(repo: Repository = Depends(get_repo)):
    links = await repo.shipping_broadcasts()
    return [shipping_view(row, links) for row in await repo.list_shipping_promotions()]


@router.post("/shipping", status_code=201)
async def create_shipping(data: ShippingCreate, repo: Repository = Depends(get_repo)):
    return shipping_view(await repo.create_shipping_promotion(await shipping_terms(data, repo)))


@router.put("/shipping/{offer_id}/terms")
async def edit_shipping(offer_id: int, data: ShippingEdit, repo: Repository = Depends(get_repo)):
    row = await shipping_row(repo, offer_id)
    if row.archived:
        raise HTTPException(409, "Спершу поверніть акцію з архіву")
    return await change_shipping(repo, row, data.revision, await shipping_terms(data, repo))


@router.put("/shipping/{offer_id}/archive")
async def archive_shipping(offer_id: int, archived: bool, revision: Annotated[int, Query(gt=0, le=2147483647)], repo: Repository = Depends(get_repo)):
    row = await shipping_row(repo, offer_id)
    return await change_shipping(repo, row, revision, {"archived": archived, "enabled": False})


@router.put("/shipping/{offer_id}")
async def toggle_shipping(offer_id: int, enabled: bool, revision: Annotated[int | None, Query(gt=0, le=2147483647)] = None,
                          start_now: bool = False, repo: Repository = Depends(get_repo)):
    row = await shipping_row(repo, offer_id)
    if row.archived:
        raise HTTPException(409, "Спершу поверніть акцію з архіву")
    day = shipping.today()
    if enabled and row.ends_on < day:
        raise HTTPException(409, "Для повторного запуску вкажіть нові дати")
    changes = {"enabled": enabled}
    if enabled and start_now and row.starts_on > day:
        changes["starts_on"] = day
    return await change_shipping(repo, row, row.revision if revision is None else revision, changes)


@router.get("/{promo_id}", response_model=PromoOut)
async def get_promo(promo_id: int, repo: Repository = Depends(get_repo)):
    found = await repo.get_promo(promo_id)
    if not found:
        raise HTTPException(404, "Промокод не знайдено")
    return found


@router.put("/{promo_id}", response_model=PromoOut)
async def update_promo(promo_id: int, data: PromoIn, repo: Repository = Depends(get_repo)):
    if not await repo.get_promo(promo_id):
        raise HTTPException(404, "Промокод не знайдено")
    await validate_categories(data, repo)
    existing = await repo.get_promo_by_code(data.code)
    if existing and existing.id != promo_id:
        raise HTTPException(409, "Промокод із таким кодом уже існує")
    try:
        promo = await repo.update_promo(promo_id, data.model_dump())
    except PromoCodeConflict:
        raise HTTPException(409, "Промокод із таким кодом уже існує") from None
    if not promo:
        raise HTTPException(404, "Промокод не знайдено")
    return promo


@router.delete("/{promo_id}", status_code=204)
async def delete_promo(promo_id: int, repo: Repository = Depends(get_repo)):
    """М'яке приховування: код перестає діяти, статистика застосувань лишається."""
    if not await repo.update_promo(promo_id, {"is_active": False}):
        raise HTTPException(404, "Промокод не знайдено")


@router.delete("/{promo_id}/purge", status_code=204)
async def purge_promo(promo_id: int, who: Principal = Depends(require_admin),
                      repo: Repository = Depends(get_repo)):
    """Остаточне видалення разом з історією застосувань. Лише адміністратор."""
    if not await repo.purge_promo(promo_id):
        raise HTTPException(404, "Промокод не знайдено")
    security.record("security.data.purged", actor=who.login, reason=f"промокод #{promo_id}")
