"""Persisting check outcomes and building username cards for the API."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Check, Favorite, Monitor, UsernameState, UStatus
from app.services import validation
from app.services.checker import Outcome
from app.services.rarescore import rare_score


async def record(db: AsyncSession, out: Outcome) -> Check:
    """Stores the outcome in `checks` and updates `usernames` (last known state).
    Errors are stored in the audit trail but never overwrite a known good status."""
    now = datetime.now(UTC)
    chk = Check(
        username=out.username,
        status=UStatus(out.status),
        source=out.source,
        fragment=out.fragment,
        error_code=out.error_code,
        checked_at=now,
    )
    db.add(chk)
    await db.flush()
    values = dict(
        last_status=chk.status, last_check_id=chk.id, fragment=out.fragment, error_code=out.error_code, checked_at=now
    )
    stmt = insert(UsernameState).values(username=out.username, **values)
    if out.status == 'error':
        stmt = stmt.on_conflict_do_nothing(index_elements=['username'])
    else:
        stmt = stmt.on_conflict_do_update(index_elements=['username'], set_=values)
    await db.execute(stmt)
    return chk


def _card(username: str, st: UsernameState | None, chk: Check | None, fav: bool, mon: bool) -> dict:
    status = chk.status.value if chk is not None else (st.last_status.value if st else None)
    frag = chk.fragment if chk is not None else (st.fragment if st else None)
    checked_at = chk.checked_at if chk is not None else (st.checked_at if st else None)
    error_code = chk.error_code if chk is not None else (st.error_code if st else None)
    return {
        'username': username,
        'status': status,
        'rare_score': rare_score(username),
        'collectible': validation.collectible_only(username) or (status or '').startswith('fragment') or bool(frag and frag.get('status') not in (None, 'unavailable', 'unknown')),
        'fragment': frag if frag and frag.get('status') not in ('unavailable',) else None,
        'checked_at': checked_at,
        'error_code': error_code,
        'is_favorite': fav,
        'is_monitored': mon,
    }


async def cards(db: AsyncSession, user_id: int, usernames: list[str], checks: dict[str, Check] | None = None) -> list[dict]:
    """Cards for many usernames. `checks` overrides the last-known state with a specific check
    (e.g. search results show the check made by that search)."""
    if not usernames:
        return []
    states = {s.username: s for s in (await db.execute(select(UsernameState).where(UsernameState.username.in_(usernames)))).scalars()}
    favs = set((await db.execute(select(Favorite.username).where(Favorite.user_id == user_id, Favorite.username.in_(usernames)))).scalars())
    mons = set(
        (
            await db.execute(
                select(Monitor.username).where(Monitor.user_id == user_id, Monitor.active.is_(True), Monitor.username.in_(usernames))
            )
        ).scalars()
    )
    checks = checks or {}
    return [_card(u, states.get(u), checks.get(u), u in favs, u in mons) for u in usernames]


async def card(db: AsyncSession, user_id: int, username: str) -> dict:
    return (await cards(db, user_id, [username]))[0]
