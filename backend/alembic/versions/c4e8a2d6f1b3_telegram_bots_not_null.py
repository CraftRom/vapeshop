"""telegram_bots.created_at/updated_at — NOT NULL, як у моделі.

Revision ID: c4e8a2d6f1b3
Revises: b7c2e5f9a1d4
"""
from alembic import op
import sqlalchemy as sa

revision = "c4e8a2d6f1b3"
down_revision = "b7c2e5f9a1d4"
branch_labels = None
depends_on = None

COLUMNS = ("created_at", "updated_at")


def upgrade():
    # server_default now() заповнював обидва стовпці, тож NULL тут бути не мало;
    # про всяк випадок дописуємо поточний час перед обмеженням.
    for column in COLUMNS:
        op.execute(f"UPDATE telegram_bots SET {column} = CURRENT_TIMESTAMP WHERE {column} IS NULL")
    with op.batch_alter_table("telegram_bots") as batch:
        for column in COLUMNS:
            batch.alter_column(column, existing_type=sa.DateTime(timezone=True), nullable=False,
                               existing_server_default=sa.func.now())


def downgrade():
    with op.batch_alter_table("telegram_bots") as batch:
        for column in COLUMNS:
            batch.alter_column(column, existing_type=sa.DateTime(timezone=True), nullable=True,
                               existing_server_default=sa.func.now())
