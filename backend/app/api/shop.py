from __future__ import annotations

import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import idem_key, page, page_params
from app.auth.deps import active_user
from app.db.models import LedgerReason, Order, OrderKind, OrderStatus, User
from app.db.session import get_db
from app.errors import AppError
from app.redis import get_redis
from app.services import billing, payments, settings_store, ton

log = logging.getLogger(__name__)
router = APIRouter()


def order_dict(o: Order) -> dict:
    return {
        'id': str(o.id),
        'kind': o.kind.value,
        'quantity': o.quantity,
        'price_stars': o.price_stars,
        'currency': o.currency,
        'amount_crypto': ton.human(o.amount_nano, ton.BY_CODE[o.currency]) if o.amount_nano and o.currency in ton.BY_CODE else None,
        'status': o.status.value,
        'created_at': o.created_at,
        'paid_at': o.paid_at,
    }


@router.get('/shop')
async def shop(u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    conf = await settings_store.get_all(db)
    return {
        'next_slot_price': settings_store.slot_price(conf, u.slots_purchased),
        'slots_total': u.monitor_slots,
        'free_requests': conf['free_requests'],
        'check_price': conf['check_price'],
        'theme_price': conf['theme_price'],
        'search_tiers': settings_store.search_tiers(conf),
        'referral_join_bonus': conf['referral_join_bonus'],
        'referral_purchase_bonus': conf['referral_purchase_bonus'],
        'custom_min': payments.CUSTOM_MIN,
        'custom_max': payments.CUSTOM_MAX,
        # crypto top-ups: ⭐ per 1 GRAM / 1 USDT at the market rate right now (None = price unavailable)
        'crypto': await ton.rates(await get_redis()) if ton.enabled() else None,
    }


class CreateTonOrder(BaseModel):
    stars: int = Field(ge=payments.CUSTOM_MIN, le=payments.CUSTOM_MAX)
    asset: Literal['gram', 'usdt'] = 'gram'
    sender: str | None = Field(default=None, max_length=80)  # connected wallet; needed for USDT


@router.post('/ton/orders')
async def create_ton_order(body: CreateTonOrder, key: str = Depends(idem_key), u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    """Quotes `stars` in GRAM or USDT at the market rate and returns the messages for the wallet."""
    order, messages = await ton.create_order(db, await get_redis(), u, body.stars, body.asset, body.sender, key)
    return {
        'order_id': str(order.id),
        'stars': order.quantity,
        'asset': body.asset,
        'amount': ton.human(order.amount_nano, ton.ASSETS[body.asset]),
        'messages': messages,
        'expires_at': order.expires_at,
    }


@router.get('/ton/wallet')
async def ton_wallet(address: str, u: User = Depends(active_user)):
    """Balances of the wallet the user connected, for the top-up cards."""
    return await ton.wallet(await get_redis(), address[:80])


class CreateOrder(BaseModel):
    kind: Literal['requests']  # a balance top-up; everything else is paid from the balance
    # a top-up for any amount, 1 star = 1 star of balance
    quantity: int = Field(ge=payments.CUSTOM_MIN, le=payments.CUSTOM_MAX)


@router.post('/orders')
async def create_order(body: CreateOrder, key: str = Depends(idem_key), u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    order = await payments.create_order(db, u, body.kind, key, quantity=body.quantity)
    return {'order_id': str(order.id), 'invoice_link': order.invoice_link}


@router.post('/slots')
async def buy_slot(key: str = Depends(idem_key), u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    """One more monitoring slot, paid from the balance. A retry with the same key never charges twice."""
    lkey = f'slot:{u.id}:{key}'
    if await billing.find(db, lkey) is None:
        price = settings_store.slot_price(await settings_store.get_all(db), u.slots_purchased)
        if await billing.apply(db, u.id, -price, LedgerReason.slot, lkey, 'slot', str(u.slots_purchased + 1)):
            u.monitor_slots += 1
            u.slots_purchased += 1
        await db.commit()
        await db.refresh(u)
    return {'slots_total': u.monitor_slots, 'balance': u.balance}


@router.get('/orders')
async def list_orders(limit: int = 100, cursor: str | None = None, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    rows = (
        await db.execute(
            select(Order)
            .where(Order.user_id == u.id, Order.status.in_([OrderStatus.paid, OrderStatus.refunded]))
            .order_by(Order.created_at.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    ).scalars().all()
    return page([order_dict(o) for o in rows[:limit]], limit, offset, len(rows) > limit)


@router.get('/orders/summary')
async def orders_summary(u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    """Stars credited by the user's paid top-ups, in total and by how they were paid."""
    rows = (
        await db.execute(
            select(Order.currency, func.sum(Order.quantity))
            .where(Order.user_id == u.id, Order.status == OrderStatus.paid, Order.kind == OrderKind.requests)
            .group_by(Order.currency)
        )
    ).all()
    by = {'stars': 0, 'gram': 0, 'usdt': 0}
    for cur, n in rows:
        by[{'TON': 'gram', 'USDT': 'usdt'}.get(cur, 'stars')] += int(n or 0)
    return {'total': sum(by.values()), **by}


@router.get('/orders/{order_id}')
async def get_order(order_id: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    try:
        oid = uuid.UUID(order_id)
    except ValueError as e:
        raise AppError('NOT_FOUND', 'Order not found', status=404) from e
    o = await db.get(Order, oid)
    if o is None or o.user_id != u.id:
        raise AppError('NOT_FOUND', 'Order not found', status=404)
    return order_dict(o)


@router.post('/orders/{order_id}/sync')
async def sync_order(order_id: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    """Called by the app right after Telegram reports the invoice as paid: if the payment
    confirmation has not been processed yet, look it up in the bot's Star transactions now."""
    try:
        oid = uuid.UUID(order_id)
    except ValueError as e:
        raise AppError('NOT_FOUND', 'Order not found', status=404) from e
    o = await db.get(Order, oid)
    if o is None or o.user_id != u.id:
        raise AppError('NOT_FOUND', 'Order not found', status=404)
    if o.status == OrderStatus.created and o.currency != 'XTR':
        r = await get_redis()
        if await r.set('ton:sync_lock', '1', nx=True, ex=3):
            try:
                await ton.poll()
            except Exception:  # noqa: BLE001 — the periodic check will retry
                log.exception('TON sync failed')
        await db.refresh(o)
    elif o.status == OrderStatus.created:
        r = await get_redis()
        if await r.set('stars:sync_lock', '1', nx=True, ex=4):
            try:
                await payments.reconcile(r)
            except Exception:  # noqa: BLE001 — the periodic reconcile will retry
                log.exception('order sync failed')
        await db.refresh(o)
    return order_dict(o)
