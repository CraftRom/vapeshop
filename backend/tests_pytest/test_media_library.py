"""Сховище зображень: стискання без видимих втрат, папки, діагностика, розсортування."""
from __future__ import annotations

import io
import random
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from PIL import Image, ImageDraw, ImageFilter
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import auth
from api.routers import media as media_router, site as site_router
from shop import models as m
from shop import paths
from shop.config import settings
from shop.entities import OperatorRole as Role
from shop.repo.factory import get_repo
from shop.repo.sql import SqlRepository
from shop.services import image_optimize, media_library, media_store


def photo(size=(3200, 2000), fmt='JPEG', **options) -> bytes:
    rng = random.Random(7)
    image = Image.new('RGB', size, (240, 235, 230))
    draw = ImageDraw.Draw(image)
    for _ in range(300):
        x, y, r = rng.randrange(size[0]), rng.randrange(size[1]), rng.randrange(20, 260)
        draw.ellipse((x, y, x + r, y + r), fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    image = image.filter(ImageFilter.GaussianBlur(5))
    out = io.BytesIO()
    image.save(out, format=fmt, **options)
    return out.getvalue()


def test_photo_is_resized_and_kept_visually_lossless():
    raw = photo(quality=98)
    result = image_optimize.optimize(raw + b'<?php trailing ?>')
    assert result.extension == 'jpg' and max(result.width, result.height) == image_optimize.MAX_SIDE
    assert result.psnr >= image_optimize.PSNR_MIN and result.after < len(raw) / 2
    assert b'trailing' not in result.content
    with Image.open(io.BytesIO(result.content)) as again:
        assert again.info.get('progressive') or again.info.get('progression')


def test_transparent_png_stays_lossless_png():
    image = Image.new('RGBA', (300, 120), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((20, 20, 200, 90), fill=(200, 30, 60, 255))
    out = io.BytesIO(); image.save(out, format='PNG')
    result = image_optimize.optimize(out.getvalue())
    assert result.extension == 'png' and result.psnr is None
    with Image.open(io.BytesIO(result.content)) as again:
        assert again.convert('RGBA').getpixel((0, 0))[3] == 0
        assert again.convert('RGBA').getpixel((50, 50)) == (200, 30, 60, 255)


def test_broken_image_is_rejected():
    with pytest.raises(image_optimize.ImageRejected):
        image_optimize.optimize(b'\xff\xd8\xff not a jpeg')


def test_media_paths_accept_root_and_folders_only():
    assert media_store.relative_of('/media/a-1.jpg') == 'a-1.jpg'
    assert media_store.relative_of('https://shop.ua/media/products/a-1.jpg') == 'products/a-1.jpg'
    for bad in ('/media/../etc/passwd', '/media/unknown/a.jpg', '/media/products/sub/a.jpg', '/media/a.svg'):
        assert media_store.relative_of(bad) is None


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, 'jwt_secret', 'unit-test-secret-' * 4)
    monkeypatch.setattr(settings, 'dashboard_login', 'root')
    monkeypatch.setattr(paths, 'DATA_ROOT', tmp_path)
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        repo = SqlRepository(session)
        app = FastAPI()
        app.include_router(media_router.router)
        app.include_router(site_router.public, prefix='/api/public')
        app.dependency_overrides[get_repo] = lambda: repo
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
            http.session = session
            http.headers['Authorization'] = 'Bearer ' + auth.create_token('root', Role.SYSADMIN, 0)
            yield http
    await engine.dispose()


@pytest.mark.asyncio
async def test_upload_goes_to_its_folder_and_library_lists_packs(env):
    response = await env.post('/api/media', files={'file': ('Фото товару.jpg', photo(quality=97), 'image/jpeg')},
                              data={'folder': 'products'})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body['folder'] == 'products' and body['url'].startswith('/media/products/')
    assert body['optimized']['psnr'] >= 42 and body['optimized']['width'] == 2560
    assert (await env.post('/api/media', files={'file': ('x.jpg', photo((50, 50)), 'image/jpeg')},
                           data={'folder': '../etc'})).status_code == 422
    listing = (await env.get('/api/media', params={'folder': 'products'})).json()
    assert [f['url'] for f in listing['files']] == [body['url']]
    packs = {p['key']: p['files'] for p in listing['folders']}
    assert packs['products'] == 1 and packs['blog'] == 0 and 'unsorted' not in packs
    # WebP-копія для srcset із папки.
    variant = await env.get('/api' + '/public' + body['url'] + '?w=320')
    assert variant.status_code == 200 and variant.headers['content-type'] == 'image/webp'
    assert (await env.delete('/api' + body['url'])).status_code == 204


@pytest.mark.asyncio
async def test_reorganize_compresses_sorts_and_rewrites_every_reference(env):
    root = paths.media_dir()
    (root / 'old-product-0123456789ab.jpg').write_bytes(photo(quality=99))
    (root / 'cover-aaaaaaaaaaaa.png').write_bytes(photo((800, 600), 'PNG'))
    (root / 'unused-bbbbbbbbbbbb.jpg').write_bytes(photo((400, 300), quality=95))
    (root / 'broken-cccccccccccc.jpg').write_bytes(b'\xff\xd8\xff nope')
    session = env.session
    session.add_all([
        m.Category(id=1, name='Одноразки', description='![фото](/media/old-product-0123456789ab.jpg)'),
        m.Product(id=1, sku='P1', name='Elf Bar', name_lower='elf bar', category_id=1, price=Decimal('500'),
                  photo_url='https://shop.ua/media/old-product-0123456789ab.jpg'),
        m.BlogPost(id=1, slug='post', title='Пост', body='Текст', cover_url='/media/cover-aaaaaaaaaaaa.png',
                   author_name='Редакція', status='published', created_by='root', updated_by='root'),
        m.PromoLandingPage(id=1, name='Промо', domain='promo.example', draft_config={'content': {'logo_image': '/media/cover-aaaaaaaaaaaa.png'}}),
        m.Product(id=2, sku='P2', name='Missing', name_lower='missing', price=Decimal('1'), photo_url='/media/gone-dddddddddddd.jpg'),
    ])
    await session.commit()

    report = await media_library.diagnose(session)
    assert report['unsorted']['files'] == 4 and report['broken_count'] == 1
    assert report['missing_count'] == 1 and report['missing'][0]['url'] == '/media/gone-dddddddddddd.jpg'
    assert 'unused-bbbbbbbbbbbb.jpg' in report['orphans'] and report['oversized_count'] >= 1

    done = (await env.post('/api/media/reorganize', params={'limit': 2})).json()
    assert done['moved'] == 2 and not done['done']
    while not done['done']:
        done = (await env.post('/api/media/reorganize', params={'limit': 2})).json()

    await session.refresh((product := await session.get(m.Product, 1)))
    assert product.photo_url.startswith('https://shop.ua/media/products/old-product-')
    category = await session.get(m.Category, 1)
    await session.refresh(category)
    assert category.description.startswith('![фото](/media/products/old-product-'), 'same file, one folder: first use wins'
    post = await session.get(m.BlogPost, 1)
    await session.refresh(post)
    assert post.cover_url.startswith('/media/blog/cover-')
    page = await session.get(m.PromoLandingPage, 1)
    await session.refresh(page)
    assert page.draft_config['content']['logo_image'] == post.cover_url
    assert media_store.path_of(post.cover_url.removeprefix('/media/')) is not None
    leftovers = sorted(r for r, _ in media_store.iter_files(''))
    assert leftovers == ['broken-cccccccccccc.jpg'], 'broken file is reported, not touched'
    assert [r for r, _ in media_store.iter_files('other')][0].startswith('other/unused-')
    after = await media_library.diagnose(session)
    assert after['unsorted']['files'] == 1 and after['oversized_count'] == 0
