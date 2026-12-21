"""Воронка: канал (сайт / Mini App) і помилки полів оформлення."""
from alembic import op
import sqlalchemy as sa

revision = "c5f1a9e3d7b4"
down_revision = "b3e8c5d1f7a2"
branch_labels = None
depends_on = None


def upgrade():
    # batch: SQLite (локальні й QA-бази) не змінює обмеження через ALTER — таблицю перебудовують.
    op.drop_index("ix_site_funnel_day_step", table_name="site_funnel_events")
    with op.batch_alter_table("site_funnel_events") as batch:
        batch.add_column(sa.Column("channel", sa.String(8), nullable=False, server_default="site"))
        batch.add_column(sa.Column("detail", sa.String(24), nullable=False, server_default=""))
        batch.drop_constraint("uq_site_funnel_key", type_="unique")
        batch.create_unique_constraint("uq_site_funnel_event", ["day", "channel", "step", "visitor", "detail"])
    op.create_index("ix_site_funnel_day_channel_step", "site_funnel_events", ["day", "channel", "step"])


def downgrade():
    op.drop_index("ix_site_funnel_day_channel_step", table_name="site_funnel_events")
    # Старий ключ не знає каналу й поля: лишаємо тільки кроки сайту.
    op.execute("DELETE FROM site_funnel_events WHERE channel <> 'site' OR detail <> ''")
    with op.batch_alter_table("site_funnel_events") as batch:
        batch.drop_constraint("uq_site_funnel_event", type_="unique")
        batch.create_unique_constraint("uq_site_funnel_key", ["day", "step", "visitor"])
        batch.drop_column("detail")
        batch.drop_column("channel")
    op.create_index("ix_site_funnel_day_step", "site_funnel_events", ["day", "step"])
