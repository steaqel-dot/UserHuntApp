"""Telegram Stars payments. Credits are granted ONLY from successful_payment (docs §1.6)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from aiogram.types import LabeledPrice
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.instance import get_bot
from app.db.models import LedgerReason, Monitor, Order, OrderKind, OrderStatus, Product, User
from app.db.session import sessionmaker
from app.errors import AppError
from app.services import billing, notifier, settings_store

log = logging.getLogger(__name__)

TITLES = {
    'ru': {'requests': ('+{n} ⭐ на баланс UserHunt', 'Пополнение баланса UserHunt: поиски, проверки и слоты оплачиваются с баланса'),
           'slot': ('Слот мониторинга UserHunt', 'Дополнительный слот мониторинга username. Навсегда.')},
    'en': {'requests': ('+{n} ⭐ UserHunt balance', 'UserHunt balance top-up: searches, checks and slots are paid from the balance'),
           'slot': ('UserHunt monitoring slot', 'One more username monitoring slot. Forever.')},
}


CUSTOM_MIN = 10  # top-up for any amount: 1 star = 1 request, no bonus
CUSTOM_MAX = 10_000


async def create_order(db: AsyncSession, user: User, kind: str, product_id: int | None, key: str, quantity: int | None = None) -> Order:
    okey = f'{user.id}:{key}'
    existing = (await db.execute(select(Order).where(Order.idempotency_key == okey))).scalar_one_or_none()
    if existing is not None:
        return existing

    if kind == 'requests' and not product_id and quantity is not None:
        if not CUSTOM_MIN <= quantity <= CUSTOM_MAX:
            raise AppError('VALIDATION', 'Amount out of range', status=422)
        product = None
        price = quantity
    elif kind == 'requests':
        product = await db.get(Product, product_id) if product_id else None
        if product is None or not product.active:
            raise AppError('NOT_FOUND', 'Product not found', status=404)
        quantity, price = product.quantity, product.price_stars
    elif kind == 'slot':
        product = None
        quantity, price = 1, settings_store.slot_price(await settings_store.get_all(db), user.slots_purchased)
    else:
        raise AppError('VALIDATION', 'Unknown order kind', status=422)

    order = Order(
        id=uuid.uuid4(),
        user_id=user.id,
        kind=OrderKind(kind),
        product_id=product.id if product else None,
        quantity=quantity,
        price_stars=price,
        idempotency_key=okey,
    )
    t = TITLES.get(user.language, TITLES['en'])[kind]
    try:
        order.invoice_link = await get_bot().create_invoice_link(
            title=t[0].format(n=quantity)[:32],
            description=t[1][:255],
            payload=str(order.id),
            currency='XTR',  # Telegram Stars; provider_token is not used for XTR
            prices=[LabeledPrice(label=t[0].format(n=quantity)[:32], amount=price)],
        )
    except Exception as e:  # noqa: BLE001
        log.exception('createInvoiceLink failed')
        raise AppError('PAYMENT_UNAVAILABLE', 'Telegram did not create the invoice', status=502) from e
    db.add(order)
    await db.commit()
    return order


async def validate_pre_checkout(user_id: int, payload: str, currency: str, total_amount: int) -> str | None:
    """Returns None if the payment may proceed, else a user-facing error."""
    try:
        oid = uuid.UUID(payload)
    except ValueError:
        return 'Unknown order'
    async with sessionmaker()() as db:
        order = await db.get(Order, oid)
        user = await db.get(User, user_id)
        if order is None or order.user_id != user_id:
            return 'Unknown order'
        if order.status != OrderStatus.created:
            return 'This order is already processed'
        if user is None or user.is_blocked:
            return 'Account blocked'
        if currency != 'XTR' or total_amount != order.price_stars:
            return 'Price changed, please reopen the shop'
        if order.kind == OrderKind.slot:
            expected = settings_store.slot_price(await settings_store.get_all(db), user.slots_purchased)
            if expected != order.price_stars:
                return 'Slot price changed, please reopen the shop'
    return None


async def on_successful_payment(user_id: int, payload: str, charge_id: str, currency: str, total_amount: int):
    notify: list[tuple[int, str, str]] = []
    async with sessionmaker()() as db:
        try:
            oid = uuid.UUID(payload)
        except ValueError:
            oid = None
        order = (await db.execute(select(Order).where(Order.id == oid).with_for_update())).scalar_one_or_none() if oid else None
        if order is None or order.user_id != user_id:
            # Money was taken for something we cannot match: refund immediately, never keep it.
            log.error('successful_payment for unknown order %s from %s; refunding', payload, user_id)
            try:
                await get_bot().refund_star_payment(user_id=user_id, telegram_payment_charge_id=charge_id)
            except Exception:  # noqa: BLE001
                log.exception('automatic refund failed for charge %s', charge_id)
            return
        if not await complete(db, order, charge_id, notify):
            return
        await db.commit()
    for uid, lang, text in notify:
        await notifier.send(uid, text, lang, effect='party')


async def complete(db: AsyncSession, order: Order, charge_id: str, notify: list[tuple[int, str, str]]) -> bool:
    """Marks a locked order paid and grants what it bought (plus the referrer's first-purchase
    bonus). Shared by Stars and TON payments. The caller commits and then sends `notify`."""
    if order.status == OrderStatus.paid:
        return False  # duplicate update
    user_id = order.user_id
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()
    prior_paid = (
        await db.execute(select(func.count()).where(Order.user_id == user_id, Order.status == OrderStatus.paid))
    ).scalar_one()
    order.status = OrderStatus.paid
    order.paid_at = datetime.now(UTC)
    order.telegram_payment_charge_id = charge_id
    tr = notifier.tr(user.language)
    if order.kind == OrderKind.requests:
        await billing.apply(db, user_id, order.quantity, LedgerReason.purchase, f'order:{order.id}', 'order', str(order.id))
        notify.append((user_id, user.language, tr['paid_requests'].format(n=order.quantity)))
    else:
        user.monitor_slots += 1
        user.slots_purchased += 1
        notify.append((user_id, user.language, tr['paid_slot'].format(n=user.monitor_slots)))
    if prior_paid == 0 and user.referred_by:
        ref = await db.get(User, user.referred_by)
        bonus = await settings_store.get(db, 'referral_purchase_bonus')
        if ref is not None and await billing.apply(
            db, ref.id, bonus, LedgerReason.referral_purchase, f'refbuy:{user_id}', 'user', str(user_id)
        ):
            notify.append((ref.id, ref.language, notifier.tr(ref.language)['ref_buy'].format(n=bonus)))
    return True


RECONCILE_KEY = 'stars:tx_offset'


async def reconcile(redis) -> dict:
    """Credits orders that Telegram has been paid for but whose successful_payment never reached us
    (webhook down, deploy in progress, errors). Reads the bot's Star transactions (oldest first),
    resuming from a saved offset and always re-reading the last page. Idempotent: an order is credited
    once, keyed by the order itself; unknown or foreign payloads are left alone (never auto-refunded here)."""
    bot = get_bot()
    offset = int(await redis.get(RECONCILE_KEY) or 0)
    seen = credited = 0
    while True:
        page = (await bot.get_star_transactions(offset=offset, limit=100)).transactions
        seen += len(page)
        for tx in page:
            src = tx.source
            payload = getattr(src, 'invoice_payload', None)
            if getattr(src, 'type', None) != 'user' or not payload or getattr(src, 'transaction_type', None) not in (None, 'invoice_payment'):
                continue
            try:
                oid = uuid.UUID(payload)
            except ValueError:
                continue
            async with sessionmaker()() as db:
                order = await db.get(Order, oid)
            if order is None or order.status != OrderStatus.created or order.user_id != src.user.id or order.price_stars != tx.amount:
                continue
            log.warning('reconcile: order %s was paid (tx %s) but not credited; crediting now', order.id, tx.id)
            try:
                await on_successful_payment(src.user.id, payload, tx.id, 'XTR', tx.amount)
            except Exception:  # noqa: BLE001 — one bad order must not hold back the others
                log.exception('reconcile: crediting order %s failed', order.id)
                continue
            credited += 1
        if len(page) < 100:
            await redis.set(RECONCILE_KEY, max(0, offset + len(page) - 100))
            break
        offset += len(page)
    return {'transactions_seen': seen, 'credited': credited}


async def webhook_health() -> dict:
    from app.config import get_settings

    info = await get_bot().get_webhook_info()
    return {
        'mode': get_settings().bot_mode,
        'url': info.url,
        'pending_update_count': info.pending_update_count,
        'last_error_date': info.last_error_date,
        'last_error_message': info.last_error_message,
        'allowed_updates': info.allowed_updates,
    }


async def refund(db: AsyncSession, order: Order) -> Order:
    """Admin refund: returns Stars via refundStarPayment and takes back what was granted."""
    if order.status != OrderStatus.paid or not order.telegram_payment_charge_id:
        raise AppError('VALIDATION', 'Only paid orders can be refunded', status=409)
    if order.currency != 'XTR':
        raise AppError('VALIDATION', 'TON payments are returned manually from the wallet', status=409)
    await get_bot().refund_star_payment(user_id=order.user_id, telegram_payment_charge_id=order.telegram_payment_charge_id)
    user = (await db.execute(select(User).where(User.id == order.user_id).with_for_update())).scalar_one()
    if order.kind == OrderKind.requests:
        await billing.apply(db, user.id, -order.quantity, LedgerReason.refund, f'orderrefund:{order.id}', 'order', str(order.id), allow_partial=True)
    else:
        user.monitor_slots = max(1, user.monitor_slots - 1)
        user.slots_purchased = max(0, user.slots_purchased - 1)
        active = (
            await db.execute(select(Monitor.id).where(Monitor.user_id == user.id, Monitor.active.is_(True)).order_by(Monitor.created_at.desc()))
        ).scalars().all()
        excess = active[: max(0, len(active) - user.monitor_slots)]
        if excess:
            await db.execute(delete(Monitor).where(Monitor.id.in_(excess)))
    order.status = OrderStatus.refunded
    order.refunded_at = datetime.now(UTC)
    await db.commit()
    await notifier.send(user.id, notifier.tr(user.language)['refunded'], user.language)
    return order
