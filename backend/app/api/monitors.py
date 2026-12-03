from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import now, parse_username
from app.auth.deps import active_user
from app.db.models import Monitor, User
from app.db.session import get_db
from app.errors import AppError
from app.services import settings_store, validation
from app.services.rarescore import rare_score

router = APIRouter()


def monitor_dict(m: Monitor) -> dict:
    return {
        'id': m.id,
        'username': m.username,
        'last_status': m.last_status.value if m.last_status else None,
        'last_checked_at': m.last_checked_at,
        'next_check_at': m.next_check_at,
        'rare_score': rare_score(m.username),
        'fragment_price_ton': str(m.last_price_ton) if m.last_price_ton is not None else None,
        'created_at': m.created_at,
    }


@router.get('/monitors')
async def list_monitors(u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(Monitor).where(Monitor.user_id == u.id, Monitor.active.is_(True)).order_by(Monitor.created_at))
    ).scalars().all()
    conf = await settings_store.get_all(db)
    return {
        'items': [monitor_dict(m) for m in rows],
        'slots_total': u.monitor_slots,
        'slots_used': len(rows),
        'next_slot_price': settings_store.slot_price(conf, u.slots_purchased),
        'can_notify': u.can_notify,
    }


class AddMonitors(BaseModel):
    usernames: list[str] = Field(min_length=1, max_length=50)


@router.post('/monitors')
async def add_monitors(body: AddMonitors, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    await db.refresh(u, with_for_update=True)  # serialise concurrent adds against the slot count
    existing = set(
        (await db.execute(select(Monitor.username).where(Monitor.user_id == u.id, Monitor.active.is_(True)))).scalars()
    )
    free = u.monitor_slots - len(existing)
    if free <= 0:
        raise AppError('NO_FREE_SLOTS', 'No free monitoring slots', status=409)

    added: list[str] = []
    skipped: list[dict] = []
    seen: set[str] = set()
    for raw in body.usernames:
        name = validation.normalize(raw)
        if name in seen:
            continue
        seen.add(name)
        if validation.issue(name):
            skipped.append({'username': name, 'reason': 'invalid'})
        elif name in existing:
            skipped.append({'username': name, 'reason': 'duplicate'})
        elif len(added) >= free:
            skipped.append({'username': name, 'reason': 'no_slots'})
        else:
            db.add(Monitor(user_id=u.id, username=name, next_check_at=now(), active=True))
            added.append(name)
    await db.commit()
    return {'added': added, 'skipped': skipped}


@router.delete('/monitors/{name}', status_code=204)
async def remove_monitor(name: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(Monitor).where(Monitor.user_id == u.id, Monitor.username == parse_username(name)))
    await db.commit()


async def used_slots(db: AsyncSession, user_id: int) -> int:
    return (await db.execute(select(func.count()).where(Monitor.user_id == user_id, Monitor.active.is_(True)))).scalar_one()
