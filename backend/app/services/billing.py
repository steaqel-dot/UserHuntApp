"""Balance changes (Telegram Stars). Every change is a ledger row with a unique idempotency key,
applied in the same transaction as the balance update (docs §2.1)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Ledger, LedgerReason, User
from app.errors import AppError


async def apply(
    db: AsyncSession,
    user_id: int,
    delta: int,
    reason: LedgerReason,
    key: str,
    ref_type: str | None = None,
    ref_id: str | None = None,
    allow_partial: bool = False,
) -> Ledger | None:
    """Applies `delta` to the user's balance. Returns the new ledger row, or None if `key`
    was already applied (idempotent replay). Raises INSUFFICIENT_BALANCE on overdraft.
    With allow_partial=True a debit is clamped to the available balance (used for refunds
    of purchased-but-spent stars). Caller commits."""
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()
    if delta < 0 and user.balance + delta < 0:
        if not allow_partial:
            raise AppError('INSUFFICIENT_BALANCE', 'Not enough stars on the balance', status=402)
        delta = -user.balance
    stmt = (
        insert(Ledger)
        .values(user_id=user_id, delta=delta, reason=reason, idempotency_key=key, ref_type=ref_type, ref_id=ref_id)
        .on_conflict_do_nothing(index_elements=['idempotency_key'])
        .returning(Ledger)
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        return None
    user.balance += delta
    return row


async def find(db: AsyncSession, key: str) -> Ledger | None:
    return (await db.execute(select(Ledger).where(Ledger.idempotency_key == key))).scalar_one_or_none()
