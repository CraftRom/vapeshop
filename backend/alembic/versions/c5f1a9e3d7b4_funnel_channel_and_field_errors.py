"""Воронка: канал (сайт / Mini App) і помилки полів оформлення."""
from alembic import op
import sqlalchemy as sa

revision = "c5f1a9e3d7b4"
down_revision = "b3e8c5d1f7a2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("site_funnel_events", sa.Column("channel", sa.String(8), nullable=False, server_default="site"))
    op.add_column("site_funnel_events", sa.Column("detail", sa.String(24), nullable=False, server_default=""))
    op.drop_constraint("uq_site_funnel_key", "site_funnel_events", type_="unique")
    op.drop_index("ix_site_funnel_day_step", table_name="site_funnel_events")
    op.create_unique_constraint("uq_site_funnel_event", "site_funnel_events", ["day", "channel", "step", "visitor", "detail"])
    op.create_index("ix_site_funnel_day_channel_step", "site_funnel_events", ["day", "channel", "step"])


def downgrade():
    op.drop_index("ix_site_funnel_day_channel_step", table_name="site_funnel_events")
    op.drop_constraint("uq_site_funnel_event", "site_funnel_events", type_="unique")
    # Старий ключ не знає каналу й поля: лишаємо тільки кроки сайту.
    op.execute("DELETE FROM site_funnel_events WHERE channel <> 'site' OR detail <> ''")
    op.create_unique_constraint("uq_site_funnel_key", "site_funnel_events", ["day", "step", "visitor"])
    op.create_index("ix_site_funnel_day_step", "site_funnel_events", ["day", "step"])
    op.drop_column("site_funnel_events", "detail")
    op.drop_column("site_funnel_events", "channel")
