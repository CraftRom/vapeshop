"""Automatic shipping campaigns and the benefit granted at checkout."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = 'c3f82606de34'
down_revision = 'd29b6137c8ef'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'shipping_promotions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('title', sa.String(80), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('ends_on', sa.Date(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('min_qty', sa.Integer(), nullable=False),
        sa.Column('min_amount', sa.Integer(), nullable=False),
        sa.Column('categories', sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    )
    op.add_column('orders', sa.Column('shipping_promotion', sa.String(120)))
    op.add_column('broadcasts', sa.Column('shipping_promotion_id', sa.Integer()))


def downgrade():
    op.drop_column('broadcasts', 'shipping_promotion_id')
    op.drop_column('orders', 'shipping_promotion')
    op.drop_table('shipping_promotions')
