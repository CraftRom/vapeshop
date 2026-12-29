"""Латинська «K» у «Kартридж»: назви виправлено, адреси й історію замовлень не зачеплено."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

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
