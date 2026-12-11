"""Search Engine 2.0: the Fragment lot index and the per-block progress of a search.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'fragment_lots',
        sa.Column('username', sa.String(32), primary_key=True),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('price_ton', sa.String(32)),
        sa.Column('ends_at', sa.String(40)),
        sa.Column('seen_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_fragment_lots_seen_at', 'fragment_lots', ['seen_at'])
    # a constant default: no table rewrite on PostgreSQL 11+
    op.add_column('search_jobs', sa.Column('done_mask', sa.BigInteger(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('search_jobs', 'done_mask')
    op.drop_index('ix_fragment_lots_seen_at', table_name='fragment_lots')
    op.drop_table('fragment_lots')
