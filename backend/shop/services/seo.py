"""SEO сайту Vapora: теги <head> на сервері, sitemap.xml і robots.txt.

Сайт — SPA: кожна адреса віддає той самий index.html, тож пошуковики й
прев'ю в месенджерах без JavaScript бачили б один заголовок на всі товари.
Як і в ACCORD NICHE, nginx сайту підставляє через SSI фрагмент <head> для
запитаної адреси (head_for), а через auth_request питає, чи сторінка існує
(page_exists): невідомий товар чи стаття отримують справжній HTTP 404.

Правила:
- один товар — одна адреса /product/<id>-<slug>; canonical завжди з
  чинним slug назви, тож старі посилання не плодять дублікатів;
- категорія — /catalog/<id>-<slug>; фільтри (?sub=, ?sort=) не canonical;
- кошик, оформлення, кабінет, пошук — noindex;
- лише опубліковані на сайті й заповнені товари (product_quality);
- вимкнений у налаштуваннях блог не існує ні в тегах, ні в sitemap.

Усе екранується; JSON-LD не може закрити свій <script>.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from xml.sax.saxutils import escape as xml_escape

TITLE_LIMIT = 70
DESCRIPTION_LIMIT = 160

TRANSLIT = {"а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ie", "ж": "zh",
            "з": "z", "и": "y", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n",
            "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
            "ч": "ch", "ш": "sh", "щ": "shch", "ь": "", "ю": "iu", "я": "ia", "ʼ": "", "'": ""}

# Адреси SPA (website/src/App.jsx). Службові — існують, але не індексуються.
PRIVATE = ("/search", "/favorites", "/cart", "/checkout", "/order", "/login", "/profile", "/maintenance")
DOCS = {"about": "Про магазин", "delivery": "Доставка", "payment": "Оплата", "returns": "Повернення",
        "offer": "Публічна оферта", "terms": "Умови використання", "privacy": "Політика конфіденційності"}
_PRODUCT = re.compile(r"^/product/([1-9][0-9]{0,9})(?:-[a-z0-9-]{0,80})?$")
_CATEGORY = re.compile(r"^/catalog/([1-9][0-9]{0,9})(?:-[a-z0-9-]{0,80})?$")
_BLOG_POST = re.compile(r"^/blog/([^/]{1,180})$")
_ORDER = re.compile(r"^/order/[0-9]{1,12}$")
_VERIFICATION = re.compile(r"^[A-Za-z0-9_-]{20,100}$")


def slugify(text) -> str:
    """Те саме, що slug() у website/src/core.js: адреси сайту й canonical збігаються."""
    raw = "".join(TRANSLIT.get(c, c) for c in str(text or "").lower())
    return re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:60]


def product_path(product) -> str:
    return f"/product/{product.id}-{slugify(product.name)}"


def category_path(category) -> str:
    return f"/catalog/{category.id}-{slugify(category.name)}"


def _text(value, limit, *, markdown=False) -> str:
    """Один рядок для тегів; markdown-розмітку прибираємо лише з текстів."""
    raw = str(value or "")
    if markdown:
        raw = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", raw)
        raw = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", raw)
        raw = re.sub(r"[#*_>`|]", " ", raw)
    clean = re.sub(r"\s+", " ", raw).strip()
    if len(clean) <= limit:
        return clean
    cut = clean[: limit - 1]
    if " " in cut and not clean[limit - 1].isspace():
        cut = cut.rsplit(" ", 1)[0]  # не обриваємо слово посередині
    return cut.rstrip(" ,.;:—-") + "…"


def _price(value) -> str:
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    text = f"{amount:,.0f}" if amount == amount.to_integral() else f"{amount:,.2f}"
    return text.replace(",", " ") + " грн"


def _money(value) -> str:
    return format(Decimal(str(value)).quantize(Decimal("0.01")), "f")


def _aware(value):
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _json_ld(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


class Context:
    """Назва й адреса сайту з налаштувань (SITE_DOMAIN має пріоритет)."""

    def __init__(self, shop):
        from api.routers.site import site_name
        self.shop = shop
        self.site = site_name(shop)
        self.origin = (shop.site("site_url") or "").rstrip("/")
        self.blog = bool(getattr(shop, "blog_enabled", True))
        token = (getattr(shop, "google_site_verification", "") or "").strip()
        self.verification = token if _VERIFICATION.fullmatch(token) else ""

    def url(self, path: str) -> str:
        return self.origin + path if self.origin else ""

    def absolute(self, url: str | None) -> str:
        """Лише свої шляхи чи https-адреси стають og:image."""
        if not url:
            return ""
        if url.startswith("/") and not url.startswith("//"):
            return self.url(url)
        return url if url.startswith("https://") else ""

    def title(self, main: str) -> str:
        main = _text(main, TITLE_LIMIT)
        suffix = f" | {self.site}"
        return main + suffix if len(main) + len(suffix) <= TITLE_LIMIT else main

    def organization(self) -> dict:
        data = {"@type": "Organization", "name": self.site}
        if self.origin:
            data.update({"@id": self.origin + "/#organization", "url": self.origin + "/"})
        return data

    def breadcrumbs(self, *items: tuple[str, str]) -> dict:
        return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, **({"item": self.url(path)} if self.origin else {})}
            for i, (name, path) in enumerate(items, 1)]}


def render(meta: dict, ctx: Context) -> str:
    e = lambda value: html.escape(str(value), quote=True)
    tags = [f"<title>{e(meta['title'])}</title>",
            f'<meta name="description" content="{e(meta["description"])}" />',
            '<meta name="robots" content="noindex, follow" />' if meta.get("noindex") else
            '<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1" />']
    if ctx.verification:
        tags.append(f'<meta name="google-site-verification" content="{e(ctx.verification)}" />')
    canonical = ctx.url(meta["canonical"]) if meta.get("canonical") is not None else ""
    if canonical:
        tags += [f'<link rel="canonical" href="{e(canonical)}" />',
                 f'<link rel="alternate" hreflang="uk" href="{e(canonical)}" />',
                 f'<meta property="og:url" content="{e(canonical)}" />']
    tags += [f'<meta property="og:site_name" content="{e(ctx.site)}" />',
             f'<meta property="og:type" content="{e(meta.get("type", "website"))}" />',
             f'<meta property="og:title" content="{e(meta["title"])}" />',
             f'<meta property="og:description" content="{e(meta["description"])}" />',
             '<meta property="og:locale" content="uk_UA" />']
    image = ctx.absolute(meta.get("image"))
    if image:
        tags.append(f'<meta property="og:image" content="{e(image)}" />')
        if meta.get("image_alt"):
            tags.append(f'<meta property="og:image:alt" content="{e(meta["image_alt"])}" />')
        tags.append('<meta name="twitter:card" content="summary_large_image" />')
    else:
        tags.append('<meta name="twitter:card" content="summary" />')
    for prop, value in meta.get("og_extra", ()):
        tags.append(f'<meta property="{e(prop)}" content="{e(value)}" />')
    for data in meta.get("json_ld", ()):
        tags.append(f'<script type="application/ld+json">{_json_ld(data)}</script>')
    return "\n".join(tags) + "\n"


# ------------------------------------------------------------------ дані


def _photo(product) -> str:
    if product.photo_url:
        return product.photo_url
    return f"/api/public/products/{product.id}/photo" if product.photo_file_id else ""


async def site_product(repo, product_id: int):
    """Товар, який сайт справді показує (той самий фільтр, що й /api/public/catalog)."""
    from api.routers.site import _sellable
    found = await repo.get_product(product_id)
    return found if found and _sellable(found) else None


async def site_category(repo, category_id: int):
    for category in await repo.list_categories(channel="site"):
        if category.id == category_id:
            return category
    return None


async def blog_post(repo, slug: str):
    from fastapi import HTTPException
    from api.routers.blog import get_post
    try:
        return await get_post(repo, slug=slug, published=True)
    except HTTPException:
        return None


def product_description(product) -> str:
    if product.seo_description:
        return _text(product.seo_description, DESCRIPTION_LIMIT)
    parts = [product.name, f"ціна {_price(product.price)}"]
    if product.category_name or product.subcategory_name:
        parts.append(product.subcategory_name or product.category_name)
    lead = ", ".join(parts) + ". "
    return _text(lead + (product.description or ""), DESCRIPTION_LIMIT, markdown=True)


def product_title(product) -> str:
    return product.seo_title or f"{product.name} — купити за {_price(product.price)}"


def _product_meta(product, ctx: Context) -> dict:
    path = product_path(product)
    in_stock = int(product.stock or 0) > 0
    photo = _photo(product)
    offer = {"@type": "Offer", "price": _money(product.price), "priceCurrency": "UAH",
             "availability": "https://schema.org/" + ("InStock" if in_stock else "OutOfStock"),
             "itemCondition": "https://schema.org/NewCondition", "seller": ctx.organization()}
    if ctx.origin:
        offer["url"] = ctx.url(path)
    data = {"@context": "https://schema.org", "@type": "Product", "name": product.name,
            "sku": product.sku, "description": _text(product.description, 5000, markdown=True),
            "offers": offer}
    group = product.subcategory_name or product.category_name
    if group:
        data["category"] = group
    if photo and ctx.absolute(photo):
        data["image"] = [ctx.absolute(photo)]
    crumbs = [("Головна", "/"), ("Каталог", "/catalog")]
    if product.category_id and product.category_name:
        crumbs.append((product.category_name, f"/catalog/{product.category_id}-{slugify(product.category_name)}"))
    crumbs.append((product.name, path))
    return {"title": ctx.title(product_title(product)), "description": product_description(product),
            "canonical": path, "type": "product", "image": photo,
            "image_alt": product.image_alt or product.name,
            "og_extra": [("product:price:amount", _money(product.price)), ("product:price:currency", "UAH"),
                         ("product:availability", "in stock" if in_stock else "out of stock")],
            "json_ld": [data, ctx.breadcrumbs(*crumbs)]}


def _category_meta(category, ctx: Context) -> dict:
    path = category_path(category)
    description = category.seo_description or _text(
        category.description or f"{category.name} у каталозі {ctx.site}: ціни, наявність і доставка Новою поштою.",
        DESCRIPTION_LIMIT, markdown=True)
    return {"title": ctx.title(category.seo_title or category.name), "description": _text(description, DESCRIPTION_LIMIT),
            "canonical": path,
            "json_ld": [ctx.breadcrumbs(("Головна", "/"), ("Каталог", "/catalog"), (category.name, path))]}


def _post_meta(post, ctx: Context) -> dict:
    path = f"/blog/{post.slug}"
    description = _text(post.seo_description or post.excerpt or post.body, DESCRIPTION_LIMIT, markdown=True)
    article = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": _text(post.title, 110),
               "description": description, "author": {"@type": "Organization", "name": post.author_name or ctx.site},
               "publisher": ctx.organization()}
    if post.published_at:
        article["datePublished"] = _aware(post.published_at).isoformat()
    if post.updated_at:
        article["dateModified"] = _aware(post.updated_at).isoformat()
    if ctx.absolute(post.cover_url):
        article["image"] = [ctx.absolute(post.cover_url)]
    if ctx.origin:
        article["mainEntityOfPage"] = ctx.url(path)
    og = [("article:published_time", _aware(post.published_at).isoformat())] if post.published_at else []
    return {"title": ctx.title(post.seo_title or post.title), "description": description, "canonical": path,
            "type": "article", "image": post.cover_url, "image_alt": post.cover_alt or post.title, "og_extra": og,
            "json_ld": [article, ctx.breadcrumbs(("Головна", "/"), ("Блог", "/blog"), (post.title, path))]}


def _static_meta(path: str, ctx: Context) -> dict | None:
    shop = ctx.shop
    if path == "/":
        hero = shop.site_hero_title or "Каталог магазину"
        website = {"@context": "https://schema.org", "@type": "WebSite", "name": ctx.site}
        if ctx.origin:
            website.update({"url": ctx.origin + "/", "potentialAction": {
                "@type": "SearchAction", "target": ctx.origin + "/search?q={search_term_string}",
                "query-input": "required name=search_term_string"}})
        return {"title": _text(f"{ctx.site} — {hero}", TITLE_LIMIT),
                "description": _text(shop.site_hero_text or f"{ctx.site}: каталог, наявність і доставка Новою поштою по Україні.",
                                     DESCRIPTION_LIMIT),
                "canonical": "/", "json_ld": [website, {"@context": "https://schema.org", **ctx.organization()}]}
    if path == "/catalog":
        return {"title": ctx.title("Каталог"), "canonical": "/catalog",
                "description": f"Усі категорії й товари {ctx.site} з цінами та наявністю. Доставка Новою поштою."}
    if path == "/blog" and ctx.blog:
        return {"title": ctx.title("Блог"), "canonical": "/blog",
                "description": f"Статті й поради від магазину {ctx.site}."}
    if path == "/contacts":
        return {"title": ctx.title("Контакти та підтримка"), "canonical": "/contacts",
                "description": f"Як звʼязатися з {ctx.site}: телефон, пошта, Telegram і відповіді на часті питання."}
    key = path.strip("/")
    if key in DOCS:
        return {"title": ctx.title(DOCS[key]), "canonical": path,
                "description": f"{DOCS[key]} — {ctx.site}. Умови й порядок обслуговування покупців."}
    return None


def _private(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in PRIVATE)


def _clean(path: str) -> str:
    path = (path or "/").split("?", 1)[0].split("#", 1)[0]
    if len(path) > 1:
        path = path.rstrip("/")
    return path or "/"


async def page_exists(repo, path: str) -> bool:
    """Чи є така сторінка (для nginx auth_request: ні — HTTP 404)."""
    from shop.services.shop_settings import get_shop_settings
    path = _clean(path)
    if _private(path):
        parts = path.split("/")
        if path.startswith("/order"):
            return bool(_ORDER.match(path))
        if path.startswith("/profile"):
            return path in ("/profile", "/profile/orders", "/profile/settings")
        return len(parts) == 2
    if "." in path.rsplit("/", 1)[-1]:
        return True  # статичні файли перевіряє сам сервер статики
    ctx = Context(await get_shop_settings(repo))
    if _static_meta(path, ctx) is not None:
        return True
    if match := _PRODUCT.match(path):
        return await site_product(repo, int(match.group(1))) is not None
    if match := _CATEGORY.match(path):
        return await site_category(repo, int(match.group(1))) is not None
    if ctx.blog and (match := _BLOG_POST.match(path)):
        return await blog_post(repo, match.group(1)) is not None
    return False


async def head_for(repo, path: str) -> str:
    from shop.services.shop_settings import get_shop_settings
    ctx = Context(await get_shop_settings(repo))
    path = _clean(path)
    meta = None
    if _private(path):
        meta = {"title": ctx.title("Кабінет і замовлення"), "noindex": True,
                "description": f"{ctx.site}: сторінка покупця."}
    elif (meta := _static_meta(path, ctx)) is None:
        if match := _PRODUCT.match(path):
            product = await site_product(repo, int(match.group(1)))
            meta = _product_meta(product, ctx) if product else None
        elif match := _CATEGORY.match(path):
            category = await site_category(repo, int(match.group(1)))
            meta = _category_meta(category, ctx) if category else None
        elif ctx.blog and (match := _BLOG_POST.match(path)):
            post = await blog_post(repo, match.group(1))
            meta = _post_meta(post, ctx) if post else None
    if meta is None:
        meta = {"title": ctx.title("Сторінку не знайдено"), "noindex": True,
                "description": "Перевірте адресу або поверніться на головну."}
    return render(meta, ctx)


# ------------------------------------------------------------------ sitemap і robots


def _iso(value) -> str:
    value = _aware(value)
    return value.date().isoformat() if value else ""


async def sitemap(repo) -> str:
    from sqlalchemy import select
    from shop import models as m
    from api.routers.blog import visible_post
    from api.routers.site import CATALOG_LIMIT, _sellable
    from shop.services.shop_settings import get_shop_settings
    ctx = Context(await get_shop_settings(repo))
    if not ctx.origin:
        raise LookupError("Адресу сайту не налаштовано (SITE_DOMAIN)")
    entries: list[tuple[str, str, str]] = []  # (шлях, lastmod, фото)
    for path in ("/", "/catalog", *(["/blog"] if ctx.blog else []), "/contacts", *(f"/{k}" for k in DOCS)):
        entries.append((path, "", ""))
    products = [p for p in await repo.list_products(channel="site", limit=CATALOG_LIMIT) if _sellable(p)]
    with_products = {p.category_id for p in products}
    for category in await repo.list_categories(channel="site"):
        if category.id in with_products:
            entries.append((category_path(category), "", ""))
    for product in products:
        entries.append((product_path(product), _iso(product.updated_at), ctx.absolute(_photo(product))))
    if ctx.blog:
        posts = await repo.s.execute(select(m.BlogPost.slug, m.BlogPost.updated_at).where(*visible_post()))
        entries += [(f"/blog/{slug}", _iso(updated), "") for slug, updated in posts]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
           'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
    for path, lastmod, image in entries:
        item = f"<url><loc>{xml_escape(ctx.url(path))}</loc>"
        if lastmod:
            item += f"<lastmod>{lastmod}</lastmod>"
        if image:
            item += f"<image:image><image:loc>{xml_escape(image)}</image:loc></image:image>"
        out.append(item + "</url>")
    out.append("</urlset>")
    return "\n".join(out) + "\n"


async def robots(repo) -> str:
    from shop.services.shop_settings import get_shop_settings
    ctx = Context(await get_shop_settings(repo))
    # Фото товарів (og:image, sitemap) віддає API — їх дозволяємо явно.
    lines = ["User-agent: *", "Allow: /", "Allow: /api/public/products/", "Disallow: /api/"]
    lines += [f"Disallow: {path}" for path in PRIVATE if path != "/maintenance"]
    if ctx.origin:
        lines += ["", f"Sitemap: {ctx.origin}/sitemap.xml"]
    return "\n".join(lines) + "\n"
