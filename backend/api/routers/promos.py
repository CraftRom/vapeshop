from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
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


def shipping_view(row):
    day = shipping.today()
    if row.ends_on < day:
        status = "ended"
    elif not row.enabled:
        status = "paused"
    else:
        status = "scheduled" if day < row.starts_on else "active"
    return {"id": row.id, "title": row.title, "min_qty": row.min_qty,
            "min_amount": row.min_amount, "categories": row.categories,
            "starts_on": row.starts_on, "ends_on": row.ends_on,
            "enabled": row.enabled, "description": shipping.describe(row),
            "status": status}


@router.get("/shipping")
async def shipping_list(repo: Repository = Depends(get_repo)):
    return [shipping_view(row) for row in await repo.list_shipping_promotions()]


@router.post("/shipping", status_code=201)
async def create_shipping(data: ShippingIn, repo: Repository = Depends(get_repo)):
    if data.ends_on < max(data.starts_on, shipping.today()):
        raise HTTPException(422, "Перевірте дати акції за київським часом")
    if not data.title.strip() or not data.title.isprintable():
        raise HTTPException(422, "Введіть назву акції одним рядком")
    categories = {str(c.id): c.name for c in await repo.list_categories() if c.id in data.category_ids}
    if len(categories) != len(set(data.category_ids)):
        raise HTTPException(422, "Оновіть категорії акції")
    return shipping_view(await repo.create_shipping_promotion({
        **data.model_dump(exclude={"category_ids"}), "title": data.title.strip(),
        "categories": categories, "enabled": True,
    }))


@router.put("/shipping/{offer_id}")
async def toggle_shipping(offer_id: int, enabled: bool, repo: Repository = Depends(get_repo)):
    if not 0 < offer_id <= 2147483647:
        raise HTTPException(404, "Акцію не знайдено")
    row = await repo.set_shipping_enabled(offer_id, enabled)
    if row is None:
        raise HTTPException(404, "Акцію не знайдено")
    return shipping_view(row)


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
