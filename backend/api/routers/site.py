"""Публічний сайт ELFAR: конфігурація, каталог, фото, документи.

Каталог той самий, що в боті й Mini App (одна база, ті самі прапорці
публікації), але без Telegram-підпису: сайт відкривається з браузера.
Ціни й наявність тут лише для показу; кошик і оформлення перераховує
сервер у /api/web (website_shop.py).
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import OrderedDict
from dataclasses import replace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from api.auth import Principal, require_admin
from shop import security_log as security
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services import legal
from shop.services.schedule import shipping as shipping_schedule, support_lines
from shop.services.shop_settings import get_shop_settings

log = logging.getLogger(__name__)
public = APIRouter()
admin = APIRouter(dependencies=[Depends(require_admin)])

DocKey = Literal["offer", "privacy", "terms", "returns", "delivery", "payment", "about"]
# Скільки товарів віддаємо одним каталогом. Сайт фільтрує й сортує на
# клієнті — миттєво й без запиту на кожен клік; більший асортимент
# доведеться перевести на серверні сторінки.
CATALOG_LIMIT = 3000
_SNIPPET = 220


def site_name(shop) -> str:
    return (getattr(shop, "site_name", "") or "").strip() or "Vaporka"


def contact_faq(shop) -> list[dict]:
    """Часті питання сторінки контактів: один текст для сайту й для HTML до JavaScript."""
    return [
        {"q": "Як дізнатися статус замовлення?",
         "a": "Статус видно в кабінеті на сайті та в повідомленнях Telegram, якщо його привʼязано. Номер ТТН зʼявляється після відправлення."},
        {"q": "Скільки коштує доставка?",
         "a": f"За тарифами Нової пошти, від {shop.delivery_cost_from} грн. Строк — {shop.delivery_days}."},
        {"q": "Чи можна скасувати замовлення?",
         "a": "Так, поки його не передано в роботу: кнопка «Скасувати» на сторінці замовлення. Далі — через менеджера."},
        {"q": "Чому потрібне підтвердження віку?",
         "a": f"Продаж продукції дозволений лише особам від {shop.min_age} років. Вік перевіряється й під час отримання."},
    ]


def _site_config(shop) -> dict:
    from shop.links import site_links
    try:
        # Бот для посилань сайту обирається в панелі (Налаштування → Сайт).
        bot_url, miniapp_url = site_links(shop.site_bot_id)
    except Exception:  # бот ще не налаштований — сайт працює без посилань
        bot_url = miniapp_url = ""
    return {
        # Сайт має власну назву (Vaporka); бот і Mini App лишаються під shop_name.
        "shop_name": site_name(shop),
        "currency": shop.currency,
        "min_age": shop.min_age,
        "age_gate": bool(shop.site_age_gate),
        # Новорічний сніг: сезон рахує сервер за часом магазину (налаштування «Сайт»).
        "festive": shop.festive_now(),
        # Консоль Eruda для ручного тестування (вмикається в панелі, відкривається з ?eruda=1).
        "debug_console": bool(shop.debug_console_enabled),
        "hero_title": shop.site_hero_title or f"Каталог магазину {site_name(shop)}",
        "hero_text": shop.site_hero_text or "Огляд доступних розділів та інформація про магазин.",
        "contacts": {
            "phone": shop.seller_phone, "email": shop.seller_email, "address": shop.seller_address,
            "hours": " · ".join(support_lines(shop)), "hours_lines": support_lines(shop),
            "instagram": shop.instagram_url,
            "telegram_channel": shop.telegram_channel_url, "bot": bot_url, "miniapp": miniapp_url,
        },
        "faq": contact_faq(shop),
        "seller": {"name": shop.seller_name, "code": shop.seller_code},
        "shipping": shipping_schedule(shop),
        "delivery": {
            "cost_from": shop.delivery_cost_from, "days": shop.delivery_days,
            "cod_percent": str(shop.cod_commission_percent), "cod_fixed": str(shop.cod_commission_fixed),
            "courier_enabled": bool(shop.delivery_courier_enabled),
            "novaposhta_enabled": bool(shop.novaposhta_connected),
        },
        "bonus_enabled": bool(shop.bonus_enabled),
        "blog_enabled": bool(getattr(shop, "blog_enabled", True)),
        "google_client_id": shop.site("google_client_id"),
        "legal_ready": legal.seller_ready(shop),
    }


@public.get("/site-config")
async def site_config(response: Response, repo: Repository = Depends(get_repo)):
    response.headers["Cache-Control"] = "public, max-age=60"
    from shop import bots
    await bots.refresh(repo)
    return _site_config(await get_shop_settings(repo))


def photo_size(url: str | None) -> tuple[int, int] | None:
    """Розміри завантаженого фото в пікселях; для Telegram і чужих адрес — невідомі."""
    from shop.services import image_variants, media_store
    relative = media_store.relative_of(url) if (url or "").startswith("/media/") else None
    return image_variants.dimensions(relative) if relative else None


def _product_card(p, *, full=False) -> dict:
    description = (p.description or "").strip()
    has_photo = bool(p.photo_file_id or p.photo_url)
    photo = (p.photo_url or (f"/api/public/products/{p.id}/photo" if p.photo_file_id else "")) if has_photo else ""
    # Справжні розміри — лише для сторінки товару: width/height в <img> до завантаження фото.
    size = photo_size(p.photo_url) if full else None
    from shop.services.product_specs import specs
    from shop.services.seo import slugify
    return {
        "id": p.id, "name": p.name, "sku": p.sku, "slug": slugify(p.name),
        "image_alt": p.image_alt or p.name,
        "category_id": p.category_id, "category_name": p.category_name,
        "subcategory_id": p.subcategory_id, "subcategory_name": p.subcategory_name,
        "price": f"{p.price:.2f}", "old_price": f"{p.old_price:.2f}" if p.old_price else None,
        "stock": max(int(p.stock or 0), 0), "is_new": bool(p.is_new), "is_sale": bool(p.is_sale),
        "photo": photo, **({"photo_width": size[0], "photo_height": size[1]} if size else {}),
        "description": description if full else description[:_SNIPPET],
        **({"specs": [{"name": name, "value": value} for name, value in specs(p)]} if full else {}),
    }


def _sellable(p) -> bool:
    """На сайті: опубліковано, група показується на сайті й картка заповнена."""
    return bool(p.published_in("site") and p.price and p.price > 0 and (p.name or "").strip())


async def _group_parents(repo: Repository) -> tuple[dict[int, int], dict[int, str]]:
    """Субкатегорія → її категорія, і назви категорій."""
    parents = {s.id: s.category_id for s in await repo.list_subcategories() if s.category_id}
    names = {c.id: c.name for c in await repo.list_categories()}
    return parents, names


def _with_category(p, parents: dict[int, int], names: dict[int, str]):
    """Товар лише з субкатегорією належить і її категорії.

    Панель дозволяє не вказувати категорію, якщо обрано субкатегорію: репозиторій
    і бот рахують такі товари в категорії (CatalogMixin._category_scope). Сайт
    раніше дивився тільки на product.category_id — і показував у категорії
    «0 позицій», хоча чипи субкатегорій мали лічильники.
    """
    if p.category_id or not p.subcategory_id:
        return p
    parent = parents.get(p.subcategory_id)
    if not parent:
        return p
    return replace(p, category_id=parent, category_name=p.category_name or names.get(parent))


async def site_products(repo: Repository) -> list:
    """Усі товари, які показує сайт, з категорією, узятою й через субкатегорію."""
    parents, names = await _group_parents(repo)
    return [_with_category(p, parents, names)
            for p in await repo.list_products(channel="site", limit=CATALOG_LIMIT) if _sellable(p)]


async def site_product(repo: Repository, product_id: int):
    found = await repo.get_product(product_id)
    if not found or not _sellable(found):
        return None
    if found.category_id or not found.subcategory_id:
        return found
    parents, names = await _group_parents(repo)
    return _with_category(found, parents, names)


# Каталог змінюється рідко, а читається на кожному заході: браузер тримає його 30 с і ще
# хвилину може показати старий, поки тихо перевіряє новий. Ціну й наявність при замовленні
# все одно перераховує сервер (quote), тож коротка застарілість безпечна.
CATALOG_CACHE = "public, max-age=30, stale-while-revalidate=60"


@public.get("/catalog")
async def catalog(request: Request, repo: Repository = Depends(get_repo)):
    """Категорії, підкатегорії й усі опубліковані товари одним запитом (з ETag і 304)."""
    data = await _catalog_payload(repo)
    body = json.dumps(jsonable_encoder(data), ensure_ascii=False, separators=(",", ":")).encode()
    etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    headers = {"Cache-Control": CATALOG_CACHE, "ETag": etag}
    if etag in {tag.strip().removeprefix("W/") for tag in request.headers.get("if-none-match", "").split(",")}:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


async def _catalog_payload(repo: Repository) -> dict:
    from shop.services.seo import slugify
    categories = await repo.list_categories(channel="site")
    subcategories = await repo.list_subcategories(channel="site")
    products = await site_products(repo)
    counts: dict[int, int] = {}
    sub_counts: dict[int, int] = {}
    for p in products:
        if p.category_id:
            counts[p.category_id] = counts.get(p.category_id, 0) + 1
        if p.subcategory_id:
            sub_counts[p.subcategory_id] = sub_counts.get(p.subcategory_id, 0) + 1
    return {
        "categories": [{"id": c.id, "name": c.name, "description": c.description or "",
                        "slug": slugify(c.name), "count": counts.get(c.id, 0)} for c in categories],
        "subcategories": [{"id": s.id, "name": s.name, "category_id": s.category_id,
                           "description": s.description or "",
                           "slug": slugify(s.name), "count": sub_counts.get(s.id, 0)} for s in subcategories],
        "products": [_product_card(p) for p in products],
        "truncated": len(products) >= CATALOG_LIMIT,
    }


@public.post("/client-log", status_code=204)
async def site_client_log(request: Request):
    """Помилки JS з браузерів покупців сайту — у той самий журнал вітрини, що й Mini App.

    Без авторизації (помилка може статися до будь-якого входу); ті самі жорсткі
    межі схеми, ліміт частоти й розміру — у nginx (zone storefront_log).
    """
    from pydantic import ValidationError
    from api.routers.shop import ClientLogIn, write_client_log
    raw = await request.body()
    if len(raw) > 16384:
        return Response(status_code=413)
    try:
        data = ClientLogIn.model_validate_json(raw)
    except ValidationError:
        return Response(status_code=422)
    if not data.event.startswith("site."):
        return Response(status_code=422)
    write_client_log(data, request, channel="site")
    return Response(status_code=204)


@public.get("/products/{product_id}")
async def product(product_id: int, response: Response, repo: Repository = Depends(get_repo)):
    found = await site_product(repo, product_id)
    if not found:
        raise HTTPException(404, "Товар не знайдено")
    from shop.services.product_specs import companions
    from shop.services.seo import category_path
    together = await companions(repo, found)
    response.headers["Cache-Control"] = "public, max-age=60"
    return {**_product_card(found, full=True), "companions": {
        "products": [p.id for p in together["products"]],
        "categories": [{"name": c.name, "path": category_path(c)} for c in together["categories"]]}}


# Фото з Telegram: тримаємо останні в памʼяті, щоб сайт не смикав Bot API
# на кожен перегляд каталогу. Nginx і браузер кешують ще й добу.
_PHOTO_CACHE: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
_PHOTO_CACHE_ITEMS = 200
_PHOTO_CACHE_SECONDS = 6 * 3600


def _photo_type(blob: bytes) -> str:
    if blob[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


@public.get("/products/{product_id}/photo")
async def product_photo(product_id: int, repo: Repository = Depends(get_repo)):
    found = await repo.get_product(product_id)
    if not found or not _sellable(found) or not found.photo_file_id:
        raise HTTPException(404, "Фото немає")
    key = found.photo_file_id
    cached = _PHOTO_CACHE.get(key)
    if cached and time.monotonic() - cached[0] < _PHOTO_CACHE_SECONDS:
        _PHOTO_CACHE.move_to_end(key)
        data = cached[1]
    else:
        from api.routers.orders import _bot
        bot = _bot()
        if not bot:
            raise HTTPException(503, "Фото тимчасово недоступне")
        try:
            from shop.services.product_media import telegram_product_photo
            data = await telegram_product_photo(bot, key)
        except Exception:
            log.warning("site.photo.failed", extra={"event": "site.photo.failed", "productId": product_id},
                        exc_info=True)
            raise HTTPException(502, "Фото тимчасово недоступне")
        _PHOTO_CACHE[key] = (time.monotonic(), data)
        while len(_PHOTO_CACHE) > _PHOTO_CACHE_ITEMS:
            _PHOTO_CACHE.popitem(last=False)
    media_type = _photo_type(data)
    if media_type == "application/octet-stream":
        raise HTTPException(415, "Непідтримуваний формат фото")
    return Response(content=data, media_type=media_type,
                    headers={"Cache-Control": "public, max-age=86400",
                             "X-Content-Type-Options": "nosniff"})


# ------------------------------------------------------------- документи


_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}


@public.get("/media/{name}")
async def media_image(name: str, w: int | None = None):
    """Фото з кореня /media/ (старі адреси до розсортування)."""
    return await _media_response(name, w)


@public.get("/media/{folder}/{name}")
async def media_folder_image(folder: str, name: str, w: int | None = None):
    """Фото з папки сховища потрібної ширини (srcset сайту й Mini App)."""
    return await _media_response(f"{folder}/{name}", w)


async def _media_response(relative: str, w: int | None):
    """WebP-копія потрібної ширини або оригінал.

    Імена файлів містять хеш вмісту, тож відповідь кешується надовго.
    Ширина — лише з переліку image_variants.WIDTHS: довільна ширина дала б
    змогу заповнити диск копіями.
    """
    from fastapi.responses import FileResponse
    from starlette.concurrency import run_in_threadpool
    from shop.services import image_variants, media_store
    path = media_store.path_of(relative)
    if path is None:
        raise HTTPException(404, "Фото немає")
    headers = {"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}
    if w is not None:
        if w not in image_variants.WIDTHS:
            raise HTTPException(422, "Ширина: " + ", ".join(map(str, image_variants.WIDTHS)))
        smaller = await run_in_threadpool(image_variants.variant, relative, w)
        if smaller is not None:
            return FileResponse(smaller, media_type="image/webp", headers=headers)
    return FileResponse(path, media_type=_MIME.get(path.suffix.lower(), "application/octet-stream"), headers=headers)


@public.get("/pages/{key}")
async def public_document(key: DocKey, response: Response, repo: Repository = Depends(get_repo)):
    shop = await get_shop_settings(repo)
    document = await legal.read(repo, key)
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"key": key, "title": document["title"], "body": legal.render(document, shop),
            "updated_at": document["updated_at"], "legal": document["legal"],
            "seller_ready": legal.seller_ready(shop)}


class DocumentIn(BaseModel):
    # Порожній текст — повернутися до початкового шаблону.
    body: str = Field("", max_length=legal.MAX_BODY)


@admin.get("")
async def list_documents(repo: Repository = Depends(get_repo)):
    shop = await get_shop_settings(repo)
    items = [await legal.read(repo, key) for key in legal.KEYS]
    return {"items": items, "seller_ready": legal.seller_ready(shop),
            "defaults": {key: legal.DEFAULTS[key].strip() + "\n" for key in legal.KEYS}}


@admin.put("/{key}")
async def save_document(key: DocKey, data: DocumentIn, who: Principal = Depends(require_admin),
                        repo: Repository = Depends(get_repo)):
    saved = await legal.save(repo, key, data.body, who.login)
    security.record("security.settings.changed", actor=who.login, role=who.role.value,
                    reason=f"документ: {key}" + (" (початковий шаблон)" if saved["is_default"] else ""))
    return saved


@admin.post("/{key}/preview")
async def preview_document(key: DocKey, data: DocumentIn, repo: Repository = Depends(get_repo)):
    """Текст із підставленими значеннями — як його побачить покупець."""
    shop = await get_shop_settings(repo)
    document = await legal.read(repo, key)
    document["body"] = data.body.strip() or legal.DEFAULTS[key]
    return {"body": legal.render(document, shop)}
