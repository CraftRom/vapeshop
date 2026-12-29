"""Латинська «K» у «Kартридж»: назви виправлено, адреси й історію замовлень не зачеплено."""
import os
import sqlite3
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from shop import models as m
from shop.repo.sql import SqlRepository
from shop.services.catalog_import import apply_all
from shop.services.seo import slugify

BACKEND = Path(__file__).resolve().parents[1]
WRONG, RIGHT = 'K\u0430ртридж XROS 0.8 Ом', 'Картридж XROS 0.8 Ом'


def test_latin_letter_is_replaced_in_the_catalog(tmp_path):
    path = tmp_path / 'names.db'

    def migrate(revision):
        result = subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', revision], cwd=BACKEND, text=True,
                                capture_output=True, timeout=180,
                                env={**os.environ, 'PYTHONPATH': str(BACKEND), 'DATABASE_URL': f'sqlite+aiosqlite:///{path}'})
        assert result.returncode == 0, result.stderr

    migrate('a7e2c4d91b56')
    old = '2026-01-01 00:00:00'
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO subcategories (id, name, sort_order, is_active) VALUES (1, ?, 0, 1)', (WRONG,))
        db.executemany('INSERT INTO products (id, name, name_lower, sku, price, stock, sort_order, is_active, updated_at) '
                       'VALUES (?, ?, ?, ?, 139, 1, 0, 1, ?)',
                       [(1, WRONG, WRONG.lower(), 'S1', old), (2, 'Elf Bar', 'elf bar', 'S2', old)])
    migrate('b3d8f0a5c214')
    with sqlite3.connect(path) as db:
        rows = {r[0]: r[1:] for r in db.execute('SELECT id, name, name_lower, updated_at FROM products')}
        assert rows[1][:2] == (RIGHT, RIGHT.lower()) and rows[1][2] != old
        assert rows[2] == ('Elf Bar', 'elf bar', old)
        assert db.execute('SELECT name FROM subcategories').fetchone()[0] == RIGHT
    assert slugify(WRONG) == slugify(RIGHT) == 'kartrydzh-xros-0-8-om'


@pytest.mark.asyncio
async def test_import_with_the_old_spelling_does_not_bring_it_back():
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all([m.Subcategory(id=1, name='Картриджі'),
                         m.Product(id=1, name=RIGHT, name_lower=RIGHT.lower(), sku='S1', external_sku='X1', price=Decimal('139'),
                                   stock=1, subcategory_id=1)])
        await session.commit()
        rows = [{'name': WRONG, 'sku': 'X1', 'category': 'K\u0430ртриджі', 'description': WRONG}]
        stats = await apply_all(rows, 'both', 'none', SqlRepository(session))
        assert stats['updated'] == 1 and not stats['errors'], stats
        assert list(await session.scalars(select(m.Subcategory.name))) == ['Картриджі']
        product = (await session.execute(select(m.Product.name, m.Product.description, m.Product.subcategory_id))).one()
        assert tuple(product) == (RIGHT, RIGHT, 1)
    await engine.dispose()
