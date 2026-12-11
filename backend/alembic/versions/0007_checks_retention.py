"""Indexes for pruning the check log: by age, and the two tables that point at checks.

Built CONCURRENTLY so a large production table is not locked while they are created.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

INDEXES = (
    ('ix_checks_checked_at', 'checks', ['checked_at']),
    ('ix_usernames_last_check_id', 'usernames', ['last_check_id']),
    ('ix_search_results_check_id', 'search_results', ['check_id']),
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for name, table, cols in INDEXES:
            op.create_index(name, table, cols, postgresql_concurrently=True, if_not_exists=True)


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name, table, _ in INDEXES:
            op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)
