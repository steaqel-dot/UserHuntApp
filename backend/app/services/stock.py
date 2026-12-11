"""The free-name stock (Search Engine 2.0).

Account budget nobody uses would be lost: the burst bucket of a paced account is full, the night is
quiet. The checker spends exactly that budget (PRIORITY_WARM: only when nobody else waits, only on
an account whose bucket is nearly full) on names users are likely to look for: the filters of recent
searches, or a few popular defaults. Free ones simply land in the shared base (`usernames`).

A new search takes fresh free names that match its filters from the stock (filters["warm"], frozen
like Fragment lots) and checks them first. Every one is checked again before it is shown, so a name
taken in the meantime is never reported as free; a find then costs about one account call instead of
several.
"""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import SearchJob, UsernameState, UStatus
from app.services.generator import Spec, fits_pattern, matches

log = logging.getLogger(__name__)

HOLD_KEY = 'hold:{}'
SCAN = 3000  # newest fresh free names looked at for one search
DEFAULT_FILTERS = (
    ({'length_min': 5, 'length_max': 6, 'chars': 'letters'}, 'auto', None),
    ({'length_min': 6, 'length_max': 7, 'chars': 'letters'}, 'auto', None),
    ({'length_min': 7, 'length_max': 8, 'chars': 'letters'}, 'auto', None),
    ({'length_min': 6, 'length_max': 8}, 'generator', 'word'),
    ({'length_min': 5, 'length_max': 7}, 'generator', 'pronounceable'),
)
_KEEP = ('length_min', 'length_max', 'chars', 'allow_underscore', 'starts_with', 'ends_with', 'contains', 'words')
_rng = random.SystemRandom()


def _fresh_since() -> datetime:
    return datetime.now(UTC) - timedelta(hours=get_settings().warm_fresh_hours)


async def size(db: AsyncSession) -> int:
    q = select(func.count()).select_from(UsernameState).where(UsernameState.last_status == UStatus.free, UsernameState.checked_at >= _fresh_since())
    return (await db.execute(q)).scalar_one()


async def demand_spec(db: AsyncSession) -> Spec:
    """What to fill the stock with: the filters of a recent search (what people really look for),
    or a popular default. Always the v2 generator, regular names."""
    rows = (
        await db.execute(
            select(SearchJob.filters, SearchJob.mode, SearchJob.pattern)
            .where(SearchJob.created_at >= datetime.now(UTC) - timedelta(days=7))
            .order_by(SearchJob.created_at.desc())
            .limit(100)
        )
    ).all()
    pool = [(f, m, p) for f, m, p in rows if (f or {}).get('category', 'regular') != 'collectible']
    if pool and _rng.random() < 0.8:
        f, m, p = _rng.choice(pool)
        filters = {k: f[k] for k in _KEEP if k in f}
    else:
        filters, m, p = (dict(x) if isinstance(x, dict) else x for x in _rng.choice(DEFAULT_FILTERS))
    filters.update(category='regular', gen=2)
    return Spec.from_filters(filters, m, p)


async def take(db: AsyncSession, redis, spec: Spec, user_id: int, limit: int) -> list[str]:
    """Fresh free names from the stock for a new search: matching its filters, not held for another user."""
    rows = (
        await db.execute(
            select(UsernameState.username)
            .where(UsernameState.last_status == UStatus.free, UsernameState.checked_at >= _fresh_since())
            .order_by(UsernameState.checked_at.desc())
            .limit(SCAN)
        )
    ).scalars().all()
    fit = [u for u in rows if matches(u, spec) and fits_pattern(u, spec)]
    if not fit or limit <= 0:
        return []
    try:
        held = await redis.mget([HOLD_KEY.format(u) for u in fit])
    except Exception:  # noqa: BLE001
        held = [None] * len(fit)
    me = str(user_id).encode()
    free = [u for u, h in zip(fit, held, strict=True) if h is None or h == me]
    _rng.shuffle(free)  # two searches started together do not race for the same names
    return free[:limit]
