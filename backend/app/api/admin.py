from __future__ import annotations

import json
import time
import uuid
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import cast, func, or_, select, String
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import idem_key, job_dict, now, page, page_params
from app.api.monitors import monitor_dict
from app.api.shop import order_dict, product_dict
from app.auth.deps import admin_user
from app.db.models import (
    Check,
    LedgerReason,
    Monitor,
    MTProtoSession,
    Order,
    OrderStatus,
    Product,
    SearchJob,
    SessionStatus,
    SupportMessage,
    User,
)
from app.db.session import get_db
from app.errors import AppError
from app.redis import get_redis
from app.services import billing, notifier, payments, session_login, settings_store, support

router = APIRouter(prefix='/admin', dependencies=[Depends(admin_user)])


@router.get('/stats')
async def stats(db: AsyncSession = Depends(get_db)):
    t = now()
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)

    async def scalar(q):
        return (await db.execute(q)).scalar_one() or 0

    paid = Order.status == OrderStatus.paid
    sess_counts = dict((await db.execute(select(MTProtoSession.status, func.count()).group_by(MTProtoSession.status))).all())
    min_due = await scalar(select(func.min(Monitor.next_check_at)).where(Monitor.active.is_(True), Monitor.next_check_at < t))
    r = await get_redis()
    checker = json.loads(await r.get('checker:stats') or '{}')
    last_ok = int(await r.get('fragment:last_ok') or 0)
    last_fail = int(await r.get('fragment:last_fail') or 0)
    return {
        'users_total': await scalar(select(func.count()).select_from(User)),
        'users_today': await scalar(select(func.count()).where(User.created_at >= day)),
        'active_7d': await scalar(select(func.count()).where(User.last_seen_at >= t - timedelta(days=7))),
        'stars_total': await scalar(select(func.sum(Order.price_stars)).where(paid)),
        'stars_30d': await scalar(select(func.sum(Order.price_stars)).where(paid, Order.paid_at >= t - timedelta(days=30))),
        'searches_today': await scalar(select(func.count()).where(SearchJob.created_at >= day)),
        'checks_today': await scalar(select(func.count()).where(Check.checked_at >= day)),
        'monitors_active': await scalar(select(func.count()).where(Monitor.active.is_(True))),
        'support_unread': await scalar(select(func.count()).where(SupportMessage.from_admin.is_(False), SupportMessage.read_at.is_(None))),
        'checker': {
            'sessions_active': sess_counts.get(SessionStatus.active, 0),
            'sessions_cooldown': sess_counts.get(SessionStatus.cooldown, 0),
            'sessions_dead': sess_counts.get(SessionStatus.dead, 0),
            'capacity_per_hour': checker.get('capacity_per_hour', 0) if time.time() - checker.get('ts', 0) < 120 else 0,
            'checker_online': time.time() - checker.get('ts', 0) < 120,
            'monitor_lag_seconds': (t - min_due).total_seconds() if min_due else 0,
            'fragment_parser_ok': None if not (last_ok or last_fail) else last_ok >= last_fail,
        },
    }


def user_dict(u: User, spent: int = 0) -> dict:
    return {
        'id': u.id,
        'first_name': u.first_name,
        'username': u.username,
        'balance': u.balance,
        'monitor_slots': u.monitor_slots,
        'is_blocked': u.is_blocked,
        'is_admin': u.is_admin,
        'stars_spent': int(spent or 0),
        'created_at': u.created_at,
        'last_seen_at': u.last_seen_at,
    }


@router.get('/users')
async def users(q: str = '', limit: int = 50, cursor: str | None = None, db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    spent = (
        select(Order.user_id, func.sum(Order.price_stars).label('spent')).where(Order.status == OrderStatus.paid).group_by(Order.user_id).subquery()
    )
    stmt = select(User, spent.c.spent).outerjoin(spent, spent.c.user_id == User.id)
    q = q.strip().lstrip('@')
    if q:
        like = f'%{q.lower()}%'
        stmt = stmt.where(or_(cast(User.id, String) == q, func.lower(User.username).like(like), func.lower(User.first_name).like(like)))
    rows = (await db.execute(stmt.order_by(User.created_at.desc()).offset(offset).limit(limit + 1))).all()
    return page([user_dict(u, s) for u, s in rows[:limit]], limit, offset, len(rows) > limit)


class UserAction(BaseModel):
    delta: int | None = Field(default=None, ge=-100000, le=100000)
    reason: str | None = Field(default=None, max_length=256)


@router.post('/users/{user_id}/{action}')
async def user_action(user_id: int, action: Literal['block', 'unblock', 'balance', 'slots'], body: UserAction, admin: User = Depends(admin_user), db: AsyncSession = Depends(get_db)):
    u = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if u is None:
        raise AppError('NOT_FOUND', 'User not found', status=404)
    if action == 'block':
        if u.id == admin.id:
            raise AppError('VALIDATION', 'You cannot block yourself', status=409)
        u.is_blocked, u.block_reason = True, body.reason
    elif action == 'unblock':
        u.is_blocked, u.block_reason = False, None
    elif action == 'balance':
        if not body.delta:
            raise AppError('VALIDATION', 'delta required', status=422)
        await billing.apply(db, u.id, body.delta, LedgerReason.admin_adjust, f'admin:{admin.id}:{uuid.uuid4().hex}', 'admin', str(admin.id), allow_partial=True)
    elif action == 'slots':
        if not body.delta:
            raise AppError('VALIDATION', 'delta required', status=422)
        u.monitor_slots = max(1, u.monitor_slots + body.delta)
    await db.commit()
    await db.refresh(u)
    return user_dict(u)


class GrantIn(BaseModel):
    user: str = Field(min_length=1, max_length=64, description='@username or Telegram ID')
    amount: int = Field(ge=-100000, le=100000)
    notify: bool = True


@router.post('/grant')
async def grant(body: GrantIn, key: str = Depends(idem_key), admin: User = Depends(admin_user), db: AsyncSession = Depends(get_db)):
    """Gives (or takes back, with a negative amount) stars by @username or ID."""
    if body.amount == 0:
        raise AppError('VALIDATION', 'Amount must not be 0', status=422)
    ref = body.user.strip().lstrip('@').strip()
    cond = cast(User.id, String) == ref if ref.isdigit() else func.lower(User.username) == ref.lower()
    u = (await db.execute(select(User).where(cond))).scalar_one_or_none()
    if u is None:
        raise AppError('USER_NOT_FOUND', 'This user has not opened UserHunt yet', status=404)
    row = await billing.apply(db, u.id, body.amount, LedgerReason.admin_adjust, f'grant:{admin.id}:{key}', 'admin', str(admin.id), allow_partial=True)
    await db.commit()
    await db.refresh(u)
    notified = False
    if row is not None and body.notify and row.delta > 0:
        err = await notifier.send(u.id, notifier.tr(u.language)['granted'].format(n=row.delta, balance=u.balance), u.language, effect='party')
        notified = err is None
    return {'user': user_dict(u), 'applied': row.delta if row is not None else 0, 'replay': row is None, 'notified': notified}


@router.get('/payments')
async def payments_list(limit: int = 100, cursor: str | None = None, db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    rows = (
        await db.execute(
            select(Order, User.first_name)
            .join(User, User.id == Order.user_id)
            .where(Order.status != OrderStatus.created)
            .order_by(Order.created_at.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    ).all()
    items = [
        {**order_dict(o), 'user_id': o.user_id, 'user_name': name, 'telegram_payment_charge_id': o.telegram_payment_charge_id}
        for o, name in rows[:limit]
    ]
    return page(items, limit, offset, len(rows) > limit)


@router.get('/payments/health')
async def payments_health():
    """Is Telegram delivering payments to us? Webhook state plus the last automatic reconciliation."""
    r = await get_redis()
    try:
        webhook = await payments.webhook_health()
    except Exception as e:  # noqa: BLE001
        webhook = {'error': f'{type(e).__name__}: {e}'[:300]}
    return {'webhook': webhook, 'last_reconcile': json.loads(await r.get('stars:last_reconcile') or 'null')}


@router.post('/payments/reconcile')
async def payments_reconcile():
    """Credits orders paid in Telegram whose payment notification never reached the server."""
    try:
        res = await payments.reconcile(await get_redis())
    except Exception as e:  # noqa: BLE001
        raise AppError('RECONCILE_FAILED', f'Telegram refused: {e}', status=502) from e
    await (await get_redis()).set('stars:last_reconcile', json.dumps({**res, 'at': int(time.time())}))
    return res


@router.post('/payments/{order_id}/refund')
async def refund(order_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    o = (await db.execute(select(Order).where(Order.id == order_id).with_for_update())).scalar_one_or_none()
    if o is None:
        raise AppError('NOT_FOUND', 'Order not found', status=404)
    try:
        o = await payments.refund(db, o)
    except AppError:
        raise
    except Exception as e:  # noqa: BLE001 — Telegram rejected the refund
        raise AppError('REFUND_FAILED', f'Telegram refused: {e}', status=502) from e
    name = (await db.get(User, o.user_id)).first_name
    return {**order_dict(o), 'user_id': o.user_id, 'user_name': name, 'telegram_payment_charge_id': o.telegram_payment_charge_id}


class ProductIn(BaseModel):
    id: int = 0
    quantity: int = Field(ge=1, le=100000)
    price_stars: int = Field(ge=1, le=100000)


class TierIn(BaseModel):
    depth: int = Field(ge=10, le=10000)
    price: int = Field(ge=0, le=100000)


class PricesIn(BaseModel):
    products: list[ProductIn] = Field(max_length=12)
    slot_prices: list[int] = Field(min_length=1, max_length=20)
    free_requests: int = Field(ge=0, le=1000)
    referral_join_bonus: int = Field(ge=0, le=1000)
    referral_purchase_bonus: int = Field(ge=0, le=1000)
    search_target_default: int = Field(ge=1, le=20)
    check_price: int = Field(ge=0, le=100000)
    search_tiers: list[TierIn] = Field(min_length=1, max_length=8)


async def _prices(db: AsyncSession) -> dict:
    conf = await settings_store.get_all(db)
    prods = (await db.execute(select(Product).where(Product.active.is_(True)).order_by(Product.sort, Product.quantity))).scalars().all()
    return {
        'products': [product_dict(p) for p in prods],
        'slot_prices': conf['slot_prices'],
        'free_requests': conf['free_requests'],
        'referral_join_bonus': conf['referral_join_bonus'],
        'referral_purchase_bonus': conf['referral_purchase_bonus'],
        'search_target_default': conf['search_target_default'],
        'check_price': conf['check_price'],
        'search_tiers': settings_store.search_tiers(conf),
    }


@router.get('/prices')
async def get_prices(db: AsyncSession = Depends(get_db)):
    return await _prices(db)


@router.put('/prices')
async def put_prices(body: PricesIn, db: AsyncSession = Depends(get_db)):
    if any(p < 1 for p in body.slot_prices):
        raise AppError('VALIDATION', 'Slot prices must be ≥ 1', status=422)
    existing = {p.id: p for p in (await db.execute(select(Product))).scalars()}
    keep: set[int] = set()
    for i, p in enumerate(sorted(body.products, key=lambda x: x.quantity)):
        row = existing.get(p.id)
        # an existing product whose price/quantity changes is kept as history and replaced by a new row,
        # so already-created invoices keep their original terms
        if row is not None and row.active and row.quantity == p.quantity and row.price_stars == p.price_stars:
            row.sort = i
            keep.add(row.id)
        else:
            new = Product(quantity=p.quantity, price_stars=p.price_stars, active=True, sort=i)
            db.add(new)
            await db.flush()
            keep.add(new.id)
    for pid, row in existing.items():
        if pid not in keep:
            row.active = False
    tiers = sorted(body.search_tiers, key=lambda t: t.depth)
    if len({t.depth for t in tiers}) != len(tiers):
        raise AppError('VALIDATION', 'Search depths must be different', status=422)
    values = body.model_dump(exclude={'products', 'search_tiers'})
    values.update(search_depths=[t.depth for t in tiers], search_prices=[t.price for t in tiers])
    await settings_store.put(db, values)
    await db.commit()
    return await _prices(db)


@router.get('/searches')
async def searches(limit: int = 100, cursor: str | None = None, db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    rows = (
        await db.execute(
            select(SearchJob, User.first_name).join(User, User.id == SearchJob.user_id).order_by(SearchJob.created_at.desc()).offset(offset).limit(limit + 1)
        )
    ).all()
    return page([{**job_dict(j), 'user_id': j.user_id, 'user_name': n} for j, n in rows[:limit]], limit, offset, len(rows) > limit)


@router.get('/monitors')
async def monitors(limit: int = 200, cursor: str | None = None, db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    rows = (
        await db.execute(
            select(Monitor, User.first_name).join(User, User.id == Monitor.user_id).where(Monitor.active.is_(True)).order_by(Monitor.created_at.desc()).offset(offset).limit(limit + 1)
        )
    ).all()
    return page([{**monitor_dict(m), 'user_id': m.user_id, 'user_name': n} for m, n in rows[:limit]], limit, offset, len(rows) > limit)


@router.get('/sessions')
async def sessions(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(MTProtoSession).order_by(MTProtoSession.id))).scalars().all()
    today = now().date()
    return [
        {
            'id': s.id,
            'phone_masked': s.phone_masked,
            'status': s.status.value,
            'cooldown_until': s.cooldown_until if s.cooldown_until and s.cooldown_until > now() else None,
            'checks_today': s.checks_today if s.checks_day == today else 0,
            'last_used_at': s.last_used_at,
            'last_error': s.last_error,
        }
        for s in rows
    ]


# ---------- adding checker accounts from the panel ----------
class LoginStartIn(BaseModel):
    phone: str = Field(min_length=5, max_length=32)


class LoginStepIn(BaseModel):
    code: str | None = Field(default=None, max_length=16)
    password: str | None = Field(default=None, max_length=256)


@router.post('/sessions/login')
async def session_login_start(body: LoginStartIn, admin: User = Depends(admin_user)):
    """Step 1: Telegram sends a login code to the service account."""
    return await session_login.start(await get_redis(), admin.id, body.phone)


@router.post('/sessions/login/{flow_id}')
async def session_login_step(flow_id: str, body: LoginStepIn, admin: User = Depends(admin_user), db: AsyncSession = Depends(get_db)):
    """Step 2 (code) and, when the account has 2FA, step 3 (password). The checker picks the account up within a minute."""
    return await session_login.submit(await get_redis(), db, admin.id, flow_id, body.code, body.password)


@router.delete('/sessions/{session_id}', status_code=204)
async def session_remove(session_id: int, db: AsyncSession = Depends(get_db)):
    row = await db.get(MTProtoSession, session_id)
    if row is None:
        raise AppError('NOT_FOUND', 'Session not found', status=404)
    await db.delete(row)
    await db.commit()


# ---------------------------------------------------------------- support chat
class SupportReply(BaseModel):
    text: str = Field(min_length=1, max_length=support.MAX_LEN)


@router.get('/support')
async def support_threads(limit: int = 50, cursor: str | None = None, db: AsyncSession = Depends(get_db)):
    """Users who wrote to support, newest conversation first, with what is still unanswered."""
    limit, offset = page_params(limit, cursor)
    last = select(SupportMessage.user_id, func.max(SupportMessage.id).label('last_id')).group_by(SupportMessage.user_id).subquery()
    unread = (
        select(SupportMessage.user_id, func.count().label('n'))
        .where(SupportMessage.from_admin.is_(False), SupportMessage.read_at.is_(None))
        .group_by(SupportMessage.user_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(User, SupportMessage, unread.c.n)
            .join(last, last.c.user_id == User.id)
            .join(SupportMessage, SupportMessage.id == last.c.last_id)
            .outerjoin(unread, unread.c.user_id == User.id)
            .order_by(last.c.last_id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    ).all()
    items = [
        {'user': {'id': u.id, 'first_name': u.first_name, 'username': u.username}, 'last': support.msg_dict(m), 'unread': int(n or 0)}
        for u, m, n in rows[:limit]
    ]
    return page(items, limit, offset, len(rows) > limit)


@router.get('/support/{user_id}')
async def support_thread(user_id: int, before: int | None = None, limit: int = 50, db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user_id)
    if u is None:
        raise AppError('NOT_FOUND', 'User not found', status=404)
    rows, more = await support.history(db, user_id, before, max(1, min(limit, 100)))
    out = {'user': {'id': u.id, 'first_name': u.first_name, 'username': u.username}, 'items': [support.msg_dict(m) for m in rows], 'has_more': more}
    if not before:
        await support.mark_read(db, user_id, admin_side=True)
    return out


@router.post('/support/{user_id}')
async def support_answer(user_id: int, body: SupportReply, admin: User = Depends(admin_user), db: AsyncSession = Depends(get_db)):
    out = support.msg_dict(await support.from_admin(db, admin.id, user_id, body.text))
    await support.mark_read(db, user_id, admin_side=True)
    return out
