"""Balance top-ups paid in TON from the user's own wallet (TON Connect).

The app asks for a quote, the user's wallet sends exactly that amount to TON_WALLET with the
order's comment, and the server spots the transfer on-chain (toncenter) and credits the ⭐ that
were quoted. Crediting goes through payments.complete(), so it is idempotent per order and per
transaction, exactly like Stars payments."""

from __future__ import annotations

import base64
import logging
import math
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Order, OrderKind, OrderStatus, User
from app.db.session import sessionmaker
from app.errors import AppError
from app.services import notifier, payments

log = logging.getLogger(__name__)

NANO = 1_000_000_000
STEP = 1_000_000  # amounts are rounded up to 0.001 TON so they read cleanly in the wallet
COMMENT = re.compile(r'^UH[A-Z2-9]{8}$')
_ALPH = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
RATE_KEY = 'ton:usd'


def enabled() -> bool:
    return bool(get_settings().ton_wallet)


# ------------------------------------------------------------------ market rate
async def _fetch_ton_usd() -> float:
    """TON's market price in USD: tonapi first, CoinGecko as a fallback."""
    async with httpx.AsyncClient(timeout=6) as c:
        try:
            r = await c.get('https://tonapi.io/v2/rates', params={'tokens': 'ton', 'currencies': 'usd'})
            r.raise_for_status()
            return float(r.json()['rates']['TON']['prices']['USD'])
        except Exception as e:  # noqa: BLE001
            log.warning('tonapi rate failed: %r', e)
        r = await c.get('https://api.coingecko.com/api/v3/simple/price', params={'ids': 'the-open-network', 'vs_currencies': 'usd'})
        r.raise_for_status()
        return float(r.json()['the-open-network']['usd'])


async def ton_usd(redis) -> float:
    cached = await redis.get(RATE_KEY)
    if cached:
        return float(cached)
    usd = await _fetch_ton_usd()
    if not usd > 0:
        raise ValueError('bad TON price')
    await redis.set(RATE_KEY, str(usd), ex=60)
    return usd


async def stars_per_ton(redis) -> float | None:
    """How many ⭐ of balance 1 TON buys right now; None if the price is unavailable."""
    try:
        return await ton_usd(redis) / get_settings().star_usd
    except Exception as e:  # noqa: BLE001
        log.warning('TON price unavailable: %r', e)
        return None


def nano_for(stars: int, rate: float) -> int:
    return math.ceil(stars / rate * NANO / STEP) * STEP


# ------------------------------------------------------------------ transfer comment as a BOC
_CRC = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0x82F63B78 if _c & 1 else _c >> 1
    _CRC.append(_c)


def _crc32c(data: bytes) -> int:
    c = 0xFFFFFFFF
    for b in data:
        c = _CRC[(c ^ b) & 0xFF] ^ (c >> 8)
    return c ^ 0xFFFFFFFF


def comment_payload(text: str) -> str:
    """base64 BOC of a text-comment message body (32 zero bits + UTF-8), as TON Connect expects."""
    data = b'\x00\x00\x00\x00' + text.encode()
    if len(data) > 127:
        raise ValueError('comment too long for one cell')
    cell = bytes([0, 2 * len(data)]) + data  # no refs, whole bytes
    boc = b'\xb5\xee\x9c\x72' + bytes([0x41, 1, 1, 1, 0, len(cell), 0]) + cell
    return base64.b64encode(boc + _crc32c(boc).to_bytes(4, 'little')).decode()


# ------------------------------------------------------------------ orders
async def create_order(db: AsyncSession, redis, user: User, stars: int, key: str) -> Order:
    s = get_settings()
    if not enabled():
        raise AppError('PAYMENT_UNAVAILABLE', 'TON payments are off', status=503)
    okey = f'{user.id}:ton:{key}'
    existing = (await db.execute(select(Order).where(Order.idempotency_key == okey))).scalar_one_or_none()
    if existing is not None:
        return existing
    if not payments.CUSTOM_MIN <= stars <= payments.CUSTOM_MAX:
        raise AppError('VALIDATION', 'Amount out of range', status=422)
    rate = await stars_per_ton(redis)
    if rate is None:
        raise AppError('PAYMENT_UNAVAILABLE', 'TON price is unavailable, try again in a minute', status=503)
    order = Order(
        id=uuid.uuid4(),
        user_id=user.id,
        kind=OrderKind.requests,
        quantity=stars,
        price_stars=0,  # nothing paid in Stars; revenue in TON is amount_nano
        currency='TON',
        amount_nano=nano_for(stars, rate),
        pay_comment='UH' + ''.join(secrets.choice(_ALPH) for _ in range(8)),
        expires_at=datetime.now(UTC) + timedelta(seconds=s.ton_quote_ttl),
        idempotency_key=okey,
    )
    db.add(order)
    await db.commit()
    return order


def order_payment(o: Order) -> dict:
    """What the app hands to the wallet."""
    return {
        'address': get_settings().ton_wallet,
        'amount_nano': str(o.amount_nano),
        'comment': o.pay_comment,
        'payload': comment_payload(o.pay_comment or ''),
        'expires_at': o.expires_at,
    }


# ------------------------------------------------------------------ spotting the transfer
def _toncenter() -> tuple[str, dict]:
    s = get_settings()
    base = s.toncenter_url or ('https://testnet.toncenter.com/api/v3' if s.ton_network == 'testnet' else 'https://toncenter.com/api/v3')
    return base.rstrip('/'), ({'X-API-Key': s.toncenter_api_key} if s.toncenter_api_key else {})


async def _fetch_transactions(limit: int = 100) -> list[dict]:
    base, headers = _toncenter()
    async with httpx.AsyncClient(timeout=10, headers=headers) as c:
        r = await c.get(f'{base}/transactions', params={'account': get_settings().ton_wallet, 'limit': limit, 'sort': 'desc'})
        r.raise_for_status()
        return r.json().get('transactions', [])


def _incoming(tx: dict) -> tuple[str, int, str] | None:
    """(comment, nanotons, tx hash) of a successful incoming transfer with a text comment."""
    m = tx.get('in_msg') or {}
    if not m.get('source') or m.get('bounced') or (tx.get('description') or {}).get('aborted'):
        return None
    decoded = (m.get('message_content') or {}).get('decoded') or {}
    comment = (decoded.get('comment') or '').strip() if decoded.get('type') == 'text_comment' else ''
    try:
        value = int(m.get('value') or 0)
    except (TypeError, ValueError):
        return None
    if not comment or value <= 0 or not tx.get('hash'):
        return None
    return comment.upper(), value, tx['hash']


async def poll() -> dict:
    """Credits every TON order whose transfer has arrived. Safe to run any number of times."""
    if not enabled():
        return {'seen': 0, 'credited': 0}
    txs = await _fetch_transactions()
    credited = 0
    for tx in txs:
        got = _incoming(tx)
        if got is None or not COMMENT.match(got[0]):
            continue
        comment, value, tx_hash = got
        notify: list[tuple[int, str, str]] = []
        try:
            async with sessionmaker()() as db:
                order = (await db.execute(select(Order).where(Order.pay_comment == comment).with_for_update())).scalar_one_or_none()
                if order is None or order.status != OrderStatus.created or order.currency != 'TON':
                    continue
                if value < order.amount_nano:
                    # underpaid: credit what was paid, at the quoted rate, never more
                    part = order.quantity * value // order.amount_nano
                    if part <= 0:
                        log.warning('TON order %s: %s nanoton is too little to credit', order.id, value)
                        continue
                    order.quantity = part
                if await payments.complete(db, order, f'ton:{tx_hash}', notify):
                    await db.commit()
                    credited += 1
        except Exception:  # noqa: BLE001 — one bad transfer must not hold back the rest
            log.exception('crediting TON transfer %s failed', tx_hash)
            continue
        for uid, lang, text in notify:
            await notifier.send(uid, text, lang, effect='party')
    return {'seen': len(txs), 'credited': credited}


def manifest() -> dict:
    s = get_settings()
    return {
        'url': s.mini_app_origin_url.rstrip('/'),
        'name': 'UserHunt',
        'iconUrl': f'{s.public_origin}/api/ton/icon.png',
    }

