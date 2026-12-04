"""Telegram Stars charge ids can be longer than 128 characters.

A longer id made the UPDATE of a paid order fail, so the payment was never credited.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('orders', 'telegram_payment_charge_id', type_=sa.Text(), existing_type=sa.String(length=128), existing_nullable=True)


def downgrade() -> None:
    op.alter_column(
        'orders', 'telegram_payment_charge_id', type_=sa.String(length=128), existing_type=sa.Text(), existing_nullable=True,
        postgresql_using='left(telegram_payment_charge_id, 128)',
    )
