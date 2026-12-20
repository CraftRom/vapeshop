"""Back-in-stock alerts: «Повідомити, коли зʼявиться»."""
from alembic import op
import sqlalchemy as sa

revision = "a7d2e91c4b60"
down_revision = "e4a671d129fb"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "stock_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("contact_phone", sa.String(32)),
        sa.Column("source", sa.String(16), nullable=False, server_default="site"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("notified_at", sa.DateTime(timezone=True)),
        sa.Column("delivered", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index("ix_stock_alerts_product_id", "stock_alerts", ["product_id"])
    op.create_index("ix_stock_alerts_pending", "stock_alerts", ["notified_at", "product_id"])
    op.create_index("ix_stock_alerts_user", "stock_alerts", ["user_id"])


def downgrade():
    op.drop_index("ix_stock_alerts_user", table_name="stock_alerts")
    op.drop_index("ix_stock_alerts_pending", table_name="stock_alerts")
    op.drop_index("ix_stock_alerts_product_id", table_name="stock_alerts")
    op.drop_table("stock_alerts")
