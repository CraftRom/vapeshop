"""SEO сторінок сайту: завершені метатеги, наявність, HTML до JavaScript, ?page=N, крихти, фото."""
from __future__ import annotations

import json
import re
from decimal import Decimal
from html import unescape
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from shop import models as m
from shop.repo.sql import SqlRepository
from shop.services import legal, seo, seo_body
from shop.services import seo_text as phrases
from shop.services.shop_settings import invalidate_cache, save_shop_settings

ROOT = Path(__file__).resolve().parents[2]
SITE = 'https://shop.example.com'
TEXT = ('## Особливості\n\nКомпактний пристрій із вбудованим акумулятором і регулюванням затяжки. '
        'Комплект: пристрій, кабель, інструкція. Замовляйте зараз зі знижкою, поки товар є.')


def item(pid, name, **extra):
    values = {'category_id': 1, 'subcategory_id': 1, 'price': Decimal('1050'), 'stock': 5, 'description': TEXT,
              'photo_url': f'/media/products/p{pid}.jpg', **extra}
    return m.Product(id=pid, sku=f'S{pid}', name=name, name_lower=name.lower(), **values)


@pytest_asyncio.fixture
async def repo(monkeypatch):
    monkeypatch.setenv('SITE_DOMAIN', 'shop.example.com')
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([
            m.Category(id=1, name='Одноразки', sort_order=1), m.Category(id=2, name='Рідини', sort_order=2),
            m.Subcategory(id=1, name='Elf Bar', category_id=1), m.Subcategory(id=2, name='Рідини ELF LIQ', category_id=2),
            # Кожен пʼятий відсутній: наявні мають іти першими на всіх сторінках.
            *[item(i, f'Elf Bar BC{5000 + i} Манго', stock=0 if i % 5 == 0 else 4) for i in range(1, 61)],
            item(70, 'Рідина ELF LIQ Полуниця з ківі та крижаною свіжістю 30 мл 50 мг на сольовому нікотині',
                 category_id=2, subcategory_id=2, stock=0),
            item(71, 'Рідина ELF LIQ Виноград 30 мл', category_id=2, subcategory_id=2, stock=0,
                 seo_title='Купити рідину ELF LIQ Виноград', seo_description='Купуйте ELF LIQ Виноград за найкращою ціною.'),
        ])
        await session.commit()
        invalidate_cache()
        seo.invalidate()
        yield SqlRepository(session)
    await engine.dispose()
    invalidate_cache()


def tag(head, pattern):
    return unescape(re.search(pattern, head).group(1))


def title(head):
    return tag(head, r'<title>(.*?)</title>')


def description(head):
    return tag(head, r'<meta name="description" content="(.*?)"')


def ld(head, kind):
    return next(d for d in (json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', head))
                if d['@type'] == kind)


async def all_paths(repo):
    return [u.removeprefix(SITE) for u in re.findall(r'<loc>(https://[^<]+)</loc>', await seo.sitemap(repo)) if '/media/' not in u]


@pytest.mark.asyncio
async def test_every_sitemap_page_has_whole_unique_tags_one_h1_and_matching_crumbs(repo):
    """Усе, що перевіряв аудит, — для кожної адреси sitemap і наступних сторінок списків."""
    paths = await all_paths(repo) + ['/catalog?page=2', '/catalog?page=3', '/catalog/1-odnorazky?page=2']
    assert len(paths) > 70
    titles, descriptions = {}, {}
    for path in paths:
        head, body = await seo.head_for(repo, path), await seo.body_for(repo, path)
        t, d = title(head), description(head)
        if path != '/blog':  # HTML блогу до JavaScript не будується
            assert body.count('<h1>') == 1 and body.count('</h1>') == 1, path
            assert '18+' in body and 'href="/catalog"' in body, path
        for text in (t, d):
            assert '…' not in text and '...' not in text, (path, text)
        assert d[-1] in '.!?+', (path, d)
        assert len(d) <= 160, (path, len(d), d)
        assert t not in titles and d not in descriptions, (path, t, titles.get(t), descriptions.get(d))
        titles[t], descriptions[d] = path, path
        assert f'<link rel="canonical" href="{SITE}{path}" />' in head, path
        assert unescape(re.search(r'property="og:title" content="(.*?)"', head).group(1)) == t
        assert unescape(re.search(r'property="og:description" content="(.*?)"', head).group(1)) == d
        assert f'<meta property="og:url" content="{SITE}{path}" />' in head
        assert await seo.resolve(repo, path) == (True, None), path
        if path not in ('/', '/blog'):
            crumbs = [(c['name'], c['item'].removeprefix(SITE)) for c in ld(head, 'BreadcrumbList')['itemListElement']]
            nav = re.search(r'<nav class="crumbs".*?</nav>', body).group(0)
            links = [(unescape(n), unescape(h)) for h, n in re.findall(r'<a href="(.*?)">(.*?)</a>', nav)]
            last = unescape(re.search(r'aria-current="page">(.*?)</span>', nav).group(1))
            assert links == crumbs[:-1] and last == crumbs[-1][0], path


@pytest.mark.asyncio
async def test_product_tags_follow_stock_both_ways(repo):
    path = '/product/1-elf-bar-bc5001-manho'
    head = await seo.head_for(repo, path)
    assert title(head) == 'Elf Bar BC5001 Манго — купити за 1 050 грн | Vaporka'
    assert description(head).startswith('Elf Bar BC5001 Манго: ціна 1 050 грн, є в наявності. Компактний пристрій')
    assert ld(head, 'Product')['offers']['availability'].endswith('/InStock') and 'content="in stock"' in head

    await repo.update_product(1, {'stock': 0})
    head, body = await seo.head_for(repo, path), await seo.body_for(repo, path)
    assert title(head) == 'Elf Bar BC5001 Манго — немає в наявності | Vaporka'
    assert not phrases.sells(title(head)) and not phrases.sells(description(head))
    assert ld(head, 'Product')['offers']['availability'].endswith('/OutOfStock') and 'content="out of stock"' in head
    assert '>Немає в наявності<' in body
    assert await seo.resolve(repo, path) == (True, None), 'відсутній товар лишається на сайті'

    await repo.update_product(1, {'stock': 2})
    assert 'купити за' in title(await seo.head_for(repo, path))
    assert '>Закінчується · 2 шт.<' in await seo.body_for(repo, path)


@pytest.mark.asyncio
async def test_long_name_stays_whole_and_own_sales_text_is_ignored_when_sold_out(repo):
    product = await seo.site_product(repo, 70)
    assert title(await seo.head_for(repo, seo.product_path(product))) == product.name
    own = await seo.site_product(repo, 71)
    head = await seo.head_for(repo, seo.product_path(own))
    assert 'упити' not in title(head) and 'Купуйте' not in description(head)
    await repo.update_product(71, {'stock': 3})
    head = await seo.head_for(repo, seo.product_path(own))
    assert title(head) == 'Купити рідину ELF LIQ Виноград | Vaporka'
    assert description(head) == 'Купуйте ELF LIQ Виноград за найкращою ціною.'


@pytest.mark.asyncio
async def test_sold_out_group_says_so_and_does_not_repeat_its_category(repo):
    for path in ('/catalog/2-ridyny', '/catalog/2-ridyny/2-ridyny-elf-liq'):
        head, body = await seo.head_for(repo, path), await seo.body_for(repo, path)
        assert 'зараз немає в наявності' in description(head) and seo_body.SOLD_OUT in body
    assert title(head) == 'Рідини ELF LIQ | Vaporka'
    assert seo_body.SOLD_OUT not in await seo.body_for(repo, '/catalog/1-odnorazky')
    assert 'у наявності 48' in description(await seo.head_for(repo, '/catalog/1-odnorazky'))


@pytest.mark.asyncio
@pytest.mark.parametrize('base', ['/catalog', '/catalog/1-odnorazky', '/catalog/1-odnorazky/1-elf-bar'])
async def test_pages_cover_every_product_once_with_plain_links(repo, base):
    total = 62 if base == '/catalog' else 60
    seen, first = [], await seo.body_for(repo, base)
    for number in (1, 2, 3):
        path = seo.page_path(base, number)
        head, body = await seo.head_for(repo, path), await seo.body_for(repo, path)
        assert await seo.resolve(repo, path) == (True, None)
        ids = [int(x) for x in re.findall(r'<a href="/product/(\d+)-', body)]
        assert len(ids) == min(24, total - len(seen))
        page = ld(head, 'CollectionPage')
        assert page['url'] == SITE + path and page['mainEntity']['numberOfItems'] == total
        assert [i['position'] for i in page['mainEntity']['itemListElement']] == list(range(len(seen) + 1, len(seen) + len(ids) + 1))
        seen += ids
        for other in (1, 2, 3):
            assert f'<a href="{seo.page_path(base, other)}" class="chip"' in body
    assert len(set(seen)) == total == len(seen)
    # Наявні — першими на всьому списку, а не на кожній сторінці окремо.
    stock = {p.id: seo.in_stock(p) for p in await seo._site_products(repo)}
    assert [stock[i] for i in seen] == sorted((stock[i] for i in seen), reverse=True)
    assert first == await seo.body_for(repo, base + '?utm_source=x')


@pytest.mark.asyncio
async def test_page_addresses_first_is_301_and_missing_is_404(repo):
    assert await seo.resolve(repo, '/catalog?page=1') == (True, SITE + '/catalog')
    assert await seo.resolve(repo, '/catalog?page=&utm_source=x') == (True, SITE + '/catalog?utm_source=x')
    assert await seo.resolve(repo, '/catalog/1-old?page=2') == (True, SITE + '/catalog/1-odnorazky?page=2')
    assert await seo.resolve(repo, '/catalog/1-odnorazky?sub=1&page=9') == (True, SITE + '/catalog/1-odnorazky/1-elf-bar')
    for path in ('/catalog?page=4', '/catalog?page=0', '/catalog?page=-1', '/catalog?page=abc', '/catalog?page=02',
                 '/catalog?page=99999999999', '/catalog/2-ridyny?page=2'):
        assert await seo.resolve(repo, path) == (False, None), path
        head = await seo.head_for(repo, path)
        assert 'noindex' in head and 'rel="canonical"' not in head and await seo.body_for(repo, path) == ''
    # Фільтри рахує браузер: такі адреси лишаються варіантами самого списку.
    assert f'href="{SITE}/catalog" />' in await seo.head_for(repo, '/catalog?page=2&sort=name')
    # Номер сторінки має значення лише для списків.
    assert await seo.resolve(repo, '/delivery?page=7') == (True, None)


@pytest.mark.asyncio
async def test_home_html_has_brand_heading_products_and_info_links(repo):
    body = await seo.body_for(repo, '/')
    assert '<h1>Каталог магазину Vaporka</h1>' in body
    for path in ('/catalog', '/catalog/1-odnorazky', '/about', '/contacts', '/delivery', '/payment', '/returns', '/offer', '/terms', '/privacy'):
        assert f'href="{path}"' in body, path
    assert body.count('href="/product/') == 8 and 'немає в наявності' not in body
    assert title(await seo.head_for(repo, '/')) == 'Vaporka — одноразки, рідини з доставкою по Україні'
    await save_shop_settings(repo, {'site_hero_title': 'Свій <b>заголовок</b>'})
    invalidate_cache()
    assert '<h1>Свій &lt;b&gt;заголовок&lt;/b&gt;</h1>' in await seo.body_for(repo, '/')


@pytest.mark.asyncio
async def test_documents_render_markdown_with_a_single_h1(repo):
    await legal.save(repo, 'about', '# Vaporka\n\nМагазин для **дорослих**.\n\n- пункт\n- [Доставка](/delivery)\n\n'
                                    '<script>alert(1)</script>[зле](javascript:alert(1))', 'qa')
    body = await seo.body_for(repo, '/about')
    assert body.count('<h1>') == 1 and '<h1>Про магазин</h1>' in body and '<h2>Vaporka</h2>' in body
    assert '<strong>дорослих</strong>' in body and '<li>пункт</li>' in body and '<a href="/delivery">Доставка</a>' in body
    assert '**' not in body and '# ' not in body and '<script' not in body and 'javascript:' not in body


@pytest.mark.asyncio
async def test_product_html_has_the_main_photo_like_react(repo, monkeypatch, tmp_path):
    from PIL import Image
    from api.routers import site
    from shop import paths
    monkeypatch.setattr(paths, 'media_dir', lambda: tmp_path)
    (tmp_path / 'products').mkdir()
    Image.new('RGB', (800, 600)).save(tmp_path / 'products' / 'p1.jpg')
    body = await seo.body_for(repo, '/product/1')
    img = re.search(r'<img [^>]+>', body).group(0)
    assert 'src="/api/public/media/products/p1.jpg?w=960"' in img and '1600w' in img
    assert 'alt="Elf Bar BC5001 Манго"' in img and 'width="800" height="600"' in img
    assert 'loading="eager"' in img and 'fetchpriority="high"' in img and 'loading="lazy"' not in body
    # Файлу немає (Telegram, чужа адреса) — розміри квадратної рамки сайту.
    assert 'width="960" height="960"' in await seo.body_for(repo, '/product/2')
    card = site._product_card(await seo.site_product(repo, 1), full=True)
    assert (card['photo_width'], card['photo_height']) == (800, 600)
    assert 'photo_width' not in site._product_card(await seo.site_product(repo, 1))


def test_server_and_client_share_page_size_window_and_texts():
    shop = (ROOT / 'website/src/pages/shop.jsx').read_text(encoding='utf-8')
    assert f'export const PAGE_SIZE = {seo.PAGE_SIZE}\n' in shop
    assert seo_body.SOLD_OUT in shop
    assert seo.page_window(1, 12) == list(range(1, 13))
    assert seo.page_window(10, 30) == [1, 2, 8, 9, 10, 11, 12, 29, 30]
    content = (ROOT / 'website/src/pages/content.jsx').read_text(encoding='utf-8')
    for key, label in seo_body.DOC_LABELS.items():
        assert f"{key}: '{label}'" in content


@pytest.mark.parametrize('text, limit, expected', [
    ('Перше речення. Друге речення задовге для цього місця.', 30, 'Перше речення.'),
    # Перелік не рветься посередині: ціле речення, трохи довше за орієнтир.
    ('Одноразки, под-системи, рідини, картриджі та інші товари з доставкою', 45, 'Одноразки, под-системи, рідини, картриджі та інші товари з доставкою'),
    ('Смак манго, який добре знайомий усім із дитинства', 30, 'Смак манго.'),
    ('Адреса: вул. Садова, 11. Графік щодня.', 32, 'Адреса: вул. Садова, 11.'),
    ('Опис уже обрізаний десь посеред…', 160, ''),
    ('Готово. Обірване речення…', 160, 'Готово.'),
])
def test_summary_never_leaves_a_broken_phrase(text, limit, expected):
    assert phrases.summary(text, limit) == expected


def test_names_are_not_repeated():
    assert phrases.once('Elf Bar BC5000 Elf Bar BC5000 Манго') == 'Elf Bar BC5000 Манго'
    assert phrases.once('Рідина Berry Berry 30 мл') == 'Рідина Berry Berry 30 мл'
    assert phrases.without_name('Elf Bar BC5000 — це одноразова система. Далі.', 'Одноразка Elf Bar BC5000 Манго') == 'Одноразова система. Далі.'
    assert phrases.without_name('Компактна система.', 'Elf Bar') == 'Компактна система.'


def test_markdown_html_is_safe_and_supports_breaks():
    assert phrases.markdown_html('а\nб', breaks=True) == '<p>а<br />б</p>'
    assert phrases.markdown_html('1. раз\n2. два\n\n> цитата') == '<ol><li>раз</li><li>два</li></ol><blockquote><p>цитата</p></blockquote>'
    assert phrases.markdown_html('<img src=x onerror=alert(1)>текст & "ще"') == '<p>текст &amp; &quot;ще&quot;</p>'
    evil = phrases.markdown_html('[x](javascript:alert(1)) [y](//evil.example) [z](/a"onclick="x)')
    assert 'javascript' not in evil and '//evil' not in evil and '"onclick' not in evil


def test_description_never_ends_in_the_middle_of_a_phrase():
    """Випадки з живого каталогу: обрив із крапкою нічим не кращий за «…»."""
    long = "Грейпфрут розкривається виразною цитрусовою кислинкою з делікатною гірчинкою та прохолодним ментоловим фіналом, довгим і чистим."
    lead = "Elf Liq рідина 30 мл 50 мг Pink Grapefruit (Рожевий Грейпфрут): ціна 430 грн, є в наявності."
    assert phrases.compose(lead, long, 160, "Доставка Новою поштою по Україні.") == lead + " Доставка Новою поштою по Україні."
    clause = "Шосте покоління однієї з найпопулярніших лінійок, яке вийшло у травні 2026 року разом із молодшою моделлю й новими картриджами."
    assert phrases.compose("XROS 6.", clause, 90) == "XROS 6. Шосте покоління однієї з найпопулярніших лінійок."
    # Від «Назва — сучасна pod-система…» не лишаємо саму назву вдруге.
    named = "Vaporesso XROS 6 Cosmic Black — " + "сучасна багаторазова pod-система " * 4
    assert phrases.compose("Pod-система Vaporesso Xros 6 Cosmic Black: є в наявності.", named, 120, "Кінець.").endswith("наявності. Кінець.")


def test_bold_lines_are_headings_and_broken_bold_is_repaired():
    assert phrases.prose("**Про продукт**\nСоковита ожина.\n\n**Характеристики**\n\n- обʼєм: 30 мл") == "Соковита ожина. Обʼєм: 30 мл."
    assert phrases.markdown_html("- **Email: **shop@example.com") == "<ul><li><strong>Email:</strong> shop@example.com</li></ul>"
    assert phrases.tidy_bold("**Email:**пошта, **Телефон:** 1") == "**Email:** пошта, **Телефон:** 1"
    assert phrases.tidy_bold("2 ** 3 і **не закрито** тут") == "2 ** 3 і **не закрито** тут"
    assert phrases.plain("Rave \u200bMango ( Манго )") == "Rave Mango (Манго)"


def test_unavailable_media_folder_does_not_break_the_product_page(monkeypatch):
    from shop.services import image_variants, media_store

    def denied(name):
        raise PermissionError(13, 'Permission denied', '/data')
    monkeypatch.setattr(media_store, 'path_of', denied)
    assert image_variants.dimensions('products/1.jpg') is None


def test_editor_placeholders_are_not_sent_to_google():
    text = "Соковита чорниця.\n\n- Об'єм: 30 мл.\n- Тип нікотину: потребує уточнення.\n- **PG/VG:** потребує уточнення\n- Міцність: 50 мг."
    assert phrases.prose(text) == "Соковита чорниця. Об'єм: 30 мл. Міцність: 50 мг."
    assert phrases.prose('Сумісність потребує уточнення в менеджера.') == 'Сумісність потребує уточнення в менеджера.'


@pytest.mark.asyncio
async def test_home_offers_the_domain_as_second_site_name_and_keeps_cards_out_of_the_snippet(repo):
    site = ld(await seo.head_for(repo, '/'), 'WebSite')
    assert (site['name'], site['alternateName']) == ('Vaporka', 'shop.example.com')
    body = await seo.body_for(repo, '/')
    assert '<h2>Асортимент</h2><div data-nosnippet><ul' in body and '/product/' in body


def test_photo_size_reads_only_the_file_header(tmp_path, monkeypatch):
    """PNG без EXIF не розпаковується: інакше кожна сторінка товару чекала б на десятки мс."""
    from PIL import Image, PngImagePlugin
    from shop.services import image_variants, media_store
    Image.new('RGB', (30, 20)).save(tmp_path / 'a.png')
    turned = Image.Exif()
    turned[0x0112] = 6
    Image.new('RGB', (30, 20)).save(tmp_path / 'b.jpg', exif=turned)
    monkeypatch.setattr(media_store, 'path_of', lambda name: tmp_path / name)
    monkeypatch.setattr(PngImagePlugin.PngImageFile, 'load', lambda self: pytest.fail('PNG розпаковано цілком'))
    assert image_variants.dimensions('a.png') == (30, 20)
    assert image_variants.dimensions('b.jpg') == (20, 30), 'повернуте фото: сторони міняються місцями'


@pytest.mark.asyncio
async def test_product_page_never_lists_the_whole_catalog(repo, monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError('сторінка товару читає всі групи чи товари')
    for name in ('list_products', 'list_categories', 'list_subcategories'):
        monkeypatch.setattr(repo, name, forbidden)
    path = '/product/1-elf-bar-bc5001-manho'
    assert await seo.resolve(repo, path) == (True, None)
    assert await seo.resolve(repo, '/catalog?utm_source=x') == (True, None)
    crumbs = [i['name'] for i in ld(await seo.head_for(repo, path), 'BreadcrumbList')['itemListElement']]
    assert crumbs == ['Головна', 'Каталог', 'Одноразки', 'Elf Bar', 'Elf Bar BC5001 Манго']
    assert '>Elf Bar</a>' in await seo.body_for(repo, path)


@pytest.mark.asyncio
@pytest.mark.parametrize('change', [{'is_active': False}, {'show_on_site': False}])
async def test_hidden_group_is_not_in_the_crumbs(repo, change):
    from types import SimpleNamespace
    product = SimpleNamespace(id=1, name='Манго', category_id=1, subcategory_id=1)
    await repo.update_subcategory(1, change)
    assert [name for name, _ in await seo.product_crumbs(repo, product)] == ['Головна', 'Каталог', 'Одноразки', 'Манго']
    await repo.update_category(1, change)
    assert [name for name, _ in await seo.product_crumbs(repo, product)] == ['Головна', 'Каталог', 'Манго']


@pytest.mark.asyncio
@pytest.mark.parametrize('content_type, expected', [
    (b'application/json', [b'noindex']), (b'application/xml; charset=utf-8', []), (b'image/webp', [])])
async def test_storefront_json_is_not_a_search_page(content_type, expected):
    """JSON вітрини відкритий для рендерингу, але не для індексу; sitemap і фото без обмежень."""
    from api.security_middleware import SecurityMiddleware
    sent = []

    async def app(scope, receive, send):
        await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', content_type)]})
        await send({'type': 'http.response.body', 'body': b''})

    async def receive():
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message):
        sent.append(message)

    await SecurityMiddleware(app)({'type': 'http', 'method': 'GET', 'path': '/api/public/x', 'headers': [], 'query_string': b''}, receive, send)
    assert [v for k, v in sent[0]['headers'] if k == b'x-robots-tag'] == expected


@pytest.mark.asyncio
async def test_product_html_links_to_similar_goods_like_react(repo):
    """Ті самі товари й порядок, що similarProducts у website/src/rating.jsx."""
    repo.s.add_all([item(80, 'Vozol А', subcategory_id=None, price=Decimal('1051')),
                    item(81, 'Elf Bar Б', price=Decimal('1090')), item(82, 'Elf Bar В', price=Decimal('1060')),
                    item(83, 'Прихований', price=Decimal('1051'), is_active=False)])
    for product in (await repo.list_products(category_id=1, limit=100)):
        if 1 < product.id <= 60:
            (await repo.s.get(m.Product, product.id)).stock = 0
    await repo.s.commit()
    body = await seo.body_for(repo, '/product/1')
    block = re.search(r'<section><h2>Схожі позиції</h2><div data-nosnippet>(.*?)</div></section>', body).group(1)
    assert re.findall(r'href="/product/(\d+)-', block) == ['82', '81', '80']
    assert 'немає в наявності' not in block and 'З цим купують' not in body
    assert re.search(r'limit = (\d+)\)', (ROOT / 'website/src/rating.jsx').read_text(encoding='utf-8')).group(1) == str(seo.SIMILAR_LIMIT)


@pytest.mark.asyncio
async def test_brand_comes_from_the_card_not_from_its_group(repo):
    repo.s.add_all([item(90, 'Рідина Elix 30 мл Груша'), item(91, 'Новинка', description=TEXT + '\n\n- **Бренд:** Lost Vape\n- Колір: чорний'),
                    item(92, 'Без бренду', description=TEXT + '\n\nБренд: потребує уточнення.')])
    await repo.s.commit()
    brands = {pid: ld(await seo.head_for(repo, f'/product/{pid}'), 'Product').get('brand') for pid in (1, 71, 90, 91, 92)}
    assert {pid: b and b['name'] for pid, b in brands.items()} == {1: 'Elf Bar', 71: 'Elf Liq', 90: 'Elix', 91: 'Lost Vape', 92: None}
    assert seo.product_brand(item(93, 'Chaserfield')) == ''


@pytest.mark.asyncio
async def test_buying_words_are_used_only_for_goods_in_stock(repo):
    long = 'Chaser LUX 30 мл 50 мг Blackberry Lemonade (Ожина Лимонад)'
    repo.s.add(item(95, long, price=Decimal('299')))
    await repo.s.commit()
    head = await seo.head_for(repo, '/product/95')
    assert 'купити' not in title(head)  # не вмістилося
    assert description(head).startswith(f'{long}: купити за 299 грн, є в наявності.')
    assert 'купити' not in description(await seo.head_for(repo, '/product/1'))  # це слово вже в заголовку
    assert title(await seo.head_for(repo, '/catalog/1-odnorazky')) == 'Одноразки — купити, ціна від 299 грн | Vaporka'
    assert title(await seo.head_for(repo, '/catalog/1-odnorazky/1-elf-bar')) == 'Elf Bar — Одноразки: купити, ціна від 299 грн | Vaporka'
    sold_out = await seo.head_for(repo, '/catalog/2-ridyny')
    assert title(sold_out) == 'Рідини | Vaporka' and 'упити' not in description(sold_out)
