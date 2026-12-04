"""Blog SEO parity with ACCORD: focus keyword and per-article noindex."""
from alembic import op
import sqlalchemy as sa

revision = 'a1d4e8b2c6f3'
down_revision = 'e7c3b9d5a1f4'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('blog_posts', sa.Column('focus_keyword', sa.String(80), nullable=False, server_default=''))
    op.add_column('blog_posts', sa.Column('noindex', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column('blog_posts', 'noindex')
    op.drop_column('blog_posts', 'focus_keyword')
