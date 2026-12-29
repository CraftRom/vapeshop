"""Запрошення залишити відгук: одне на замовлення."""
from alembic import op
import sqlalchemy as sa

revision = "c6f1a8d27e39"
down_revision = "b3d8f0a5c214"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "review_invites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tg_id", sa.BigInteger()),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("delivered", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("order_id", name="uq_review_invites_order"),
        sa.UniqueConstraint("token_hash", name="uq_review_invites_token"),
    )
    op.create_index("ix_review_invites_tg_created", "review_invites", ["tg_id", "created_at"])


def downgrade():
    op.drop_index("ix_review_invites_tg_created", table_name="review_invites")
    op.drop_table("review_invites")
