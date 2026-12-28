"""Автоматичний SEO-аудит сайту для панелі (сторінка «SEO»).

Перевіряє те, що Google прямо називає в настановах (Search Essentials,
«SEO Starter Guide», настанови щодо title, сніпетів і структурованих даних),
на реальних даних магазину — тих самих, з яких seo.py складає теги:

- унікальні заголовки й описи сторінок (дублікати Google склеює або
  переписує сам);
- заголовки, які пошук обріже;
- тонкий вміст: короткі описи товарів, категорії й бренди без тексту;
- внутрішні посилання в текстах, що ведуть на 404 чи стару адресу;
- товари, що активні в магазині, але не потрапляють на сайт;
- налаштування: адреса сайту, підтвердження Search Console, контакти
  організації для структурованих даних.

Нічого не змінює — лише рахує й підказує, що виправити і де.
"""
from __future__ import annotations

import re
from collections import defaultdict

from shop.services import seo
from shop.services.seo_text import plain

THIN_PRODUCT = 300        # символів опису: менше — сторінка «тонка» поруч із конкурентами
THIN_GROUP = 300          # символів тексту категорії чи субкатегорії
LIMIT = 50                # рядків у кожній перевірці: досить, щоб почати, і не важко для панелі
_LINK = re.compile(r"\[([^\]]+)\]\((/[^)\s]*)\)")


def _check(key: str, level: str, title: str, hint: str, items: list[dict]) -> dict:
    return {"key": key, "level": level, "title": title, "hint": hint, "count": len(items), "items": items[:LIMIT]}


def _product_item(p, detail: str = "") -> dict:
    return {"label": p.name, "href": f"/catalog/products/{p.id}", "url": seo.product_path(p), "detail": detail}


def _duplicates(rows: list[tuple[str, dict]]) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for value, item in rows:
        if value:
            groups[value.casefold()].append(item)
    out = []
    for items in groups.values():
        if len(items) > 1:
            for item in items:
                out.append({**item, "detail": f"Однаково ще в {len(items) - 1}: " + ", ".join(i["label"] for i in items if i is not item)[:160]})
    return out


async def audit(repo) -> dict:
    from api.routers.site import site_products
    from shop.services.product_quality import ISSUES, site_issues
    from shop.services.shop_settings import get_shop_settings

    shop = await get_shop_settings(repo)
    ctx = seo.Context(shop)
    products = await site_products(repo)
    categories = await repo.list_categories(channel="site")
    subcategories = await repo.list_subcategories(channel="site")
    checks: list[dict] = []

    # --- налаштування
    setup = []
    if not ctx.origin:
        setup.append({"label": "Адреса сайту не задана", "href": "/settings", "detail": "Без неї немає canonical, sitemap і структурованих даних."})
    if not ctx.verification:
        setup.append({"label": "Немає тегу Google Search Console", "href": "/settings",
                       "detail": "Якщо домен підтверджено TXT-записом у DNS (Cloudflare), тег не потрібен. "
                                 "Інакше вставте content тегу google-site-verification: так видно індексацію, помилки й запити."})
    if not (shop.seller_phone or shop.seller_email):
        setup.append({"label": "Немає телефону чи пошти продавця", "href": "/settings",
                      "detail": "Потрібні для контактів організації (ContactPoint) у структурованих даних."})
    if not (shop.instagram_url or shop.telegram_channel_url):
        setup.append({"label": "Немає посилань на соцмережі", "href": "/settings",
                      "detail": "Instagram чи Telegram-канал (sameAs) допомагають Google впізнати магазин як бренд."})
    checks.append(_check("setup", "error" if not ctx.origin else "warn", "Налаштування сайту для пошуку",
                         "Робиться один раз у налаштуваннях.", setup))

    # --- товари
    titles = [(seo.product_title(p, ctx), _product_item(p)) for p in products]
    descriptions = [(seo.product_description(p), _product_item(p)) for p in products]
    checks.append(_check("duplicate_titles", "error", "Однакові заголовки товарів",
                         "Google показує й ранжує сторінки з унікальним title. Додайте смак, обʼєм, міцність у назву або задайте SEO-заголовок.",
                         _duplicates(titles)))
    checks.append(_check("duplicate_descriptions", "warn", "Однакові описи для пошуку",
                         "Сніпет береться з SEO-опису або початку опису. Почніть опис з того, чим саме цей товар відрізняється.",
                         _duplicates(descriptions)))
    long_titles = [_product_item(p, f"{len(t)} симв.: «{t[:90]}»") for p in products
                   if len(t := seo.product_title(p, ctx)) > seo.TITLE_LIMIT]
    checks.append(_check("long_titles", "info", "Задовгі заголовки товарів",
                         f"Сама назва довша за {seo.TITLE_LIMIT} символів, і пошук сховає її кінець. Головне — на початок або задайте коротший SEO-заголовок.", long_titles))
    thin = [_product_item(p, f"{len(plain(p.description, markdown=True))} симв.") for p in products
            if len(plain(p.description, markdown=True)) < THIN_PRODUCT]
    checks.append(_check("thin_products", "warn", "Короткі описи товарів",
                         f"Менше {THIN_PRODUCT} символів. Корисний опис (смак, міцність, обʼєм, сумісність, як користуватися) — головне, що Google оцінює на сторінці товару.",
                         thin))
    no_photo = [_product_item(p) for p in products if not seo._photo(p)]
    checks.append(_check("no_photo", "warn", "Товари без фото", "Фото — у Google Картинках, у сніпеті й у прев'ю посилань.", no_photo))

    # Активні в магазині, але не на сайті (немає фото, опису, категорії…) — втрачені сторінки.
    hidden = []
    for p in await repo.list_products(only_active=True, limit=5000):
        issues = site_issues(p)
        if issues:
            hidden.append({"label": p.name, "href": f"/catalog/products/{p.id}", "detail": "; ".join(ISSUES.get(i, i) for i in issues)})
    checks.append(_check("not_on_site", "warn", "Активні товари, яких немає на сайті",
                         "Бот і Mini App їх показують, а сайт — ні, тож Google їх не знайде.", hidden))

    # --- категорії й субкатегорії
    by_category = defaultdict(list)
    for p in products:
        by_category[p.category_id].append(p)
    groups_thin = []
    for c in categories:
        if c.id in by_category and len(plain(c.description, markdown=True)) < THIN_GROUP:
            groups_thin.append({"label": c.name, "href": "/catalog", "url": seo.category_path(c),
                                "detail": "Категорія: " + ("немає тексту" if not (c.description or "").strip() else "текст короткий")})
    for s in subcategories:
        parent = next((c for c in categories if c.id == s.category_id), None)
        own = [p for p in by_category.get(s.category_id, ()) if p.subcategory_id == s.id]
        if parent and own and len(plain(s.description, markdown=True)) < THIN_GROUP:
            groups_thin.append({"label": f"{parent.name} › {s.name}", "href": "/catalog",
                                "url": seo.subcategory_path(parent, s), "detail": f"Субкатегорія, {len(own)} поз.: немає власного тексту"})
    checks.append(_check("thin_groups", "warn", "Категорії й бренди без тексту",
                         f"Сторінки категорій і субкатегорій збирають найбільше запитів («elf bar купити»). Текст від {THIN_GROUP} символів: що це, чим відрізняються моделі, як обрати.",
                         groups_thin))

    # --- биті й застарілі внутрішні посилання в текстах
    texts = [(p.name, f"/catalog/products/{p.id}", p.description) for p in products]
    texts += [(c.name, "/catalog", c.description) for c in categories]
    texts += [(s.name, "/catalog", s.description) for s in subcategories]
    broken, seen = [], {}
    for name, href, text in texts:
        for label, link in _LINK.findall(text or ""):
            if link not in seen:
                seen[link] = await seo.resolve(repo, link)
            exists, moved = seen[link]
            if not exists:
                broken.append({"label": name, "href": href, "detail": f"«{label}» → {link}: сторінки немає (404)"})
            elif moved:
                broken.append({"label": name, "href": href, "detail": f"«{label}» → {link}: стара адреса, правильна {moved.removeprefix(ctx.origin)}"})
    checks.append(_check("links", "error", "Биті й застарілі посилання в текстах",
                         "Посилання на неіснуючі сторінки марнують бюджет сканування; на старі — проходять зайву переадресацію.",
                         broken))

    # --- що бачить Google
    sitemap = {"products": len(products), "categories": sum(1 for c in categories if c.id in by_category),
               "subcategories": sum(1 for s in subcategories if any(p.subcategory_id == s.id for p in by_category.get(s.category_id, ())))}
    weights = {"error": 10, "warn": 3, "info": 0}
    penalty = sum(weights[c["level"]] * min(c["count"], 5) for c in checks)
    return {"score": max(0, 100 - penalty), "site_url": ctx.origin, "sitemap": sitemap,
            "sitemap_url": ctx.url("/sitemap.xml"), "checks": checks}
