"""HTML сторінки сайту до JavaScript.

nginx вставляє його в #root через SSI (index.html: /__seo_body); React під час
запуску замінює вміст #root. Його бачать пошуковики, прев'ю посилань, покупець
до завантаження скриптів і той, у кого JavaScript вимкнено.

Це не окремий вміст для роботів: ті самі заголовки, тексти, товари, порядок і
посилання, що малює React (website/src/pages), з тих самих джерел — налаштувань
сайту (site._site_config), «Документів» (legal) і каталогу. Класи теж спільні
зі styles.css, тож перший кадр схожий на готову сторінку.

Вікове обмеження: на кожній сторінці є рядок «18+», а діалог підтвердження
(AgeGate) показує React, як і раніше.
"""
from __future__ import annotations

import html

from shop.services import legal, product_specs, seo
from shop.services.seo_text import markdown_html

HOME_PRODUCTS = 8
HOME_CATEGORIES = 12
SOLD_OUT = "Зараз у цьому розділі немає товарів у наявності. Відкрийте товар і залиште запит — повідомимо про надходження."
CHECK_MODEL = "Перед покупкою перевірте, чи підходить картридж саме до вашої моделі."
# Сусідні сторінки довідки — як GROUPS і LABELS у website/src/pages/content.jsx.
DOC_GROUPS = (("delivery", "payment", "returns"), ("offer", "terms", "privacy"))
DOC_LABELS = {"delivery": "Доставка", "payment": "Оплата", "returns": "Повернення", "offer": "Оферта",
              "terms": "Умови", "privacy": "Конфіденційність", "about": "Про магазин"}
INFO_LINKS = (("/catalog", "Каталог"), *((f"/{key}", label) for key, label in DOC_LABELS.items()), ("/contacts", "Контакти"))
BUTTON, BUTTON_PRIMARY = ' class="btn"', ' class="btn primary"'
MONTHS = ("січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня",
          "листопада", "грудня")


def _e(value) -> str:
    return html.escape(str(value or ""), quote=True)


def _a(path: str, label, attributes: str = "") -> str:
    return f'<a href="{_e(path)}"{attributes}>{_e(label)}</a>'


def _crumbs(items) -> str:
    rows = [f"<li>{_a(path, name)}</li>" for name, path in items[:-1]]
    rows.append(f'<li><span aria-current="page">{_e(items[-1][0])}</span></li>')
    return f'<nav class="crumbs" aria-label="Навігаційний ланцюжок"><ol>{"".join(rows)}</ol></nav>'


def _products(products) -> str:
    rows = [f"<li>{_a(seo.product_path(p), p.name)} — {_e(seo._price(p.price))}"
            f'{"" if seo.in_stock(p) else " (немає в наявності)"}</li>' for p in products]
    return f'<ul class="prerender-list">{"".join(rows)}</ul>' if rows else ""


def _links(items) -> str:
    rows = "".join(f"<li>{_a(path, name)}</li>" for name, path in items)
    return f'<ul class="prerender-list">{rows}</ul>' if rows else ""


def _pages(base: str, listing) -> str:
    """Звичайні посилання на сторінки списку — як Pagination у website/src/pages/shop.jsx."""
    if listing.pages < 2:
        return ""
    rows = []
    previous = 0
    for number in seo.page_window(listing.page, listing.pages):
        if number - previous > 1:
            rows.append('<span class="muted" aria-hidden="true">…</span>')
        current = ' aria-current="page"' if number == listing.page else ""
        rows.append(_a(seo.page_path(base, number), number, f' class="chip"{current} aria-label="Сторінка {number}"'))
        previous = number
    return f'<nav class="chips pagination" aria-label="Сторінки списку">{"".join(rows)}</nav>'


def _page(inner: str, config: dict) -> str:
    info = "".join(_a(path, label) + " " for path, label in INFO_LINKS)
    return (f'<main class="wrap prerender" data-prerender="">{inner}'
            f'<nav class="prerender-info" aria-label="Покупцям">{info.strip()}</nav>'
            f'<p class="fine">{config["min_age"]}+ · Продаж лише особам від {config["min_age"]} років. '
            "Вік перевіряється під час отримання.</p></main>")


def _listing(title: str, crumbs: list, listing, base: str, before: str = "", text: str = "") -> str:
    notice = f'<p class="notice">{SOLD_OUT}</p>' if listing.sold_out else ""
    # Текст групи — лише на першій сторінці: інакше кожна ?page=N повторює його.
    about = (f'<section class="card seo-text"><div class="prose">{markdown_html(text, breaks=True)}</div></section>'
             if text.strip() and listing.page == 1 else "")
    return f"{_crumbs(crumbs)}<h1>{_e(title)}</h1>{before}{notice}{_products(listing.items)}{_pages(base, listing)}{about}"


async def _home(repo, config: dict) -> str:
    products = await seo._site_products(repo)
    counts: dict[int, int] = {}
    for p in products:
        counts[p.category_id] = counts.get(p.category_id, 0) + 1
    categories = [c for c in await repo.list_categories(channel="site") if counts.get(c.id)][:HOME_CATEGORIES]
    # Як featured у Home (website/src/pages/shop.jsx): спершу новинки й акції, лише наявні.
    featured = [p for p in sorted(products, key=lambda p: -(bool(p.is_new) + bool(p.is_sale))) if seo.in_stock(p)][:HOME_PRODUCTS]
    out = [f'<section class="card hero"><div><p class="eyebrow">{_e(config["shop_name"])} · {config["min_age"]}+</p>'
           f'<h1>{_e(config["hero_title"])}</h1><p class="muted">{_e(config["hero_text"])}</p>'
           f'<div class="hero-actions">{_a("/catalog", "Перейти до каталогу", BUTTON_PRIMARY)}'
           f'{_a("/delivery", "Доставка й оплата", BUTTON)}</div></div></section>']
    if categories:
        rows = "".join(f"<li>{_a(seo.category_path(c), c.name)} — {counts[c.id]} "
                       f"{seo._plural(counts[c.id], 'позиція', 'позиції', 'позицій')}</li>" for c in categories)
        out.append(f'<section><h2>Категорії</h2><ul class="prerender-list">{rows}</ul></section>')
    if featured:
        out.append(f"<section><h2>Асортимент</h2><div data-nosnippet>{_products(featured)}</div></section>")
    return "".join(out)


def _photo(product) -> str:
    """Основне фото товару: ті самі адреси, що в preload і в <Photo className="big">."""
    from api.routers.site import photo_size
    src = seo._photo(product)
    if not src:
        return ""
    source, srcset = seo.photo_sources(src)
    sizes = f' srcset="{_e(srcset)}" sizes="{_e(seo.BIG_PHOTO_SIZES)}"' if srcset else ""
    # Невідомі розміри — квадрат, як рамка .photo.big; фото вписується в неї цілком.
    width, height = photo_size(product.photo_url) or seo.PHOTO_BOX
    return (f'<div class="photo big"><img src="{_e(source)}"{sizes} alt="{_e(product.image_alt or product.name)}" '
            f'width="{width}" height="{height}" loading="eager" fetchpriority="high" decoding="async" /></div>')


def _specs(product, availability: str) -> str:
    """Таблиця «Характеристики» — ті самі рядки, що в Product (website/src/pages/shop.jsx)."""
    rows = [*product_specs.specs(product), ("Категорія", product.category_name or "—")]
    if product.subcategory_name:
        rows.append(("Підкатегорія", product.subcategory_name))
    rows += [("Артикул", product.sku), ("Наявність", availability)]
    cells = "".join(f"<div><dt>{_e(name)}</dt><dd>{_e(value)}</dd></div>" for name, value in rows)
    return f'<section><h2>Характеристики</h2><dl class="card specs">{cells}</dl></section>'


async def _suggestions(repo, product) -> tuple[str, str]:
    """(добірки, «Схожі позиції») — ті самі товари й порядок, що в Product (website/src/pages/shop.jsx).

    Посилання між товарами видно й до JavaScript; data-nosnippet — як ProductGrid aside.
    """
    def section(title: str, inner: str) -> str:
        return f"<section><h2>{title}</h2><div data-nosnippet>{inner}</div></section>" if inner else ""

    from shop.services import storefront_growth as growth
    together = await growth.together_products(repo, [product.id])
    similar = await seo.similar_products(repo, product, {p.id for p in together})
    matching = await product_specs.companions(repo, product)
    known = {p.id for p in matching["products"]}
    fits = (_links([(c.name, seo.category_path(c)) for c in matching["categories"]]) + _products(matching["products"])
            + (f'<p class="fine">{CHECK_MODEL}</p>' if known else ""))
    return (section("До цього товару", fits) + section("З цим купують", _products([p for p in together if p.id not in known])),
            section("Схожі позиції", _products(similar)))


async def _product(repo, product, config: dict) -> str:
    stock = int(product.stock or 0)
    # Ті самі підписи, що availability() у website/src/core.js.
    tone, label = ("out", "Немає в наявності") if stock <= 0 else ("low", f"Закінчується · {stock} шт.") if stock <= 3 else ("in", "В наявності")
    meta = " · ".join(str(v) for v in (product.category_name, product.subcategory_name, f"Артикул {product.sku}") if v)
    old = f"<s>{_e(seo._price(product.old_price))}</s>" if product.old_price else ""
    extra, similar = await _suggestions(repo, product)
    return (f'{_crumbs(await seo.product_crumbs(repo, product))}<div class="product-page">{_photo(product)}'
            f'<section class="card buy"><span class="meta">{_e(meta)}</span><h1>{_e(product.name)}</h1>'
            f'<span class="stock {tone}">{label}</span>'
            f'<p class="price big">{_e(seo._price(product.price))}{old}</p></section></div>'
            # Товару немає — спершу те, що можна купити замість нього.
            + (similar if stock <= 0 else "") + _specs(product, label)
            + (f'<section><h2>Опис</h2><div class="prose">{markdown_html(product.description, breaks=True)}</div></section>'
               if (product.description or "").strip() else "") + extra + (similar if stock > 0 else ""))


def _date(value) -> str:
    from datetime import datetime
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return ""
    return f"{moment.day} {MONTHS[moment.month - 1]} {moment.year} р."


def _schedule(shipping: dict | None) -> str:
    """Відправки замовлень — той самий текст, що ShippingSchedule (website/src/schedule.jsx)."""
    if not shipping:
        return ""
    ordinals = ("перша", "друга", "третя", "четверта")
    out = ['<section class="shipping-schedule"><h2>Відправки замовлень</h2>']
    for label, slots in (("Будні дні", shipping["weekdays"]), ("Вихідні", shipping["weekend"])):
        if slots:
            rows = [f"відправка — {slots[0]}"] if len(slots) == 1 else [f"{ordinals[i]} відправка — {s}" for i, s in enumerate(slots)]
            out.append(f"<p>{label}:</p><ul>{''.join(f'<li>{_e(row)}</li>' for row in rows)}</ul>")
    weekdays, weekend = shipping["cutoff_weekdays"], shipping["cutoff_weekend"]
    if weekdays or weekend:
        when = (f"до {weekdays} у будні дні ({weekend} у вихідні)" if weekdays and weekend
                else f"до {weekdays} у будні дні" if weekdays else f"до {weekend} у вихідні")
        out.append(f"<p>Усі замовлення, підтверджені {_e(when)}, відправляються в день замовлення.</p>")
    return "".join(out) + "</section>"


async def _document(repo, key: str, shop, config: dict) -> str:
    document = await legal.read(repo, key)
    group = next((g for g in DOC_GROUPS if key in g), ())
    chips = "".join(_a(f"/{k}", DOC_LABELS[k], ' class="chip"' + (' aria-current="page"' if k == key else "")) for k in group)
    updated = _date(document["updated_at"])
    return (_crumbs([seo.HOME, (document["title"], f"/{key}")])
            + (f'<nav class="chips" aria-label="Інші сторінки довідки">{chips}</nav>' if chips else "")
            + f'<article class="card article"><h1>{_e(document["title"])}</h1>'
            + (_schedule(config["shipping"]) if key == "delivery" else "")
            + f'<div class="prose">{markdown_html(legal.render(document, shop))}</div>'
            + (f'<p class="fine">Оновлено {updated}</p>' if updated else "") + "</article>")


def _contacts(config: dict) -> str:
    c = config["contacts"]
    rows = []
    if c["phone"]:
        number = "".join(ch for ch in c["phone"] if ch.isdigit() or ch == "+")
        rows.append(("Телефон", _a(f"tel:{number}", c["phone"])))
    if c["email"]:
        rows.append(("Пошта", _a(f"mailto:{c['email']}", c["email"])))
    if c["hours_lines"]:
        rows.append(("Графік підтримки", "<br />".join(_e(line) for line in c["hours_lines"])))
    if c["address"]:
        rows.append(("Адреса для листування", _e(c["address"])))
    details = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in rows)
    outside = ' rel="noopener noreferrer"'
    links = [_a(url, label, outside) for url, label in ((c["bot"], "Написати в Telegram"), (c["miniapp"], "Відкрити Mini App"),
                                                        (c["instagram"], "Instagram"), (c["telegram_channel"], "Telegram-канал"))
             if str(url or "").startswith("https://")]
    faq = "".join(f"<h3>{_e(item['q'])}</h3><p>{_e(item['a'])}</p>" for item in config["faq"])
    return (f'{_crumbs([seo.HOME, ("Контакти", "/contacts")])}<h1>Контакти та підтримка</h1>'
            f'<section class="card"><h2>Звʼязок</h2><dl class="specs plain">{details}</dl>'
            + (f"<p>{' · '.join(links)}</p>" if links else "") + "</section>"
            + _schedule(config["shipping"]) + f'<section class="card"><h2>Часті питання</h2>{faq}</section>')


async def body_for(repo, raw_path: str) -> str:
    """HTML для адреси або порожньо (кабінет, пошук, неіснуюча сторінка)."""
    from api.routers.site import _site_config
    from shop.services.shop_settings import get_shop_settings
    path = seo._clean(raw_path)
    if seo._private(path):
        return ""
    shop = await get_shop_settings(repo)
    config = _site_config(shop)
    key = path.strip("/")
    if path == "/":
        return _page(await _home(repo, config), config)
    if path == "/contacts":
        return _page(_contacts(config), config)
    if key in seo.DOCS:
        return _page(await _document(repo, key, shop, config), config)
    if match := seo._PRODUCT.match(path):
        product = await seo.site_product(repo, int(match.group(1)))
        return _page(await _product(repo, product, config), config) if product else ""
    if path != "/catalog" and not path.startswith("/catalog/"):
        return ""
    goods = await seo._site_products(repo)
    if not (found := await seo.list_page(repo, path, goods)):
        return ""
    base, category, sub, products = found
    if not (listing := seo._listing_for(raw_path, products)):
        return ""
    if category is None:
        categories = [(c.name, seo.category_path(c)) for c in await repo.list_categories(channel="site")
                      if any(p.category_id == c.id for p in products)]
        return _page(_listing("Каталог", [seo.HOME, seo.CATALOG], listing, base, _links(categories)), config)
    used = {p.subcategory_id for p in goods if p.subcategory_id and p.category_id == category.id}
    chips = [(s.name, seo.subcategory_path(category, s)) for s in await repo.list_subcategories(channel="site")
             if s.category_id == category.id and s.id in used]
    crumbs = [seo.HOME, seo.CATALOG, (category.name, seo.category_path(category))]
    if sub is None:
        return _page(_listing(category.name, crumbs, listing, base, _links(chips), category.description or ""), config)
    # Бренд без власного тексту показує текст категорії — як Category на сайті.
    text = sub.description if (sub.description or "").strip() else category.description
    return _page(_listing(sub.name, [*crumbs, (sub.name, base)], listing, base, _links(chips), text or ""), config)
