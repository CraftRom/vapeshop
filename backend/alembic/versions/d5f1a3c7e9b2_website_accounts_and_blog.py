"""Публічний сайт Vapora: акаунти покупців, сесії, привʼязка Telegram і блог.

Revision ID: d5f1a3c7e9b2
Revises: c4e8a2d6f1b3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd5f1a3c7e9b2'
down_revision: Union[str, None] = 'c4e8a2d6f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('blog_posts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=180), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('excerpt', sa.String(length=500), server_default='', nullable=False),
    sa.Column('rubric', sa.String(length=60), server_default='', nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('cover_url', sa.String(length=512), server_default='', nullable=False),
    sa.Column('cover_alt', sa.String(length=200), server_default='', nullable=False),
    sa.Column('author_name', sa.String(length=120), server_default='Редакція Vapora', nullable=False),
    sa.Column('status', sa.String(length=16), server_default='draft', nullable=False),
    sa.Column('seo_title', sa.String(length=120), server_default='', nullable=False),
    sa.Column('seo_description', sa.String(length=300), server_default='', nullable=False),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug')
    )
    op.create_index('ix_blog_posts_public', 'blog_posts', ['status', 'published_at', 'id'], unique=False)
    op.create_table('blog_slugs',
    sa.Column('slug', sa.String(length=180), nullable=False),
    sa.Column('post_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['blog_posts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('slug')
    )
    op.create_index(op.f('ix_blog_slugs_post_id'), 'blog_slugs', ['post_id'], unique=False)
    op.create_table('website_accounts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('google_sub', sa.String(length=255), nullable=True),
    sa.Column('email', sa.String(length=255), nullable=True),
    sa.Column('display_name', sa.String(length=255), nullable=True),
    sa.Column('linked_telegram_user_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['linked_telegram_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('google_sub'),
    sa.UniqueConstraint('linked_telegram_user_id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_table('website_telegram_links',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tg_user_id', sa.Integer(), nullable=False),
    sa.Column('code_hash', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tg_user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code_hash')
    )
    op.create_index('ix_website_telegram_links_expires_at', 'website_telegram_links', ['expires_at'], unique=False)
    op.create_table('website_account_users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('account_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['account_id'], ['website_accounts.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_index('ix_website_account_users_account', 'website_account_users', ['account_id'], unique=False)
    op.create_table('website_sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('account_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['account_id'], ['website_accounts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash')
    )
    op.create_index('ix_website_sessions_account', 'website_sessions', ['account_id'], unique=False)
    op.create_index('ix_website_sessions_expires_at', 'website_sessions', ['expires_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_website_sessions_expires_at', table_name='website_sessions')
    op.drop_index('ix_website_sessions_account', table_name='website_sessions')
    op.drop_table('website_sessions')
    op.drop_index('ix_website_account_users_account', table_name='website_account_users')
    op.drop_table('website_account_users')
    op.drop_index('ix_website_telegram_links_expires_at', table_name='website_telegram_links')
    op.drop_table('website_telegram_links')
    op.drop_table('website_accounts')
    op.drop_index(op.f('ix_blog_slugs_post_id'), table_name='blog_slugs')
    op.drop_table('blog_slugs')
    op.drop_index('ix_blog_posts_public', table_name='blog_posts')
    op.drop_table('blog_posts')
