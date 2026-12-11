"""Стандарт артикула ELF-ГГГГ-НННННН-К: псевдоніми старих артикулів і виправлення.

Кожен товар, чий артикул не відповідає стандарту (інший формат, хибна
контрольна цифра, номер не збігається з ID), отримує новий. Старий
зберігається в product_sku_aliases: пошук, імпорт і старі таблиці
знаходять товар і за ним. Логіку артикула навмисно продубльовано тут, а не
імпортовано з застосунку: міграція має працювати однаково й через рік,
коли код сервісу зміниться.
"""
import re

import sqlalchemy as sa
from alembic import op

revision = 'b8e2f4a6c1d9'
down_revision = 'a1d4e8b2c6f3'
branch_labels = None
depends_on = None

STANDARD_RE = re.compile(r"^ELF-(\d{4})-(\d{6,9})-(\d)$")


def _check_digit(digits):
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return (10 - total % 10) % 10


def _valid(sku, pid):
    match = STANDARD_RE.fullmatch(sku or "")
    if not match:
        return False
    group, number, digit = match.groups()
    return _check_digit(group + number) == int(digit) and int(number) == pid


def _build(group_id, pid):
    group = f"{group_id if group_id and 0 < group_id < 10000 else 0:04d}"
    number = f"{pid:06d}"
    return f"ELF-{group}-{number}-{_check_digit(group + number)}"


def upgrade():
    op.create_table(
        'product_sku_aliases',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('products.id', ondelete='CASCADE'), nullable=False),
        sa.Column('sku', sa.String(255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint('sku', name='uq_product_sku_aliases_sku'),
    )
    op.create_index('ix_product_sku_aliases_product_id', 'product_sku_aliases', ['product_id'])

    bind = op.get_bind()
    rows = bind.execute(sa.text(
        'SELECT p.id, p.sku, p.category_id, s.category_id AS parent '
        'FROM products p LEFT JOIN subcategories s ON s.id = p.subcategory_id ORDER BY p.id')).all()
    broken = [row for row in rows if not _valid(row.sku, row.id)]
    # Дві фази: спершу тимчасові значення, щоб новий артикул одного товару
    # не зіткнувся з ще не виправленим старим артикулом іншого.
    for row in broken:
        bind.execute(sa.text('UPDATE products SET sku = :tmp WHERE id = :id'),
                     {'tmp': f'TMP-SKU-{row.id}', 'id': row.id})
    for row in broken:
        bind.execute(sa.text('UPDATE products SET sku = :sku WHERE id = :id'),
                     {'sku': _build(row.category_id or row.parent, row.id), 'id': row.id})
        old = (row.sku or '').strip()
        if old:
            bind.execute(sa.text('INSERT INTO product_sku_aliases (product_id, sku) VALUES (:id, :sku)'),
                         {'id': row.id, 'sku': old[:255]})


def downgrade():
    bind = op.get_bind()
    # Повертаємо найперший псевдонім — артикул, який був до виправлення.
    rows = bind.execute(sa.text(
        'SELECT product_id, sku FROM product_sku_aliases a WHERE a.id = '
        '(SELECT MIN(b.id) FROM product_sku_aliases b WHERE b.product_id = a.product_id)')).all()
    for row in rows:
        if len(row.sku) <= 32:
            bind.execute(sa.text('UPDATE products SET sku = :sku WHERE id = :id'),
                         {'sku': row.sku, 'id': row.product_id})
    op.drop_index('ix_product_sku_aliases_product_id', table_name='product_sku_aliases')
    op.drop_table('product_sku_aliases')
