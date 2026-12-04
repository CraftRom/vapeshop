"""Каталог: показ категорій окремо на сайті й у Mini App, SEO-поля товарів і груп.

Revision ID: e7c3b9d5a1f4
Revises: d5f1a3c7e9b2

Старі товари не змінюються: нові поля порожні (SEO складається автоматично),
а товари без ключових даних просто не показуються на сайті, доки їх не
доповнять у панелі (shop/services/product_quality.py).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e7c3b9d5a1f4'
down_revision: Union[str, None] = 'd5f1a3c7e9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GROUPS = ('categories', 'subcategories')


def upgrade() -> None:
    for table in GROUPS:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column('show_on_site', sa.Boolean(), server_default=sa.text('true'), nullable=False))
            batch.add_column(sa.Column('show_in_miniapp', sa.Boolean(), server_default=sa.text('true'), nullable=False))
            batch.add_column(sa.Column('seo_title', sa.String(length=120), server_default='', nullable=False))
            batch.add_column(sa.Column('seo_description', sa.String(length=300), server_default='', nullable=False))
    with op.batch_alter_table('products') as batch:
        batch.add_column(sa.Column('seo_title', sa.String(length=120), server_default='', nullable=False))
        batch.add_column(sa.Column('seo_description', sa.String(length=300), server_default='', nullable=False))
        batch.add_column(sa.Column('image_alt', sa.String(length=200), server_default='', nullable=False))
        batch.add_column(sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('products') as batch:
        for column in ('updated_at', 'image_alt', 'seo_description', 'seo_title'):
            batch.drop_column(column)
    for table in GROUPS:
        with op.batch_alter_table(table) as batch:
            for column in ('seo_description', 'seo_title', 'show_in_miniapp', 'show_on_site'):
                batch.drop_column(column)
