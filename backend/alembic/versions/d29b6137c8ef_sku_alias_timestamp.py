"""Align the SKU alias timestamp with the non-nullable ORM field."""
from alembic import op
import sqlalchemy as sa

revision = 'd29b6137c8ef'
down_revision = 'b8e2f4a6c1d9'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('UPDATE product_sku_aliases SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL')
    # Batch mode: SQLite before 3.53 (QA) cannot ALTER COLUMN in place; PostgreSQL runs it directly.
    with op.batch_alter_table('product_sku_aliases') as batch:
        batch.alter_column('created_at', existing_type=sa.DateTime(timezone=True), nullable=False)


def downgrade():
    with op.batch_alter_table('product_sku_aliases') as batch:
        batch.alter_column('created_at', existing_type=sa.DateTime(timezone=True), nullable=True)
