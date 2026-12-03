"""Додаткові робочі боти магазину.

Revision ID: b7c2e5f9a1d4
Revises: a3d9b6e14f02
"""
from alembic import op
import sqlalchemy as sa

revision = "b7c2e5f9a1d4"
down_revision = "a3d9b6e14f02"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "telegram_bots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bot_id", sa.BigInteger(), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("username", sa.String(64), nullable=False, server_default=""),
        sa.Column("title", sa.String(128), nullable=False, server_default=""),
        sa.Column("miniapp_short_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_error", sa.String(500), nullable=False, server_default=""),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_telegram_bots_bot_id", "telegram_bots", ["bot_id"], unique=True)
    # NULL — основний бот: усі наявні клієнти й замовлення лишаються за ним.
    op.add_column("users", sa.Column("bot_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_users_bot_id", "users", ["bot_id"])
    op.add_column("orders", sa.Column("bot_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_orders_bot_id", "orders", ["bot_id"])


def downgrade():
    op.drop_index("ix_orders_bot_id", table_name="orders")
    op.drop_column("orders", "bot_id")
    op.drop_index("ix_users_bot_id", table_name="users")
    op.drop_column("users", "bot_id")
    op.drop_index("ix_telegram_bots_bot_id", table_name="telegram_bots")
    op.drop_table("telegram_bots")
