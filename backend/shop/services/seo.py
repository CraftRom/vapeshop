"""SEO сайту Vaporka: теги <head> на сервері, sitemap.xml і robots.txt.

Сайт — SPA: кожна адреса віддає той самий index.html, тож пошуковики й
прев'ю в месенджерах без JavaScript бачили б один заголовок на всі товари.
Як і в ACCORD NICHE, nginx сайту підставляє через SSI фрагмент <head> для
запитаної адреси (head_for), а через auth_request питає, чи сторінка існує
(page_exists): невідомий товар чи стаття отримують справжній HTTP 404.

Правила:
- один товар — одна адреса /product/<id>-<slug>; canonical завжди з
  чинним slug назви, тож старі посилання не плодять дублікатів;
- категорія — /catalog/<id>-<slug>; фільтри (?sub=, ?sort=) не canonical;
- списки мають сторінки ?page=2…: по PAGE_SIZE товарів, власний canonical,
  title й опис; ?page=1 — 301 на адресу без параметра, зайва сторінка — 404;
- заголовки й описи — завершені фрази без «…» (seo_text.py) і відповідають
  наявності: товар, якого немає, не «купити»;
- кошик, оформлення, кабінет, пошук — noindex;
- лише опубліковані на сайті й заповнені товари (product_quality);
- вимкнений у налаштуваннях блог не існує ні в тегах, ні в sitemap;
- стаття з позначкою noindex доступна за посиланням, але не індексується
  й не потрапляє в sitemap, RSS та IndexNow;
- пошук усередині каталогу чи блогу (?q=) — noindex без canonical.

Sitemap, як і в ACCORD: /sitemap.xml — індекс розділів pages, products і blog.
Розділи будуються з бази й кешуються, доки не зміниться вміст (збереження
каталогу й блогу викликають invalidate()), не настане час наступної
запланованої статті або не мине 10 хвилин — що станеться раніше.

Усе екранується; JSON-LD не може закрити свій <script>.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import time
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import format_datetime
from urllib.parse import parse_qs, quote, urlsplit
from weakref import WeakKeyDictionary
from xml.sax.saxutils import escape as xml_escape

from shop.services import seo_text as phrases
from shop.services.legal import TITLES as DOC_TITLES
from shop.services.product_specs import specs as product_specs

log = logging.getLogger(__name__)
TITLE_LIMIT = 70
LOGO_PATH = "/icon-512.png"
DESCRIPTION_LIMIT = 160
# Свій SEO-опис із панелі лишається цілим: довжину поля вже обмежує схема (api/schemas.py).
OWN_DESCRIPTION_LIMIT = 300
HOME, CATALOG = ("Головна", "/"), ("Каталог", "/catalog")

TRANSLIT = {"а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ie", "ж": "zh",
            "з": "z", "и": "y", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n",
            "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
            "ч": "ch", "ш": "sh", "щ": "shch", "ь": "", "ю": "iu", "я": "ia", "ʼ": "", "'": ""}

# Адреси SPA (website/src/App.jsx). Службові — існують, але не індексуються.
PRIVATE = ("/search", "/favorites", "/cart", "/checkout", "/order", "/login", "/profile", "/review", "/maintenance")
# Назви ті самі, що H1 і хлібні крихти сторінки (legal.TITLES): title, JSON-LD і вміст збігаються.
DOCS = {key: DOC_TITLES[key] for key in ("about", "delivery", "payment", "returns", "offer", "terms", "privacy")}
# Про що сторінка — без умов і цифр: їх власник змінює в панелі.
DOC_DESCRIPTIONS = {
    "about": "Про магазин {site}: асортимент, оформлення замовлень, доставка й контакти. Лише для повнолітніх покупців.",
    "delivery": "Доставка замовлень {site} по Україні: способи, строки, вартість і відстеження посилки.",
    "payment": "Оплата замовлень у {site}: доступні способи, комісії та порядок розрахунку.",
    "returns": "Повернення та обмін у {site}: товар належної й неналежної якості, строки та повернення коштів.",
    "offer": "Публічна оферта {site}: вікові обмеження, ціни, оформлення, оплата, доставка й повернення.",
    "terms": "Правила користування сайтом {site}: доступ для повнолітніх, інформація на сайті та обліковий запис.",
    "privacy": "Політика конфіденційності {site}: які дані збираємо, кому передаємо та які права ви маєте.",
}
# Бренд для JSON-LD: окремого поля в картці немає, тож беремо його з назви товару. Рядок
# «Бренд: …» в описі важливіший — так новий бренд працює без зміни коду.
BRANDS = ("Elf Bar", "Elf Liq", "Vaporesso", "Vozol", "Rifbar", "Chaser", "Elix", "Airis")
_BRAND_NAME = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, BRANDS)) + r")(?!\w)", re.I)
_BRAND_LINE = re.compile(r"^[^\w\n]*Бренд[^\w\n]*:[^\w\n]*(\w[^\n:]{0,59}?)[\s.;*]*$", re.I | re.M)
_PRODUCT = re.compile(r"^/product/([1-9][0-9]{0,9})(?:-[a-z0-9-]{0,80})?$")
_CATEGORY = re.compile(r"^/catalog/([1-9][0-9]{0,9})(?:-[a-z0-9-]{0,80})?$")
# Субкатегорія (бренд, лінійка) — власна сторінка всередині категорії.
_SUBCATEGORY = re.compile(r"^/catalog/([1-9][0-9]{0,9})(?:-[a-z0-9-]{0,80})?/([1-9][0-9]{0,9})(?:-[a-z0-9-]{0,80})?$")
_BLOG_POST = re.compile(r"^/blog/([^/]{1,180})$")
_ORDER = re.compile(r"^/order/[0-9]{1,12}$")
_VERIFICATION = re.compile(r"^[A-Za-z0-9_-]{20,100}$")
BLOG_RSS_PATH = "/blog/rss.xml"
RSS_ITEMS = 30
# Товарів на сторінці списку — як PAGE_SIZE у website/src/pages/shop.jsx.
PAGE_SIZE = 24
_PAGE = re.compile(r"^[1-9][0-9]{0,4}$")
# Фільтри й сортування рахує браузер: такі адреси — варіанти списку, canonical — сам список.
_FILTERS = ("sort", "min", "max", "stock", "new", "sale", "sub")
# Пошук усередині списків — тонкі дублікати: посилання читаємо, сторінку не індексуємо.
_SEARCHABLE = ("/catalog", "/blog")


def slugify(text) -> str:
    """Те саме, що slug() у website/src/core.js: адреси сайту й canonical збігаються."""
    raw = "".join(TRANSLIT.get(c, c) for c in str(text or "").lower())
    return re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:60]


def product_path(product) -> str:
    return f"/product/{product.id}-{slugify(product.name)}"


def category_path(category) -> str:
    return f"/catalog/{category.id}-{slugify(category.name)}"


def subcategory_path(category, subcategory) -> str:
    return f"{category_path(category)}/{subcategory.id}-{slugify(subcategory.name)}"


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

    def title(self, *variants: str) -> str:
        """Перший варіант, що вміщується разом із назвою сайту, інакше — без неї. Нічого не обрізає."""
        named = [v if self.site.casefold() in v.casefold() else f"{v} | {self.site}" for v in variants]
        return phrases.fit(TITLE_LIMIT, *(option for pair in zip(named, variants) for option in pair))

    def organization(self) -> dict:
        """Магазин для панелі знань Google: OnlineStore (підтип Organization), логотип, контакти, соцмережі."""
        shop = self.shop
        data = {"@type": "OnlineStore", "name": self.site}
        if self.origin:
            data.update({"@id": self.origin + "/#organization", "url": self.origin + "/",
                         # Google: логотип від 112×112 у форматі, який індексує Google Картинки.
                         "logo": {"@type": "ImageObject", "url": self.origin + LOGO_PATH, "width": 512, "height": 512}})
        phone, email = (getattr(shop, "seller_phone", "") or "").strip(), (getattr(shop, "seller_email", "") or "").strip()
        if phone or email:
            point = {"@type": "ContactPoint", "contactType": "customer support", "areaServed": "UA", "availableLanguage": ["uk"]}
            if phone:
                point["telephone"] = phone
            if email:
                point["email"] = email
            data["contactPoint"] = point
        same = [u.strip() for u in (getattr(shop, "instagram_url", ""), getattr(shop, "telegram_channel_url", ""))
                if (u or "").strip().startswith("https://")]
        if same:
            data["sameAs"] = same
        return data

    def publisher(self) -> dict:
        """Посилання на Organization головної, щоб пошуковик склеїв їх в одну сутність."""
        return {"@id": self.origin + "/#organization"} if self.origin else self.organization()

    @property
    def fingerprint(self) -> tuple:
        """Від чого залежать sitemap і RSS, крім вмісту бази."""
        return self.origin, self.blog, self.site

    def breadcrumbs(self, *items: tuple[str, str]) -> dict:
        return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, **({"item": self.url(path)} if self.origin else {})}
            for i, (name, path) in enumerate(items, 1)]}


# Як Photo/responsive() у website/src/ui.jsx для великого фото товару (className="big"):
# preload має збігатися з <img> до символу, інакше браузер завантажить фото двічі.
_MEDIA = re.compile(r"^/media/((?:(?:products|categories|blog|broadcasts|promo|site|other)/)?[A-Za-z0-9_-]+\.(?:png|jpe?g|webp|gif))$", re.I)
PHOTO_WIDTHS = (320, 480, 640, 960, 1600)
BIG_PHOTO_SIZES = "(max-width: 900px) calc(100vw - 24px), min(calc(100vw - 512px), 930px)"
# Фото картки в сітці товарів (SIZES[''] в ui.jsx) — для першої картки категорії.
CARD_PHOTO_SIZES = "(max-width: 900px) calc(50vw - 40px), (max-width: 1200px) calc(33vw - 50px), min(calc(25vw - 50px), 310px)"


# Рамка фото на сайті квадратна (.photo у styles.css): розміри за замовчуванням для <img>.
PHOTO_BOX = (960, 960)


def photo_sources(src: str) -> tuple[str, str]:
    """(src, srcset) як responsive() у ui.jsx; для чужих адрес і фото з Telegram srcset порожній."""
    if not (media := _MEDIA.match(src)):
        return src, ""
    base = "/api/public/media/" + media.group(1)
    return base + "?w=960", ", ".join(f"{base}?w={w} {w}w" for w in PHOTO_WIDTHS)


def preload_photo(src: str, sizes: str = BIG_PHOTO_SIZES) -> str:
    """<link rel=preload> для фото першого екрана: браузер почне качати його ще до JS."""
    if not src:
        return ""
    e = lambda value: html.escape(str(value), quote=True)
    source, srcset = photo_sources(src)
    if srcset:
        return (f'<link rel="preload" as="image" href="{e(source)}" imagesrcset="{e(srcset)}" '
                f'imagesizes="{e(sizes)}" fetchpriority="high" />')
    if src.startswith("/") and not src.startswith("//"):
        return f'<link rel="preload" as="image" href="{e(src)}" fetchpriority="high" />'
    return ""  # чужий хост: preload без preconnect мало що дає, а CSP може його не пустити


def render(meta: dict, ctx: Context) -> str:
    e = lambda value: html.escape(str(value), quote=True)
    tags = [f"<title>{e(meta['title'])}</title>",
            f'<meta name="description" content="{e(meta["description"])}" />',
            '<meta name="robots" content="noindex, follow" />' if meta.get("noindex") else
            '<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1" />']
    if preload := preload_photo(meta.get("preload_image", ""), meta.get("preload_sizes", BIG_PHOTO_SIZES)):
        tags.append(preload)
    if ctx.verification:
        tags.append(f'<meta name="google-site-verification" content="{e(ctx.verification)}" />')
    canonical = ctx.url(meta["canonical"]) if meta.get("canonical") is not None else ""
    if canonical:
        tags += [f'<link rel="canonical" href="{e(canonical)}" />',
                 f'<link rel="alternate" hreflang="uk" href="{e(canonical)}" />',
                 f'<link rel="alternate" hreflang="x-default" href="{e(canonical)}" />',
                 f'<meta property="og:url" content="{e(canonical)}" />']
    if ctx.blog and ctx.origin:
        tags.append(f'<link rel="alternate" type="application/rss+xml" title="{e("Блог " + ctx.site)}" '
                    f'href="{e(ctx.url(BLOG_RSS_PATH))}" />')
    tags += [f'<meta property="og:site_name" content="{e(ctx.site)}" />',
             f'<meta property="og:type" content="{e(meta.get("type", "website"))}" />',
             f'<meta property="og:title" content="{e(meta.get("og_title") or meta["title"])}" />',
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
    from api.routers.site import site_product as visible
    return await visible(repo, product_id)


async def site_category(repo, category_id: int):
    """Категорія, видима на сайті. За ключем: list_categories рахує товари кожної групи."""
    category = await repo.get_category(category_id)
    return category if category and category.is_active and category.show_on_site else None


async def _site_sub(repo, category_id: int, subcategory_id: int | None):
    """Видима субкатегорія саме цієї (уже перевіреної) категорії або None."""
    sub = await repo.get_subcategory(subcategory_id) if subcategory_id else None
    return sub if sub and sub.is_active and sub.show_on_site and sub.category_id == category_id else None


async def site_subcategory(repo, category_id: int, subcategory_id: int, everything: list | None = None):
    """(категорія, субкатегорія, товари) сторінки субкатегорії або None.

    Сторінка існує, лише коли і категорія, і субкатегорія показуються на сайті,
    субкатегорія належить саме цій категорії й має хоч один товар на сайті —
    як і чипи на сайті (website/src/pages/shop.jsx: Category).
    """
    category = await site_category(repo, category_id)
    if category is None:
        return None
    sub = await _site_sub(repo, category_id, subcategory_id)
    if sub is None:
        return None
    everything = await _site_products(repo) if everything is None else everything
    products = [p for p in everything if p.subcategory_id == sub.id and p.category_id == category_id]
    return (category, sub, products) if products else None


async def list_page(repo, path: str, everything: list | None = None):
    """(адреса, категорія, субкатегорія, товари) каталогу, категорії чи субкатегорії або None.

    Спільне для тегів, HTML і перевірки адреси, щоб кількість сторінок ?page=N скрізь збігалася.
    everything — уже прочитані товари сайту, щоб не читати їх двічі.
    """
    if path == "/catalog":
        return "/catalog", None, None, await _site_products(repo) if everything is None else everything
    if match := _SUBCATEGORY.match(path):
        found = await site_subcategory(repo, int(match.group(1)), int(match.group(2)), everything)
        return (subcategory_path(found[0], found[1]), *found) if found else None
    if match := _CATEGORY.match(path):
        category = await site_category(repo, int(match.group(1)))
        if category is None:
            return None
        everything = await _site_products(repo) if everything is None else everything
        products = [p for p in everything if p.category_id == category.id]
        return category_path(category), category, None, products
    return None


async def blog_post(repo, slug: str):
    from fastapi import HTTPException
    from api.routers.blog import get_post
    try:
        return await get_post(repo, slug=slug, published=True)
    except HTTPException:
        return None


def in_stock(product) -> bool:
    return int(product.stock or 0) > 0


def product_brand(product) -> str:
    """Бренд товару або порожньо. Субкатегорію не враховуємо: у ній бувають товари іншого бренду."""
    if (line := _BRAND_LINE.search(product.description or "")) and not phrases.is_placeholder(line.group(0)):
        return phrases.plain(line.group(1), markdown=True)
    if found := _BRAND_NAME.search(product.name or ""):
        return next(b for b in BRANDS if b.casefold() == found.group(1).casefold())
    return ""


SIMILAR_LIMIT = 4


async def similar_products(repo, product, exclude=()) -> list:
    """«Схожі позиції» — той самий відбір і порядок, що similarProducts у website/src/rating.jsx."""
    return await repo.similar_products(product, exclude, SIMILAR_LIMIT) if product.category_id else []


def product_description(product) -> str:
    """Свій SEO-опис або «назва: ціна й наявність» і перші цілі речення опису."""
    available = in_stock(product)
    # Власний текст «купуйте…» для товару, якого немає, неправдивий: діє автоматичний.
    if (product.seo_description and (available or not phrases.sells(product.seo_description))
            and (own := phrases.summary(product.seo_description, OWN_DESCRIPTION_LIMIT))):
        return own
    name = phrases.once(product.name)
    text = phrases.without_name(phrases.prose(product.description), name)
    if available:
        price = _price(product.price)
        # Довга назва лишає в заголовку «ціна» замість «купити за»: тоді це слово — в описі.
        lead = f"ціна {price}" if len(_buy_title(name, price)) <= TITLE_LIMIT else f"купити за {price}"
        return phrases.compose(f"{name}: {lead}, є в наявності.", text, DESCRIPTION_LIMIT,
                               "Доставка Новою поштою по Україні.")
    text = " ".join(s for s in phrases.sentences(text) if not phrases.sells(s))
    return phrases.compose(f"{name}: зараз немає в наявності.", text, DESCRIPTION_LIMIT,
                           "Залиште запит — повідомимо про надходження.")


def _buy_title(name: str, price: str) -> str:
    return f"{name} — купити за {price}"


def product_title(product, ctx: Context) -> str:
    """Заголовок товару: найповніший варіант, що вміщується, і завжди з цілою назвою."""
    available = in_stock(product)
    if product.seo_title and (available or not phrases.sells(product.seo_title)):
        return ctx.title(product.seo_title)
    name = phrases.once(product.name)
    if not available:
        return ctx.title(f"{name} — немає в наявності", name)
    price = _price(product.price)
    return ctx.title(_buy_title(name, price), f"{name} — ціна {price}", name)


REVIEWS_IN_LD = 5


async def _reviews(repo, product) -> tuple[dict, list]:
    """Оцінка й останні схвалені відгуки — для AggregateRating/Review у JSON-LD."""
    if product is None or not hasattr(repo, "s"):
        return {"count": 0}, []
    from shop.services import storefront_growth as growth
    try:
        summary = await growth.rating_summary(repo.s, product.id)
        items = await growth.approved_reviews(repo.s, product.id, limit=REVIEWS_IN_LD) if summary["count"] else []
    except Exception:  # відгуки — прикраса сніпета, не причина віддати порожній <head>
        log.warning("SEO: не вдалося прочитати відгуки товару %s", product.id, exc_info=True)
        return {"count": 0}, []
    return summary, items


async def product_crumbs(repo, product) -> list[tuple[str, str]]:
    """Крихти товару — одні й ті самі для JSON-LD і HTML сторінки (і як у Product на сайті).

    Рівень категорії й субкатегорії є, лише коли їхня сторінка справді існує.
    """
    crumbs = [HOME, CATALOG]
    category = await site_category(repo, product.category_id) if product.category_id else None
    if category:
        crumbs.append((category.name, category_path(category)))
        # Бренд/лінійка: сторінка субкатегорії — найсильніше внутрішнє посилання з товару.
        sub = await _site_sub(repo, category.id, product.subcategory_id)
        if sub:
            crumbs.append((sub.name, subcategory_path(category, sub)))
    return crumbs + [(product.name, product_path(product))]


def _product_meta(product, ctx: Context, crumbs: list, reviews: tuple[dict, list] | None = None) -> dict:
    path = product_path(product)
    available = in_stock(product)
    photo = _photo(product)
    offer = {"@type": "Offer", "price": _money(product.price), "priceCurrency": "UAH",
             "availability": "https://schema.org/" + ("InStock" if available else "OutOfStock"),
             "itemCondition": "https://schema.org/NewCondition",
             "seller": {"@type": "Organization", "name": ctx.site, **ctx.publisher()}}
    if ctx.origin:
        offer["url"] = ctx.url(path)
    data = {"@context": "https://schema.org", "@type": "Product", "name": product.name,
            "sku": product.sku, "description": phrases.summary(product.description, 5000, markdown=True)
            or product_description(product), "offers": offer}
    if ctx.origin:
        data.update({"@id": ctx.url(path) + "#product", "url": ctx.url(path)})
    group = product.subcategory_name or product.category_name
    if group:
        data["category"] = group
    if brand := product_brand(product):
        data["brand"] = {"@type": "Brand", "name": brand}
    if rows := [row for row in product_specs(product) if row[0] != "Бренд"]:
        data["additionalProperty"] = [{"@type": "PropertyValue", "name": name, "value": value} for name, value in rows]
    if photo and ctx.absolute(photo):
        data["image"] = [ctx.absolute(photo)]
    summary, items = reviews or ({"count": 0}, [])
    if summary.get("count"):
        # Лише схвалені відгуки покупців, які видно на сторінці товару (вимога Google).
        data["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": summary["average"],
                                   "reviewCount": summary["count"], "bestRating": 5, "worstRating": 1}
        data["review"] = [{"@type": "Review", "author": {"@type": "Person", "name": r.author or "Покупець"},
                           "datePublished": _aware(r.created_at).date().isoformat() if r.created_at else None,
                           "reviewRating": {"@type": "Rating", "ratingValue": r.rating, "bestRating": 5},
                           **({"reviewBody": phrases.summary(r.text, 1000)} if r.text else {})} for r in items]
        for review in data["review"]:
            if review["datePublished"] is None:
                review.pop("datePublished")
    return {"title": product_title(product, ctx),
            "description": product_description(product),
            "canonical": path, "type": "product", "image": photo, "preload_image": photo,
            "image_alt": product.image_alt or product.name,
            "og_extra": [("product:price:amount", _money(product.price)), ("product:price:currency", "UAH"),
                         ("product:availability", "in stock" if available else "out of stock"),
                         ("product:condition", "new")],
            "json_ld": [data, ctx.breadcrumbs(*crumbs)]}


class Listing:
    """Одна сторінка списку товарів: той самий порядок і ті самі PAGE_SIZE позицій, що показує сайт."""

    def __init__(self, products, page: int = 1):
        # Наявні — першими, як у Listing (website/src/pages/shop.jsx).
        self.products = sorted(products, key=lambda p: not in_stock(p))
        self.pages = max(1, -(-len(self.products) // PAGE_SIZE))
        self.page = page
        self.start = (page - 1) * PAGE_SIZE
        self.items = self.products[self.start:self.start + PAGE_SIZE]

    @property
    def total(self) -> int:
        return len(self.products)

    @property
    def available(self) -> int:
        return sum(1 for p in self.products if in_stock(p))

    @property
    def sold_out(self) -> bool:
        return bool(self.products) and not self.available

    def path(self, base: str) -> str:
        return page_path(base, self.page)


def page_path(base: str, page: int) -> str:
    return base if page <= 1 else f"{base}?page={page}"


def page_window(page: int, pages: int) -> list[int]:
    """Номери для навігації: до 12 — усі, інакше краї та сусіди поточної (pageWindow у shop.jsx)."""
    if pages <= 12:
        return list(range(1, pages + 1))
    return sorted({1, 2, pages - 1, pages, *range(max(1, page - 2), min(pages, page + 2) + 1)})


def _page_number(raw: str) -> int | None:
    """Номер сторінки з адреси; None — такої сторінки не буває (?page=0, ?page=abc)."""
    values = parse_qs(raw.split("?", 1)[1].split("#", 1)[0], keep_blank_values=True).get("page") if "?" in raw else None
    if not values or not values[0]:
        return 1
    return int(values[0]) if _PAGE.fullmatch(values[0]) else None


def _filtered(raw: str) -> bool:
    query = parse_qs(raw.split("?", 1)[1].split("#", 1)[0]) if "?" in raw else {}
    return any(key in query for key in _FILTERS)


def _collection(ctx: Context, base: str, name: str, listing: Listing, crumbs: list) -> list[dict]:
    """CollectionPage зі списком товарів цієї сторінки (ItemList) і хлібні крихти."""
    json_ld = []
    if ctx.origin:
        url = ctx.url(listing.path(base))
        items = [{"@type": "ListItem", "position": i, "url": ctx.url(product_path(p)), "name": p.name}
                 for i, p in enumerate(listing.items, listing.start + 1)]
        page = {"@context": "https://schema.org", "@type": "CollectionPage", "@id": url + "#page",
                "name": f"{name} — {ctx.site}" + (f", сторінка {listing.page}" if listing.page > 1 else ""),
                "url": url, "inLanguage": "uk-UA", "isPartOf": {"@id": ctx.origin + "/#website"}}
        if items:
            page["mainEntity"] = {"@type": "ItemList", "numberOfItems": listing.total, "itemListElement": items}
        json_ld.append(page)
    json_ld.append(ctx.breadcrumbs(*crumbs))
    return json_ld


def _price_range(products) -> str:
    """«від 320 грн» — у сніпеті ціна працює краще за загальні слова."""
    prices = [p.price for p in products if p.price]
    return f"від {_price(min(prices))}" if prices else ""


def _group_description(name: str, ctx: Context, listing: Listing, own_seo: str, own_text: str, parent: str = "") -> str:
    """Опис списку: свій SEO-опис, текст групи або автоматичний — з наявністю й номером сторінки."""
    label = f"{name} ({parent})" if parent and parent.casefold() not in name.casefold() else name
    if listing.page > 1:
        last = listing.start + len(listing.items)
        low = _price_range([p for p in listing.items if in_stock(p)])
        return phrases.compose(f"{label} у {ctx.site}: сторінка {listing.page} з {listing.pages}, "
                               f"позиції {listing.start + 1}–{last} з {listing.total}"
                               + (f", ціни {low}." if low else "."), "", DESCRIPTION_LIMIT, "Доставка Новою поштою по Україні.")
    if listing.sold_out:
        text = " ".join(s for s in phrases.sentences(own_seo or phrases.prose(own_text)) if not phrases.sells(s))
        return phrases.compose(f"{label} у {ctx.site}: зараз немає в наявності.", text, DESCRIPTION_LIMIT,
                               "Залиште запит на сторінці товару — повідомимо про надходження.")
    if own_seo and (text := phrases.summary(own_seo, OWN_DESCRIPTION_LIMIT)):
        return text
    if own_text.strip() and (text := phrases.summary(own_text, DESCRIPTION_LIMIT, markdown=True)):
        count = f"{listing.available} {_plural(listing.available, 'позиція', 'позиції', 'позицій')} в наявності"
        low = _price_range([p for p in listing.products if in_stock(p)])
        # Коротке перше речення доповнюємо фактами з каталогу.
        return phrases.compose(text, "", DESCRIPTION_LIMIT, f"Купити {low}: {count}." if low else "", "Доставка Новою поштою по Україні.")
    facts = []
    if listing.total:
        facts.append(f"{listing.total} {_plural(listing.total, 'позиція', 'позиції', 'позицій')}")
        if listing.available < listing.total:
            facts.append(f"у наявності {listing.available}")
        facts.append(f"ціни {_price_range([p for p in listing.products if in_stock(p)])}")
    return f"{label} у {ctx.site}" + (": " + ", ".join(facts) if facts else "") + ". Доставка Новою поштою по Україні."


def _buy_titles(listing: Listing, full: str, name: str = "") -> tuple[str, ...]:
    """«Рідини — купити, ціна від 299 грн»; без товарів у наявності — лише назва."""
    low = _price_range([p for p in listing.products if in_stock(p)])
    if not low:
        return (full,)
    return (f"{full}{':' if ' — ' in full else ' —'} купити, ціна {low}", *([f"{name} — купити, ціна {low}"] if name else []), full)


def _group_title(ctx: Context, listing: Listing, own: str, *variants: str) -> str:
    if own and not (listing.sold_out and phrases.sells(own)):
        variants = (own,)
    if listing.page > 1:
        variants = tuple(f"{v} — сторінка {listing.page}" for v in variants)
    return ctx.title(*variants)


def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    return one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many


def _first_card_preload(products) -> dict:
    """Preload фото першої картки сітки — лише якщо в неї є фото (інакше LCP — текст).

    Перша картка — як у Listing (website/src/pages/shop.jsx): за замовчуванням товари в
    наявності йдуть першими, порядок усередині — як у каталозі.
    """
    first = next((p for p in products if in_stock(p)), products[0] if products else None)
    photo = _photo(first) if first else ""
    return {"preload_image": photo, "preload_sizes": CARD_PHOTO_SIZES} if photo else {}


def _catalog_meta(ctx: Context, listing: Listing) -> dict:
    description = (f"Усі категорії й товари {ctx.site} з цінами та наявністю. Доставка Новою поштою по Україні."
                   if listing.page == 1 else _group_description("Каталог", ctx, listing, "", ""))
    return {"title": _group_title(ctx, listing, "", "Каталог"), "canonical": listing.path("/catalog"),
            "description": description, "image": next((_photo(p) for p in listing.items if _photo(p)), ""),
            "json_ld": _collection(ctx, "/catalog", "Каталог", listing, [HOME, CATALOG])}


def _category_meta(category, ctx: Context, listing: Listing) -> dict:
    """Категорія — CollectionPage зі списком товарів (як сторінка бренду в ACCORD)."""
    base = category_path(category)
    return {"title": _group_title(ctx, listing, category.seo_title, *_buy_titles(listing, category.name)),
            "description": _group_description(category.name, ctx, listing, category.seo_description or "",
                                              category.description or ""),
            "canonical": listing.path(base),
            "image": next((_photo(p) for p in listing.items if _photo(p)), ""),
            # Фото першої картки — LCP на телефоні: без preload браузер знаходить його лише після JS.
            **_first_card_preload(listing.items),
            "json_ld": _collection(ctx, base, category.name, listing, [HOME, CATALOG, (category.name, base)])}


def _subcategory_meta(category, sub, ctx: Context, listing: Listing) -> dict:
    """Субкатегорія (бренд, лінійка): «Elf Bar — Одноразки» з власним текстом чи автоописом."""
    base = subcategory_path(category, sub)
    # «Рідини ELF LIQ — Рідини»: назву категорії не повторюємо, якщо вона вже є в назві лінійки.
    full = sub.name if category.name.casefold() in sub.name.casefold() else f"{sub.name} — {category.name}"
    return {"title": _group_title(ctx, listing, getattr(sub, "seo_title", ""), *_buy_titles(listing, full, sub.name)),
            "description": _group_description(sub.name, ctx, listing, getattr(sub, "seo_description", "") or "",
                                              sub.description or "", category.name),
            "canonical": listing.path(base),
            "image": next((_photo(p) for p in listing.items if _photo(p)), ""),
            **_first_card_preload(listing.items),
            "json_ld": _collection(ctx, base, sub.name, listing,
                                   [HOME, CATALOG, (category.name, category_path(category)), (sub.name, base)])}


def post_path(post) -> str:
    return f"/blog/{quote(post.slug, safe='')}"


def _modified(post) -> datetime | None:
    """Дата зміни не раніша за публікацію: заплановану статтю редагують до виходу."""
    published, updated = _aware(post.published_at), _aware(post.updated_at)
    if published is None:
        return updated
    return max(published, updated or published)


def _post_meta(post, ctx: Context) -> dict:
    # Стара адреса теж відкривається, але canonical — завжди чинна.
    path = post_path(post)
    description = (phrases.summary(post.seo_description, OWN_DESCRIPTION_LIMIT) if post.seo_description
                   else phrases.summary(post.excerpt or post.body, DESCRIPTION_LIMIT, markdown=True)) or f"{post.title}. Стаття блогу {ctx.site}."
    published, modified = _aware(post.published_at), _modified(post)
    words = len(re.findall(r"\w+", phrases.plain(post.body, markdown=True)))
    # «Редакція …» — це організація, а не людина.
    person = bool(post.author_name) and "Редакція" not in post.author_name
    article = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": phrases.plain(post.title),
               "description": description, "inLanguage": "uk-UA", "wordCount": words,
               "author": {"@type": "Person" if person else "Organization", "name": post.author_name or ctx.site,
                          **({} if person or not ctx.origin else {"url": ctx.origin + "/"})},
               "publisher": {"@type": "Organization", "name": ctx.site, **ctx.publisher()}}
    if ctx.origin:
        url = ctx.url(path)
        article.update({"@id": url + "#article", "url": url,
                        "mainEntityOfPage": {"@type": "WebPage", "@id": url},
                        "isPartOf": {"@type": "Blog", "@id": ctx.url("/blog"), "name": f"Блог {ctx.site}"}})
    if published:
        article["datePublished"] = published.isoformat()
    if modified:
        article["dateModified"] = modified.isoformat()
    if getattr(post, "focus_keyword", ""):
        article["keywords"] = post.focus_keyword
    if post.rubric:
        article["articleSection"] = post.rubric
    if ctx.absolute(post.cover_url):
        article["image"] = [ctx.absolute(post.cover_url)]
    og = []
    if published:
        og.append(("article:published_time", published.isoformat()))
    if modified:
        og.append(("article:modified_time", modified.isoformat()))
    if post.rubric:
        og.append(("article:section", post.rubric))
    title = phrases.plain(post.seo_title) if post.seo_title else ctx.title(post.title)
    return {"title": title, "og_title": post.seo_title or post.title, "description": description,
            "canonical": path, "type": "article", "image": post.cover_url, "image_alt": post.cover_alt or post.title,
            "og_extra": og, "noindex": bool(getattr(post, "noindex", False)),
            "json_ld": [article, ctx.breadcrumbs(("Головна", "/"), ("Блог", "/blog"), (phrases.plain(post.title), path))]}


def _home_ld(ctx: Context) -> list[dict]:
    organization = {"@context": "https://schema.org", **ctx.organization()}
    website = {"@context": "https://schema.org", "@type": "WebSite", "name": ctx.site, "inLanguage": "uk-UA"}
    if ctx.origin:
        # Друга назва для Google: коли він не певен у першій, показує домен, а не вигадану.
        website["alternateName"] = urlsplit(ctx.origin).netloc
        website.update({"@id": ctx.origin + "/#website", "url": ctx.origin + "/", "publisher": ctx.publisher(),
                        "potentialAction": {"@type": "SearchAction",
                                            "target": {"@type": "EntryPoint",
                                                       "urlTemplate": ctx.origin + "/search?q={search_term_string}"},
                                            "query-input": "required name=search_term_string"}})
    return [organization, website]


def _static_meta(path: str, ctx: Context) -> dict | None:
    shop, home = ctx.shop, HOME
    if path == "/":
        hero = shop.site_hero_title or f"Каталог магазину {ctx.site}"
        return {"title": phrases.fit(TITLE_LIMIT, hero if ctx.site.casefold() in hero.casefold() else f"{ctx.site} — {hero}", hero),
                "description": phrases.summary(shop.site_hero_text or f"{ctx.site}: каталог, наявність і доставка Новою поштою по Україні.",
                                               DESCRIPTION_LIMIT),
                "canonical": "/", "json_ld": _home_ld(ctx)}
    if path == "/blog" and ctx.blog:
        return {"title": ctx.title("Блог"), "canonical": "/blog",
                "description": f"Статті й поради від магазину {ctx.site}.",
                "json_ld": [ctx.breadcrumbs(home, ("Блог", "/blog"))]}
    if path == "/contacts":
        return {"title": ctx.title("Контакти та підтримка"), "canonical": "/contacts",
                "description": f"Як звʼязатися з {ctx.site}: телефон, пошта, Telegram і відповіді на часті питання.",
                "json_ld": [ctx.breadcrumbs(home, ("Контакти", "/contacts"))]}
    key = path.strip("/")
    if key in DOCS:
        return {"title": ctx.title(DOCS[key]), "canonical": path,
                "description": DOC_DESCRIPTIONS[key].format(site=ctx.site),
                "json_ld": [ctx.breadcrumbs(home, (DOCS[key], path))]}
    return None


def _private(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in PRIVATE)


def _clean(path: str) -> str:
    path = (path or "/").split("?", 1)[0].split("#", 1)[0]
    if len(path) > 1:
        path = path.rstrip("/")
    return path or "/"


async def resolve(repo, raw: str) -> tuple[bool, str | None]:
    """(чи є сторінка, канонічна адреса для 301 або None).

    Переадресація прибирає дублікати, які Google інакше склеює сам і не завжди
    так, як треба: скісна риска в кінці, застарілий slug після перейменування
    товару чи категорії, старе ?sub= замість сторінки субкатегорії. Параметри
    запиту (utm, фільтри) переносяться. Приховані й видалені товари — 404, не
    переадресація: товар може повернутися, а 301 браузер запам'ятовує надовго.
    """
    from shop.services.shop_settings import get_shop_settings
    raw = raw or "/"
    raw_path = raw.split("?", 1)[0].split("#", 1)[0] or "/"
    query = raw.split("?", 1)[1].split("#", 1)[0] if "?" in raw else ""
    path = _clean(raw)
    if _private(path):
        parts = path.split("/")
        if path.startswith("/order"):
            return bool(_ORDER.match(path)), None
        if path.startswith("/profile"):
            return path in ("/profile", "/profile/orders", "/profile/settings"), None
        return len(parts) == 2, None
    ctx = Context(await get_shop_settings(repo))
    if path == "/index.html" and ctx.origin:
        return True, ctx.url("/") + ("?" + query if query else "")  # копія головної
    if "." in path.rsplit("/", 1)[-1]:
        return True, None  # статичні файли перевіряє сам сервер статики
    canonical = None
    if _static_meta(path, ctx) is not None:
        canonical = path
    elif match := _PRODUCT.match(path):
        product = await site_product(repo, int(match.group(1)))
        if product is None:
            return False, None
        canonical = product_path(product)
    elif path == "/catalog" and "page" not in parse_qs(query, keep_blank_values=True):
        canonical = path  # без номера сторінки каталог існує завжди: товари читати не треба
    elif found := await list_page(repo, path):
        canonical, category, sub, products = found
        legacy = parse_qs(query).get("sub", [""])[0]
        if category and not sub and legacy.isdigit() and (moved := await site_subcategory(repo, category.id, int(legacy))):
            canonical = subcategory_path(moved[0], moved[1])
            query = _without(query, "sub", "page")
        number = _page_number("?" + query)
        # Сторінка за межами списку — справжній 404, а не копія першої.
        if number is None or number > Listing(products).pages:
            return False, None
        # Перша сторінка має одну адресу — без ?page=1.
        if number == 1 and ctx.origin and (rest := _without(query, "page")) != query:
            return True, ctx.url(canonical) + ("?" + rest if rest else "")
    elif ctx.blog and (match := _BLOG_POST.match(path)):
        return await blog_post(repo, match.group(1)) is not None, None
    else:
        return False, None
    if canonical == raw_path or not ctx.origin:
        return True, None
    return True, ctx.url(canonical) + ("?" + query if query else "")


def _without(query: str, *names: str) -> str:
    return "&".join(part for part in query.split("&") if part.split("=", 1)[0] not in names)


async def page_exists(repo, path: str) -> bool:
    """Чи є така сторінка (для nginx auth_request: ні — HTTP 404)."""
    return (await resolve(repo, path))[0]


def _search_query(raw: str) -> bool:
    try:
        query = parse_qs(urlsplit(raw or "/").query, keep_blank_values=False)
    except ValueError:
        return False
    return bool((query.get("q") or [""])[0].strip())


async def _site_products(repo) -> list:
    from api.routers.site import site_products
    return await site_products(repo)


async def _home_keywords(repo, ctx: Context, meta: dict) -> None:
    """Головна без власного hero: назви категорій сайту в title/description і фото товару для прев'ю.

    «Vaporka — Каталог магазину» нічого не каже пошуку; «Vaporka — одноразки, рідини…»
    збігається з тим, що люди шукають. Текст, заданий у налаштуваннях, не чіпаємо.
    """
    products = await _site_products(repo)
    with_goods = {p.category_id for p in products}
    names = [c.name.strip() for c in await repo.list_categories(channel="site")
             if c.id in with_goods and (c.name or "").strip()][:4]
    shop = ctx.shop
    names = [n[:1].lower() + n[1:] if n[1:] == n[1:].lower() else n for n in names]
    if names and not shop.site_hero_title:
        # Спершу всі категорії, потім менше — але завжди завершена фраза.
        meta["title"] = phrases.fit(TITLE_LIMIT, *(f"{ctx.site} — {', '.join(names[:n])}{tail}" for n in range(len(names), 0, -1)
                                                   for tail in (" з доставкою по Україні", "")))
    if names and not shop.site_hero_text:
        meta["description"] = phrases.fit(DESCRIPTION_LIMIT, *(
            f"{ctx.site}: {', '.join(names[:n])}. Ціни, наявність і доставка Новою поштою по Україні. Лише для повнолітніх {shop.min_age}+."
            for n in range(len(names), 0, -1)))
    meta.setdefault("image", next((_photo(p) for p in products if _photo(p)), ""))


def _listing_for(raw_path: str, products) -> Listing | None:
    """Сторінка списку за адресою; None — номера немає (сервер відповідає 404)."""
    number = _page_number(raw_path)
    listing = Listing(products, number) if number else None
    return listing if listing and number <= listing.pages else None


async def head_for(repo, raw_path: str) -> str:
    from shop.config import settings
    from shop.services.shop_settings import get_shop_settings
    ctx = Context(await get_shop_settings(repo))
    path = _clean(raw_path)
    meta = None
    if _private(path):
        meta = {"title": ctx.title("Кабінет і замовлення"), "noindex": True,
                "description": f"{ctx.site}: сторінка покупця."}
    elif (meta := _static_meta(path, ctx)) is not None:
        if path == "/":
            await _home_keywords(repo, ctx, meta)
    elif found := await list_page(repo, path):
        _, category, sub, products = found
        listing = _listing_for(raw_path, products)
        if listing:
            meta = (_subcategory_meta(category, sub, ctx, listing) if sub else _category_meta(category, ctx, listing) if category
                    else _catalog_meta(ctx, listing))
            if _filtered(raw_path):
                meta["canonical"] = found[0]
    else:
        if match := _PRODUCT.match(path):
            product = await site_product(repo, int(match.group(1)))
            meta = _product_meta(product, ctx, await product_crumbs(repo, product),
                                 await _reviews(repo, product)) if product else None
        elif ctx.blog and (match := _BLOG_POST.match(path)):
            post = await blog_post(repo, match.group(1))
            meta = _post_meta(post, ctx) if post else None
    if meta and path in _SEARCHABLE and _search_query(raw_path):
        meta.update(noindex=True, canonical=None, title=ctx.title("Пошук"))
    if meta is None:
        meta = {"title": ctx.title("Сторінку не знайдено"), "noindex": True,
                "description": "Перевірте адресу або поверніться на головну."}
    if settings.staging:
        meta["noindex"] = True
    return render(meta, ctx)


async def body_for(repo, raw_path: str) -> str:
    """HTML сторінки до JavaScript (seo_body.py)."""
    from shop.services import seo_body
    return await seo_body.body_for(repo, raw_path)


# ------------------------------------------------------------------ sitemap, RSS і robots

SITEMAP_TTL_SECONDS = 600
SECTIONS = ("pages", "products", "blog")
_CACHE: WeakKeyDictionary = WeakKeyDictionary()
_NS = ('xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
       'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"')


def invalidate() -> None:
    """Вміст змінився: наступний запит перебудує sitemap і RSS."""
    _CACHE.clear()


def _lastmod(value) -> str:
    value = _aware(value)
    return value.replace(microsecond=0).isoformat() if value else ""


def _url_row(loc: str, lastmod=None, images: tuple = ()) -> str:
    parts = [f"<url><loc>{xml_escape(loc)}</loc>"]
    if lastmod:
        parts.append(f"<lastmod>{_lastmod(lastmod)}</lastmod>")
    for image in images:
        parts.append(f"<image:image><image:loc>{xml_escape(image)}</image:loc></image:image>")
    parts.append("</url>")
    return "".join(parts)


def _urlset(rows: list[str]) -> str:
    return "\n".join(['<?xml version="1.0" encoding="UTF-8"?>', f"<urlset {_NS}>", *rows[:50000], "</urlset>"]) + "\n"


def _rfc822(value) -> str:
    return format_datetime(_aware(value).astimezone(timezone.utc), usegmt=True)


def _tag(name: str, value) -> str:
    return f"<{name}>{xml_escape(str(value))}</{name}>" if value not in (None, "") else ""


def _rss(posts, ctx: Context) -> str:
    items = []
    for post in posts:
        url = ctx.url(post_path(post))
        image = ctx.absolute(post.cover_url)
        description = post.excerpt or post.seo_description or phrases.summary(post.body, 300, markdown=True)
        parts = [_tag("title", post.title), _tag("link", url), f'<guid isPermaLink="true">{xml_escape(url)}</guid>',
                 _tag("pubDate", _rfc822(post.published_at)), _tag("dc:creator", post.author_name),
                 _tag("category", post.rubric), _tag("description", description)]
        if image:
            parts.append(f'<media:content url="{html.escape(image, quote=True)}" medium="image" />')
        items.append("<item>" + "".join(p for p in parts if p) + "</item>")
    newest = max((_modified(p) for p in posts), default=None)
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:media="http://search.yahoo.com/mrss/">',
        "<channel>",
        _tag("title", f"Блог {ctx.site}"),
        _tag("link", ctx.url("/blog")),
        f'<atom:link href="{xml_escape(ctx.url(BLOG_RSS_PATH))}" rel="self" type="application/rss+xml" />',
        _tag("description", f"Статті й поради від магазину {ctx.site}."),
        _tag("language", "uk"),
        _tag("lastBuildDate", _rfc822(newest)) if newest else "",
        *items,
        "</channel>",
        "</rss>",
    ]) + "\n"


LLMS_POSTS = 20


def _md_link(title, url: str) -> str:
    """Пункт списку Markdown; дужки в назві не ламають посилання."""
    title = " ".join(str(title or "").split()).replace("[", "(").replace("]", ")")
    return f"[{title}]({url})"


def _llms(ctx: Context, categories, posts) -> str:
    """/llms.txt (https://llmstxt.org): що це за сайт і де його головні сторінки, для ШІ-агентів."""
    shop = ctx.shop
    about = phrases.summary(shop.site_hero_text or f"Каталог магазину {ctx.site}: наявність і ціни.", DESCRIPTION_LIMIT)
    age = getattr(shop, "min_age", None) or 18
    lines = [f"# {ctx.site}", "", f"> {about}", "",
             f"Інтернет-магазин {ctx.site} (Україна). Ціни в гривнях, доставка Новою поштою. "
             f"Продаж лише особам від {age} років, вік перевіряється під час отримання.", "",
             "## Каталог", "", f"- {_md_link('Усі категорії й товари', ctx.url('/catalog'))}"]
    lines += [f"- {_md_link(category.name, ctx.url(category_path(category)))}: {count} поз." for category, count in categories]
    lines += ["", "## Покупцям", "", f"- {_md_link('Контакти та підтримка', ctx.url('/contacts'))}"]
    lines += [f"- {_md_link(title, ctx.url('/' + key))}" for key, title in DOCS.items()]
    if posts:
        lines += ["", "## Блог", ""]
        lines += [f"- {_md_link(post.title, ctx.url(post_path(post)))}" for post in posts[:LLMS_POSTS]]
    lines += ["", "## Optional", "", f"- {_md_link('Sitemap: усі товари', ctx.url('/sitemap-products.xml'))}"]
    return "\n".join(lines) + "\n"


async def _build(repo, ctx: Context) -> dict:
    from sqlalchemy import func, select
    from shop import models as m
    now = datetime.now(timezone.utc)
    products = await _site_products(repo)
    posts = []
    if ctx.blog:
        posts = list((await repo.s.scalars(select(m.BlogPost).where(
            m.BlogPost.status == "published", m.BlogPost.published_at <= now, m.BlogPost.noindex.is_(False))
            .order_by(m.BlogPost.published_at.desc(), m.BlogPost.id.desc()))).all())
    product_stamp = max((_aware(p.updated_at) for p in products if p.updated_at), default=None)
    post_stamp = max((_modified(p) for p in posts), default=None)

    product_rows = []
    for product in sorted(products, key=lambda p: p.id):
        image = ctx.absolute(_photo(product))
        product_rows.append(_url_row(ctx.url(product_path(product)), product.updated_at, (image,) if image else ()))

    page_rows = [_url_row(ctx.url("/"), product_stamp), _url_row(ctx.url("/catalog"), product_stamp)]
    if ctx.blog:
        page_rows.append(_url_row(ctx.url("/blog"), post_stamp))
    page_rows += [_url_row(ctx.url(path)) for path in ("/contacts", *(f"/{k}" for k in DOCS))]
    by_category: dict[int, list] = {}
    for product in products:
        by_category.setdefault(product.category_id, []).append(product)
    listed = []
    subs_by_category: dict[int, list] = {}
    for sub in await repo.list_subcategories(channel="site"):
        if sub.category_id:
            subs_by_category.setdefault(sub.category_id, []).append(sub)
    for category in await repo.list_categories(channel="site"):
        if category.id in by_category:
            stamp = max((_aware(p.updated_at) for p in by_category[category.id] if p.updated_at), default=None)
            page_rows.append(_url_row(ctx.url(category_path(category)), stamp))
            listed.append((category, len(by_category[category.id])))
            # Сторінки субкатегорій (бренди, лінійки) — окремі адреси для пошуку «elf bar купити».
            for sub in subs_by_category.get(category.id, ()):
                own = [p for p in by_category[category.id] if p.subcategory_id == sub.id]
                if own:
                    stamp = max((_aware(p.updated_at) for p in own if p.updated_at), default=None)
                    page_rows.append(_url_row(ctx.url(subcategory_path(category, sub)), stamp))

    blog_rows = []
    for post in posts:
        image = ctx.absolute(post.cover_url)
        blog_rows.append(_url_row(ctx.url(post_path(post)), _modified(post), (image,) if image else ()))

    docs = {"pages": _urlset(page_rows), "products": _urlset(product_rows), "llms": _llms(ctx, listed, posts)}
    stamps = {"pages": max([s for s in (product_stamp, post_stamp) if s], default=None), "products": product_stamp}
    if ctx.blog:
        docs["blog"] = _urlset(blog_rows)
        stamps["blog"] = post_stamp
        docs["rss"] = _rss(posts[:RSS_ITEMS], ctx)
    index = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for name in SECTIONS:
        if name in docs:
            lastmod = f"<lastmod>{_lastmod(stamps[name])}</lastmod>" if stamps[name] else ""
            index.append(f"<sitemap><loc>{xml_escape(ctx.url(f'/sitemap-{name}.xml'))}</loc>{lastmod}</sitemap>")
    index.append("</sitemapindex>")
    docs["index"] = "\n".join(index) + "\n"
    # Запланована стаття має зʼявитися вчасно, а не через TTL після виходу.
    expires = time.monotonic() + SITEMAP_TTL_SECONDS
    if ctx.blog:
        upcoming = await repo.s.scalar(select(func.min(m.BlogPost.published_at)).where(
            m.BlogPost.status == "published", m.BlogPost.published_at > now))
        if upcoming is not None:
            expires = min(expires, time.monotonic() + max(1.0, (_aware(upcoming) - now).total_seconds()))
    return {"docs": docs, "expires": expires, "fingerprint": ctx.fingerprint,
            "etags": {key: hashlib.sha256(value.encode()).hexdigest()[:32] for key, value in docs.items()}}


async def document(repo, name: str = "index") -> tuple[str, str]:
    """(текст, etag) індексу, розділу sitemap, RSS або llms.txt. LookupError — такого документа немає."""
    from shop.services.shop_settings import get_shop_settings
    ctx = Context(await get_shop_settings(repo))
    if not ctx.origin:
        raise LookupError("Адресу сайту не налаштовано (SITE_DOMAIN)")
    engine = getattr(getattr(repo, "s", None), "bind", None)
    cached = _CACHE.get(engine) if engine is not None else None
    # Змінили домен, назву чи вимкнули блог — кеш уже не про цей сайт.
    if not cached or cached["expires"] <= time.monotonic() or cached["fingerprint"] != ctx.fingerprint:
        cached = await _build(repo, ctx)
        if engine is not None:
            _CACHE[engine] = cached
    if name not in cached["docs"]:
        raise LookupError("Такого документа немає")
    return cached["docs"][name], cached["etags"][name]


async def sitemap(repo) -> str:
    """Усі адреси одним urlset (для перевірок і тестів, яким потрібен плаский список)."""
    rows = []
    for name in SECTIONS:
        try:
            body, _ = await document(repo, name)
        except LookupError:
            if name == "blog":
                continue
            raise
        rows += [line for line in body.splitlines() if line.startswith("<url>")]
    return _urlset(rows)


async def announce(repo, *paths: str) -> None:
    """Вміст змінився: скинути кеш і (з ключем IndexNow) повідомити пошуковики."""
    invalidate()
    from shop.services import indexnow
    if not indexnow.key() or not paths:
        return
    from shop.services.shop_settings import get_shop_settings
    ctx = Context(await get_shop_settings(repo))
    if ctx.origin:
        indexnow.notify(ctx.origin, *paths)


async def robots(repo) -> str:
    from shop.services.shop_settings import get_shop_settings
    from shop.config import settings
    if settings.staging:
        return "User-agent: *\nDisallow: /\n"
    ctx = Context(await get_shop_settings(repo))
    # Сайт — SPA: Google бачить вміст лише після рендерингу, а рендерер
    # дотримується robots.txt. Тому весь публічний API (налаштування сайту,
    # каталог, документи, блог, фото товарів) відкритий; закрито решту /api/.
    # Кошик, кабінет і пошук (PRIVATE) не забороняємо: на них веде меню кожної сторінки,
    # а noindex діє лише там, куди роботу дозволено зайти. Із Disallow Google міг би
    # лишити в пошуку голу адресу («Проіндексовано, хоча заблоковано файлом robots.txt»).
    lines = ["User-agent: *", "Allow: /", "Allow: /api/public/", "Disallow: /api/"]
    if ctx.origin:
        lines += ["", f"Sitemap: {ctx.origin}/sitemap.xml"]
    return "\n".join(lines) + "\n"
