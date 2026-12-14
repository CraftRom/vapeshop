from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from api.auth import Principal, require_staff
from shop import security_log as security
from api.schemas import CustomerOut, CustomerPatch, CustomerPage
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services import order_business

router = APIRouter(dependencies=[Depends(require_staff)])


@router.get("", response_model=list[CustomerOut] | CustomerPage)
async def list_customers(
    search: str | None = None,
    blocked: bool | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    paginated: bool = False,
    repo: Repository = Depends(get_repo),
):
    items = await repo.list_users(search=search, blocked=blocked, limit=limit, offset=offset)
    if not paginated:
        return items
    total = await repo.count_filtered_users(search=search, blocked=blocked)
    return dict(items=items, total=total, limit=limit, offset=offset,
                has_more=offset + len(items) < total)


@router.get("/{customer_id}", response_model=CustomerOut)
async def get_customer(customer_id: int, repo: Repository = Depends(get_repo)):
    user = await repo.get_user(customer_id)
    if not user:
        raise HTTPException(404, "Клієнта не знайдено")
    return user


@router.get("/{customer_id}/summary")
async def customer_summary(customer_id: int, repo: Repository = Depends(get_repo)):
    """Картка клієнта: статистика покупок, категорії, чати."""
    from shop.services.customer_profile import summary
    user = await repo.get_user(customer_id)
    if not user:
        raise HTTPException(404, "Клієнта не знайдено")
    return await summary(repo, user)


@router.patch("/{customer_id}", response_model=CustomerOut)
async def patch_customer(
    customer_id: int, data: CustomerPatch,
    who: Principal = Depends(require_staff), repo: Repository = Depends(get_repo),
):
    customer = await repo.get_user(customer_id)
    if not customer:
        raise HTTPException(404, "Клієнта не знайдено")

    # Списання не може зробити баланс від'ємним: інакше наступне
    # нарахування мовчки «гасило б» борг, якого покупець не бачив.
    if data.bonus_delta and data.bonus_delta < 0 and customer.bonus_balance + data.bonus_delta < 0:
        raise HTTPException(409, f"На балансі лише {customer.bonus_balance} бонусів — більше списати не можна")

    changes = []
    if data.is_blocked is not None and data.is_blocked != customer.is_blocked:
        await repo.set_blocked(customer_id, data.is_blocked)
        changes.append("заблоковано" if data.is_blocked else "розблоковано")

    if data.bonus_delta:
        await repo.add_bonus(customer_id, data.bonus_delta, data.bonus_reason)
        changes.append(f"бонуси {data.bonus_delta:+}")

    if changes:
        # Хто й що змінив — без цього не відповісти, звідки в покупця
        # з'явились бонуси чи чому його заблоковано.
        security.record("security.customer.changed", actor=who.login,
                        role=who.role.value, customer=customer_id, reason=", ".join(changes))
    return await repo.get_user(customer_id)


@router.get("/{customer_id}/wishlists")
async def customer_wishlists(
    customer_id: int,
    repo: Repository = Depends(get_repo),
    who: Principal = Depends(require_staff),
):
    """Що клієнт відклав на потім.

    Менеджеру це потрібно предметно: людина пише в чат «те, що я
    відкладав» — і без цього екрана доводиться перепитувати. Плюс видно,
    чого чекають: якщо товар відкладено десятками людей, це сигнал про
    попит, а не просто список.
    """
    from shop.services import wishlist as wl

    # Лише читання: перегляд картки не створює покупцю порожнє «Обране»
    # (раніше GET робив INSERT, а для неіснуючого id падав на ключі → 500).
    if await repo.get_user(customer_id) is None:
        raise HTTPException(404, "Клієнта не знайдено")
    lists = await wl.hydrate(repo, await repo.list_wishlists(customer_id))
    return [
        {
            "id": x.id,
            "name": x.name,
            "size": x.size,
            "products": [
                {"id": p.id, "name": p.name, "price": str(p.price),
                 "photo_url": p.photo_url, "stock": p.stock,
                 "is_active": p.is_active}
                for p in x.products
            ],
        }
        for x in lists
    ]


@router.get("/{customer_id}/orders")
async def customer_orders(customer_id: int, limit: int = Query(200, ge=1, le=500),
                          offset: int = Query(0, ge=0), paginated: bool = False,
                          repo: Repository = Depends(get_repo)):
    orders = await repo.list_orders(user_id=customer_id, limit=limit, offset=offset)
    items = [
        {
            "id": o.id, "status": o.status.value, "total": o.total,
            "crm_id": o.crm_id, "crm_status_id": o.crm_status_id,
            "crm_status_name": order_business.effective_crm_status_name(o) or None,
            "business_state": order_business.derive_business_state(o),
            "crm_fetched_at": o.crm_fetched_at,
            "created_at": o.created_at,
            "items": [{"name": ln.name, "qty": ln.qty, "price": ln.price} for ln in o.items],
        }
        for o in orders
    ]

    if not paginated:
        return items
    total = await repo.count_filtered_orders(user_id=customer_id)
    return dict(items=items, total=total, limit=limit, offset=offset,
                has_more=offset + len(items) < total)
