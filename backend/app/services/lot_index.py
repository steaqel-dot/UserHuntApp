"""Fragment lot index (Search Engine 2.0): lots that can be bought now, read from Fragment's public
listing pages instead of one page per guessed name.

* The checker refreshes the general index every FRAGMENT_INDEX_MINUTES from a few listing pages
  (for sale / on auction, a few sort orders, ~500 lots each).
* A search for Fragment names with a prefix / part / suffix also asks Fragment's own search for that
  text once, when it is created.
* The lots matching the search's filters are frozen into the job (filters["lots"]) and checked first,
  on Fragment only: no account call is spent on them. Each one is still looked up on its own lot page
  before it is shown, so a lot sold in the meantime is never reported as available.

Fragment has no official API; when the markup changes the index simply stays empty and searches work
as before.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import FragmentLot
from app.db.session import sessionmaker
from app.services.fragment import FragmentClient, FragmentError, FragmentInfo
from app.services.generator import Spec, fits_pattern, matches
from app.services.rarescore import rare_score

log = logging.getLogger(__name__)

PAGES = (('sale', 'price_asc'), ('sale', 'listed'), ('auction', 'ending'), ('auction', 'price_asc'))
QUERY_PAGES = (('sale', 'price_asc'), ('auction', 'ending'))
FRESH = timedelta(hours=2)  # lots seen within this time are used by searches
KEEP = timedelta(days=1)  # older rows are removed


async def _store(db: AsyncSession, lots: dict[str, FragmentInfo]) -> None:
    now = datetime.now(UTC)
    for name, info in lots.items():
        values = {'status': info.status, 'price_ton': info.price_ton, 'ends_at': info.ends_at, 'seen_at': now}
        await db.execute(insert(FragmentLot).values(username=name, **values).on_conflict_do_update(index_elements=['username'], set_=values))


async def refresh(client: FragmentClient, query: str = '') -> int:
    """Reads the listing pages and stores what can be bought now. Returns the number of lots seen."""
    seen: dict[str, FragmentInfo] = {}
    for filter_, sort in PAGES if not query else QUERY_PAGES:
        try:
            seen.update(await client.listing(query, filter_, sort))
        except FragmentError as e:
            log.warning('fragment listing %s/%s/%s failed: %s', query, filter_, sort, e)
    async with sessionmaker()() as db:
        await _store(db, seen)
        if not query:
            await db.execute(delete(FragmentLot).where(FragmentLot.seen_at < datetime.now(UTC) - KEEP))
        await db.commit()
    return len(seen)


async def lots_for(db: AsyncSession, spec: Spec, limit: int) -> list[str]:
    """Fresh lots that match the filters (and the generator pattern), rarest-looking first."""
    rows = (await db.execute(select(FragmentLot.username).where(FragmentLot.seen_at >= datetime.now(UTC) - FRESH))).scalars().all()
    fit = [u for u in rows if matches(u, spec) and fits_pattern(u, spec)]
    fit.sort(key=lambda u: (-rare_score(u), u))
    return fit[:limit]
