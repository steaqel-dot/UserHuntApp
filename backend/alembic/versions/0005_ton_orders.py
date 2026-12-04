"""Top-ups paid in TON through TON Connect.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('orders', sa.Column('currency', sa.String(length=8), server_default='XTR', nullable=False))
    op.add_column('orders', sa.Column('amount_nano', sa.BigInteger(), nullable=True))
    op.add_column('orders', sa.Column('pay_comment', sa.String(length=32), nullable=True))
    op.add_column('orders', sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint('uq_orders_pay_comment', 'orders', ['pay_comment'])


def downgrade() -> None:
    op.drop_constraint('uq_orders_pay_comment', 'orders', type_='unique')
    for c in ('expires_at', 'pay_comment', 'amount_nano', 'currency'):
        op.drop_column('orders', c)
