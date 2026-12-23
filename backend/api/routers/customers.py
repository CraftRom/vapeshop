from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select

from api.auth import Principal, require_admin, require_staff
from shop import models as m
from shop import security_log as security
from api.schemas import CustomerBulkIn, CustomerOut, CustomerPatch, CustomerPage
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services import order_business
from shop.services.website_identity import _owned_user_ids

router = APIRouter(dependencies=[Depends(require_staff)])


@router.get("", response_model=list[CustomerOut] | CustomerPage)
async def list_customers(
    search: str | None = None,
    blocked: bool | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    paginated: bool = False,
    sort: Literal['', 'created-asc', 'spent-desc', 'spent-asc', 'orders-desc', 'orders-asc', 'seen-desc'] = '',
    segment: Literal['', 'buyers', 'repeat', 'no_orders', 'website', 'telegram', 'blocked'] = '',
    repo: Repository = Depends(get_repo),
):
    from shop.services.customer_profile import enrich
    extra = {key: value for key, value in dict(sort=sort, segment=segment).items() if value}
    items = await enrich(repo, await repo.list_users(search=search, blocked=blocked, limit=limit, offset=offset, **extra))
    if not paginated:
        return items
    total = await repo.count_filtered_users(search=search, blocked=blocked, **({'segment': segment} if segment else {}))
    # Лічильники сегментів — для перемикача над таблицею; рахуються з тим самим пошуком.
    segments = await repo.count_user_segments(search=search) if hasattr(repo, 'count_user_segments') else {}
    return dict(items=items, total=total, limit=limit, offset=offset,
                has_more=offset + len(items) < total, segments=segments)


@router.get("/export.csv")
async def export_customers(
    search: str | None = None,
    sort: Literal['', 'created-asc', 'spent-desc', 'spent-asc', 'orders-desc', 'orders-asc', 'seen-desc'] = '',
    segment: Literal['', 'buyers', 'repeat', 'no_orders', 'website', 'telegram', 'blocked'] = '',
    who: Principal = Depends(require_admin),
    repo: Repository = Depends(get_repo),
):
    """Клієнти з поточним пошуком, сегментом і порядком — CSV для Excel. Лише адміністратор."""
    from api.csv_export import collect, csv_response, stamp
    from shop.services.customer_profile import enrich
    extra = {key: value for key, value in dict(sort=sort, segment=segment).items() if value}
    users = await collect(lambda limit, offset: repo.list_users(search=search, limit=limit, offset=offset, **extra))
    customers = await enrich(repo, users)
    security.record("security.export", actor=who.login, role=who.role.value, reason=f"клієнти: {len(customers)}")
    def get(item, key, default=None):
        return item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)
    header = ["ID", "Ім'я", "Username", "Телефон", "Email", "Telegram ID", "Замовлень", "Витрачено", "Бонуси",
              "Заблокований", "Реєстрація", "Останній візит"]
    rows = [[get(c, "id"), get(c, "display_name") or get(c, "first_name"), get(c, "username"), get(c, "phone"),
             get(c, "email"), get(c, "tg_id") if (get(c, "tg_id") or 0) > 0 else None, get(c, "orders_count", 0),
             get(c, "total_spent"), get(c, "bonus_balance"), bool(get(c, "is_blocked")), get(c, "created_at"),
             get(c, "last_seen_at")]
            for c in customers]
    return csv_response(f"customers_{stamp()}.csv", header, rows)


@router.post("/bulk")
async def bulk_customers(data: CustomerBulkIn, who: Principal = Depends(require_staff),
                         repo: Repository = Depends(get_repo)):
    """Заблокувати, розблокувати або нарахувати бонуси кільком клієнтам одразу.

    Кожна зміна пишеться в журнал безпеки так само, як одиночна. Групове
    нарахування бонусів — лише адміністратору: помилка коштує грошей.
    """
    if data.action == "bonus":
        if not who.is_admin:
            raise HTTPException(403, "Групове нарахування бонусів доступне лише адміністратору")
        if not data.bonus_delta:
            raise HTTPException(422, "Вкажіть, скільки бонусів нарахувати")
    changed, skipped = [], []
    for customer_id in dict.fromkeys(data.ids):
        customer = await repo.get_user(customer_id)
        if not customer:
            skipped.append(customer_id)
            continue
        if data.action == "bonus":
            await repo.add_bonus(customer_id, data.bonus_delta, data.bonus_reason)
            reason = f"бонуси {data.bonus_delta:+} (групово)"
        else:
            blocked = data.action == "block"
            if customer.is_blocked == blocked:
                skipped.append(customer_id)
                continue
            await repo.set_blocked(customer_id, blocked)
            reason = ("заблоковано" if blocked else "розблоковано") + " (групово)"
        changed.append(customer_id)
        security.record("security.customer.changed", actor=who.login,
                        role=who.role.value, customer=customer_id, reason=reason)
    return {"changed": changed, "skipped": skipped}


@router.get("/{customer_id}", response_model=CustomerOut)
async def get_customer(customer_id: int, repo: Repository = Depends(get_repo)):
    user = await repo.get_user(customer_id)
    if not user:
        raise HTTPException(404, "Клієнта не знайдено")
    from shop.services.customer_profile import enrich
    return (await enrich(repo, [user]))[0]


@router.get("/{customer_id}/summary")
async def customer_summary(customer_id: int, repo: Repository = Depends(get_repo)):
    """Картка клієнта: ім'я з Google, статистика покупок, категорії, чати."""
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
    from shop.services.customer_profile import enrich
    return (await enrich(repo, [await repo.get_user(customer_id)]))[0]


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


async def _website_identity(repo: Repository, user_id: int):
    # Лише для персоналу. Записи обʼєднуються тільки тоді, коли покупець
    # довів, що це він: вхід через Google, гостьова сесія чи привʼязка Telegram.
    # Ніколи не вгадуємо власника за телефоном одержувача із замовлення.
    alias_account_ids = select(m.WebsiteAccountUser.account_id).where(
        m.WebsiteAccountUser.user_id == user_id
    )
    return await repo.s.scalar(select(m.WebsiteAccount).where(or_(
        m.WebsiteAccount.user_id == user_id,
        m.WebsiteAccount.linked_telegram_user_id == user_id,
        m.WebsiteAccount.id.in_(alias_account_ids),
    )).limit(1))


@router.get("/{customer_id}/identity")
async def customer_identity(customer_id: int, repo: Repository = Depends(get_repo)):
    """Повʼязані записи покупця (сайт, Google, Telegram) для картки в панелі."""
    if not await repo.get_user(customer_id):
        raise HTTPException(404, 'Клієнта не знайдено')
    account = await _website_identity(repo, customer_id)
    if account is None:
        return {'linked': False, 'user_ids': [customer_id]}
    ids = await _owned_user_ids(repo, account)
    return {
        'linked': True,
        'user_ids': ids,
        'google_connected': bool(account.google_sub),
        'email': account.email if account.google_sub else None,
        'telegram_connected': bool(account.linked_telegram_user_id),
        'note': 'Історія покупок обʼєднана для перегляду. Бонусні рахунки різних user_id не переносяться автоматично.',
    }


@router.get("/{customer_id}/orders")
async def customer_orders(customer_id: int, limit: int = Query(200, ge=1, le=500),
                          offset: int = Query(0, ge=0), paginated: bool = False,
                          repo: Repository = Depends(get_repo)):
    if not await repo.get_user(customer_id):
        raise HTTPException(404, 'Клієнта не знайдено')
    account = await _website_identity(repo, customer_id)
    ids = await _owned_user_ids(repo, account) if account else [customer_id]
    # Одна стрічка за всіма доведеними особами покупця. Власник замовлення
    # (user_id) не змінюється: бонуси й лічильники лишаються за своїм записом.
    orders = await repo.list_orders(user_id=ids, limit=limit, offset=offset)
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
    total = await repo.count_filtered_orders(user_id=ids)
    return dict(items=items, total=total, limit=limit, offset=offset,
                has_more=offset + len(items) < total)
