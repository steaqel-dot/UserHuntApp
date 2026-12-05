"""Premium «by meaning» generator, unlocked once from the balance.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('theme_unlocked', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE ledger_reason ADD VALUE IF NOT EXISTS 'premium'")


def downgrade() -> None:
    op.drop_column('users', 'theme_unlocked')
    # the 'premium' ledger_reason value stays: PostgreSQL cannot drop enum values
