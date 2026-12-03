"""Balance in Telegram Stars instead of requests.

Existing balances, ledger rows and paid request packs are converted at 1 request = 3 stars, so
nobody loses value. Request packs are replaced by top-up packs; slots are now paid from the balance.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

RATE = 3
BONUS_KEYS = ('free_requests', 'referral_join_bonus', 'referral_purchase_bonus')
TOPUPS = [(50, 50), (100, 100), (260, 250), (530, 500), (1100, 1000)]  # (stars credited, stars paid)


def upgrade() -> None:
    op.execute("ALTER TYPE ledger_reason ADD VALUE IF NOT EXISTS 'slot'")
    op.execute(f'UPDATE users SET balance = balance * {RATE}')
    op.execute(f'UPDATE ledger SET delta = delta * {RATE}')
    op.execute(f"UPDATE orders SET quantity = quantity * {RATE} WHERE kind = 'requests'")
    for k in BONUS_KEYS:
        op.execute(f"UPDATE settings SET value = to_jsonb((value #>> '{{}}')::int * {RATE}) WHERE key = '{k}' AND jsonb_typeof(value) = 'number'")
    op.execute("DELETE FROM settings WHERE key = 'search_max_checks'")
    op.execute('UPDATE products SET active = false')
    products = sa.table('products', sa.column('quantity', sa.Integer), sa.column('price_stars', sa.Integer), sa.column('active', sa.Boolean), sa.column('sort', sa.Integer))
    op.bulk_insert(products, [{'quantity': q, 'price_stars': p, 'active': True, 'sort': i} for i, (q, p) in enumerate(TOPUPS)])


def downgrade() -> None:
    op.execute(f'UPDATE users SET balance = balance / {RATE}')
    op.execute(f'UPDATE ledger SET delta = delta / {RATE}')
    op.execute(f"UPDATE orders SET quantity = quantity / {RATE} WHERE kind = 'requests'")
    for k in BONUS_KEYS:
        op.execute(f"UPDATE settings SET value = to_jsonb((value #>> '{{}}')::int / {RATE}) WHERE key = '{k}' AND jsonb_typeof(value) = 'number'")
    # the 'slot' ledger_reason value stays: PostgreSQL cannot drop enum values
