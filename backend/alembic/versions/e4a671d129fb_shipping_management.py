"""Track the origin and lifecycle of shipping promotions."""
from alembic import op
import sqlalchemy as sa

revision = "e4a671d129fb"
down_revision = "c3f82606de34"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("shipping_promotions", sa.Column("origin", sa.String(16)))
    op.add_column("shipping_promotions", sa.Column(
        "archived", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("shipping_promotions", sa.Column(
        "revision", sa.Integer(), nullable=False, server_default=sa.text("1")))
    op.create_index("ix_broadcasts_shipping_promotion_id", "broadcasts", ["shipping_promotion_id"])


def downgrade():
    op.drop_index("ix_broadcasts_shipping_promotion_id", table_name="broadcasts")
    for column in ("revision", "archived", "origin"):
        op.drop_column("shipping_promotions", column)
