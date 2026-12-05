from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import page, page_params
from app.auth.deps import active_user, current_user
from app.db.models import Favorite, Ledger, LedgerReason, Monitor, Order, OrderStatus, SearchJob, SupportMessage, User
from app.config import get_settings
from app.db.session import get_db
from app.errors import AppError
from app.services import notifier, settings_store

router = APIRouter()


async def me_dict(db: AsyncSession, u: User) -> dict:
    used = (await db.execute(select(func.count()).where(Monitor.user_id == u.id, Monitor.active.is_(True)))).scalar_one()
    favs = (await db.execute(select(func.count()).where(Favorite.user_id == u.id))).scalar_one()
    found = (await db.execute(select(func.coalesce(func.sum(SearchJob.found), 0)).where(SearchJob.user_id == u.id))).scalar_one()
    unread = (
        await db.execute(select(func.count()).where(SupportMessage.user_id == u.id, SupportMessage.from_admin.is_(True), SupportMessage.read_at.is_(None)))
    ).scalar_one()
    return {
        'id': u.id,
        'first_name': u.first_name,
        'username': u.username,
        'photo_url': u.photo_url,
        'language': u.language,
        'balance': u.balance,
        'monitor_slots': u.monitor_slots,
        'theme_unlocked': u.theme_unlocked,
        'monitors_used': used,
        'favorites_count': favs,
        'found_total': int(found),
        'support_unread': unread,
        'referral_code': u.referral_code,
        'is_admin': u.is_admin,
        'is_blocked': u.is_blocked,
        'can_notify': u.can_notify,
        'created_at': u.created_at,
        'bot_username': get_settings().bot_username,
        'mini_app_short_name': get_settings().mini_app_short_name,
    }


@router.get('/me')
async def get_me(u: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await me_dict(db, u)


class MePatch(BaseModel):
    language: Literal['ru', 'en']


@router.patch('/me')
async def patch_me(body: MePatch, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    u.language = body.language
    await db.commit()
    return await me_dict(db, u)


@router.post('/me/notifications')
async def enable_notifications(u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    """Verifies the bot can actually write to the user by sending a real message."""
    err = await notifier.send(u.id, notifier.tr(u.language)['notify_on'], u.language, effect='like')
    if err:
        raise AppError('NOTIFY_FORBIDDEN', 'Open the bot chat and press Start, then try again', status=409, details=err)
    u.can_notify = True
    await db.commit()
    return await me_dict(db, u)


@router.get('/ledger')
async def ledger(limit: int = 100, cursor: str | None = None, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    rows = (
        await db.execute(
            select(Ledger).where(Ledger.user_id == u.id).order_by(Ledger.id.desc()).offset(offset).limit(limit + 1)
        )
    ).scalars().all()
    items = [{'id': r.id, 'delta': r.delta, 'reason': r.reason.value, 'created_at': r.created_at} for r in rows[:limit]]
    return page(items, limit, offset, len(rows) > limit)


@router.get('/referrals')
async def referrals(u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    conf = await settings_store.get_all(db)
    invited = (await db.execute(select(func.count()).where(User.referred_by == u.id))).scalar_one()
    paid_sub = select(Order.user_id).where(Order.status == OrderStatus.paid).distinct().subquery()
    purchased = (
        await db.execute(select(func.count()).select_from(User).join(paid_sub, paid_sub.c.user_id == User.id).where(User.referred_by == u.id))
    ).scalar_one()
    earned = (
        await db.execute(
            select(func.coalesce(func.sum(Ledger.delta), 0)).where(
                Ledger.user_id == u.id, Ledger.reason.in_([LedgerReason.referral_join, LedgerReason.referral_purchase])
            )
        )
    ).scalar_one()
    recent_rows = (
        await db.execute(
            select(User.first_name, User.created_at, paid_sub.c.user_id.is_not(None))
            .outerjoin(paid_sub, paid_sub.c.user_id == User.id)
            .where(User.referred_by == u.id)
            .order_by(User.created_at.desc())
            .limit(20)
        )
    ).all()
    return {
        'link_code': u.referral_code,
        'invited': invited,
        'purchased': purchased,
        'earned': int(earned),
        'bonus_join': conf['referral_join_bonus'],
        'bonus_purchase': conf['referral_purchase_bonus'],
        'recent': [{'first_name': n or '—', 'joined_at': c, 'purchased': bool(p)} for n, c, p in recent_rows],
    }
