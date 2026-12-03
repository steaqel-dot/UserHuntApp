"""Admin-editable business settings stored in the `settings` table, with code defaults."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Setting

DEFAULTS: dict[str, int | list[int]] = {
    'free_requests': 3,
    'slot_prices': [50, 75, 100],  # 2nd, 3rd, 4th+ (last value repeats)
    'free_slots': 1,
    'referral_join_bonus': 3,
    'referral_purchase_bonus': 5,
    'search_target_default': 5,
    'search_max_checks': 150,
}


async def get_all(db: AsyncSession) -> dict:
    rows = (await db.execute(select(Setting))).scalars().all()
    out = dict(DEFAULTS)
    out.update({r.key: r.value for r in rows if r.key in DEFAULTS})
    return out


async def get(db: AsyncSession, key: str):
    return (await get_all(db))[key]


async def put(db: AsyncSession, values: dict):
    for k, v in values.items():
        if k not in DEFAULTS:
            continue
        stmt = insert(Setting).values(key=k, value=v).on_conflict_do_update(index_elements=['key'], set_={'value': v})
        await db.execute(stmt)


def slot_price(settings: dict, slots_purchased: int) -> int:
    prices: list[int] = settings['slot_prices'] or [100]
    return int(prices[min(slots_purchased, len(prices) - 1)])
