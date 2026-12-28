"""Перейменування сайту на Vaporka: збережені тексти оновлено, домен і документи не зачеплено."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_stored_brand_is_renamed_without_touching_domain_and_documents(tmp_path):
    path = tmp_path / 'brand.db'

    def migrate(command, revision):
        result = subprocess.run([sys.executable, '-m', 'alembic', command, revision], cwd=BACKEND, text=True,
                                capture_output=True, timeout=180,
                                env={**os.environ, 'PYTHONPATH': str(BACKEND), 'DATABASE_URL': f'sqlite+aiosqlite:///{path}'})
        assert result.returncode == 0, result.stderr

    migrate('upgrade', 'c5f1a9e3d7b4')
    offer = 'Сайт Vapora, https://vapora.pp.ua'
    full = 'я' * 111 + ' | Vapora'
    with sqlite3.connect(path) as db:
        db.executemany('INSERT INTO settings (key, value) VALUES (?, ?)', [
            ('site_name', 'Vapora'), ('site_hero_text', 'Vapora: https://vapora.pp.ua'), ('legal_offer', offer), ('shop_name', 'ELFAR')])
        db.executemany("INSERT INTO categories (name, sort_order, is_active, seo_title) VALUES (?, 0, 1, ?)",
                       [('Рідини', 'Рідини для под-систем | Vapora'), ('Довга', full)])
    migrate('upgrade', 'a7e2c4d91b56')

    with sqlite3.connect(path) as db:
        assert dict(db.execute("SELECT key, value FROM settings WHERE key IN ('site_name','site_hero_text','legal_offer','shop_name')")) == {
            'site_name': 'Vaporka', 'site_hero_text': 'Vaporka: https://vapora.pp.ua', 'legal_offer': offer, 'shop_name': 'ELFAR'}
        # Назва, що не вміщується в 120 символів, прибирається цілком, а не обрізається.
        assert dict(db.execute("SELECT name, seo_title FROM categories WHERE name IN ('Рідини', 'Довга')")) == {
            'Рідини': 'Рідини для под-систем | Vaporka', 'Довга': 'я' * 111}
        assert 'Редакція Vaporka' in db.execute("SELECT sql FROM sqlite_master WHERE name = 'blog_posts'").fetchone()[0]
    migrate('downgrade', 'c5f1a9e3d7b4')
