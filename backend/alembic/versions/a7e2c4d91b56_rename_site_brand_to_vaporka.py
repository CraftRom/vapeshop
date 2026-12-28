"""Назва сайту: Vapora → Vaporka у збережених налаштуваннях, SEO-полях і підписі блогу.

Домен, посилання бота (vapora малими літерами), документи магазину й дані продавця не змінюються.
"""
from alembic import op
import sqlalchemy as sa

revision = "a7e2c4d91b56"
down_revision = "c5f1a9e3d7b4"
branch_labels = None
depends_on = None

# Таблиця, поле, найбільша довжина: нова назва на літеру довша, PostgreSQL не обрізає сам.
FIELDS = [(table, field, size) for table in ("products", "categories", "subcategories", "blog_posts")
          for field, size in (("seo_title", 120), ("seo_description", 300))]
FIELDS += [("products", "image_alt", 200), ("blog_posts", "author_name", 120)]


def _author_default(value: str) -> None:
    with op.batch_alter_table("blog_posts") as batch:
        batch.alter_column("author_name", existing_type=sa.String(120), existing_nullable=False, server_default=value)


def upgrade():
    op.execute("UPDATE settings SET value = REPLACE(value, 'Vapora', 'Vaporka') "
               "WHERE key IN ('site_name', 'site_hero_title', 'site_hero_text') AND value LIKE '%Vapora%'")
    for table, field, size in FIELDS:
        renamed = f"REPLACE({field}, 'Vapora', 'Vaporka')"
        # Не вміщується — краще без назви сайту в кінці, ніж з обрізаною «Vapork».
        without = f"SUBSTR(REPLACE(REPLACE({field}, ' | Vapora', ''), 'Vapora', 'Vaporka'), 1, {size})"
        op.execute(f"UPDATE {table} SET {field} = CASE WHEN LENGTH({renamed}) <= {size} THEN {renamed} ELSE {without} END "
                   f"WHERE {field} LIKE '%Vapora%'")
    _author_default("Редакція Vaporka")


def downgrade():
    # Тексти не повертаємо: не відрізнити перейменоване від написаного власником.
    _author_default("Редакція Vapora")
