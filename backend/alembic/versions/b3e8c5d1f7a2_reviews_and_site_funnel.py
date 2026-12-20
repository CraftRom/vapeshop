"""Відгуки про товари й анонімна воронка сайту."""
from alembic import op
import sqlalchemy as sa

revision = "b3e8c5d1f7a2"
down_revision = "a7d2e91c4b60"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "product_reviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("author", sa.String(64), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("reply", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("moderated_at", sa.DateTime(timezone=True)),
        sa.Column("moderated_by", sa.String(64), nullable=False, server_default=""),
        sa.UniqueConstraint("order_id", "product_id", name="uq_product_reviews_order_product"),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_product_reviews_rating"),
    )
    op.create_index("ix_product_reviews_product_status", "product_reviews", ["product_id", "status"])
    op.create_index("ix_product_reviews_status_created", "product_reviews", ["status", "created_at"])
    op.create_table(
        "site_funnel_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("step", sa.String(16), nullable=False),
        sa.Column("visitor", sa.String(32), nullable=False),
        sa.Column("source", sa.String(40), nullable=False, server_default=""),
        sa.UniqueConstraint("day", "step", "visitor", name="uq_site_funnel_key"),
    )
    op.create_index("ix_site_funnel_day_step", "site_funnel_events", ["day", "step"])


def downgrade():
    op.drop_index("ix_site_funnel_day_step", table_name="site_funnel_events")
    op.drop_table("site_funnel_events")
    op.drop_index("ix_product_reviews_status_created", table_name="product_reviews")
    op.drop_index("ix_product_reviews_product_status", table_name="product_reviews")
    op.drop_table("product_reviews")
