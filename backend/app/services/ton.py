"""Balance top-ups paid in GRAM (the TON network's coin) or USDT (a jetton on TON) from the
user's own wallet through TON Connect.

The app asks for a quote, the user's wallet sends exactly that amount to TON_WALLET with the
order's comment, and the server spots the transfer on-chain (toncenter) and credits the ⭐ that
were quoted. Crediting goes through payments.complete(), so it is idempotent per order and per
transaction, exactly like Stars payments."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import re
import secrets
import uuid
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Asset:
    code: str  # Order.currency
    decimals: int
    step: int  # amounts are rounded up to this many base units so they read cleanly
    label: str


GRAM = Asset('TON', 9, 1_000_000, 'GRAM')  # 0.001 GRAM
USDT = Asset('USDT', 6, 10_000, 'USDT')  # 0.01 USDT
ASSETS = {'gram': GRAM, 'usdt': USDT}
BY_CODE = {a.code: a for a in ASSETS.values()}
USDT_MASTER = 'EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs'
JETTON_GAS = 50_000_000  # 0.05 GRAM attached to a USDT transfer; the unspent part comes back
COMMENT = re.compile(r'^UH[A-Z2-9]{8}$')
_ALPH = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
RATE_KEY = 'ton:usd'  # {asset code: USD price}


def enabled() -> bool:
    return bool(get_settings().ton_wallet)


def human(units: int, a: Asset) -> str:
    return f'{units / 10**a.decimals:.{3 if a is GRAM else 2}f}'.rstrip('0').rstrip('.')


# ------------------------------------------------------------------ market rates
async def _fetch_usd() -> dict[str, float]:
    """USD prices of GRAM and USDT: tonapi first, CoinGecko as a fallback."""
    async with httpx.AsyncClient(timeout=6) as c:
        try:
            r = await c.get('https://tonapi.io/v2/rates', params={'tokens': 'ton,usdt', 'currencies': 'usd'})
            r.raise_for_status()
            rates_ = r.json()['rates']
            return {'TON': float(rates_['TON']['prices']['USD']), 'USDT': float(rates_['USDT']['prices']['USD'])}
        except Exception as e:  # noqa: BLE001
            log.warning('tonapi rates failed: %r', e)
        r = await c.get('https://api.coingecko.com/api/v3/simple/price', params={'ids': 'the-open-network,tether', 'vs_currencies': 'usd'})
        r.raise_for_status()
        d = r.json()
        return {'TON': float(d['the-open-network']['usd']), 'USDT': float(d['tether']['usd'])}


async def usd_prices(redis) -> dict[str, float]:
    cached = await redis.get(RATE_KEY)
    if cached:
        return json.loads(cached)
    prices = await _fetch_usd()
    if not all(v > 0 for v in prices.values()):
        raise ValueError('bad price')
    await redis.set(RATE_KEY, json.dumps(prices), ex=60)
    return prices


async def rates(redis) -> dict[str, float | None]:
    """⭐ of balance that 1 GRAM / 1 USDT buys right now; None while prices are unavailable."""
    try:
        p = await usd_prices(redis)
    except Exception as e:  # noqa: BLE001
        log.warning('TON prices unavailable: %r', e)
        return {'gram': None, 'usdt': None}
    star = get_settings().star_usd
    return {'gram': p['TON'] / star, 'usdt': p['USDT'] / star}


def units_for(stars: int, rate: float, a: Asset) -> int:
    return math.ceil(stars / rate * 10**a.decimals / a.step) * a.step


# ------------------------------------------------------------------ addresses
def _crc16(data: bytes) -> int:
    c = 0
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


def parse_address(a: str) -> tuple[int, bytes]:
    """(workchain, 32-byte hash) from a raw «0:hex» or a user-friendly base64 address."""
    a = a.strip()
    if ':' in a:
        wc, h = a.split(':', 1)
        raw = bytes.fromhex(h)
        if len(raw) != 32:
            raise ValueError('bad address')
        return int(wc), raw
    try:
        b = base64.urlsafe_b64decode(a.replace('+', '-').replace('/', '_') + '=' * (-len(a) % 4))
    except Exception as e:  # noqa: BLE001
        raise ValueError('bad address') from e
    if len(b) != 36 or _crc16(b[:34]) != int.from_bytes(b[34:], 'big'):
        raise ValueError('bad address')
    return (b[1] - 256 if b[1] > 127 else b[1]), b[2:34]


def friendly(a: str, bounceable: bool = True) -> str:
    wc, h = parse_address(a)
    tag = (0x11 if bounceable else 0x51) | (0x80 if get_settings().ton_network == 'testnet' else 0)
    body = bytes([tag, wc & 0xFF]) + h
    return base64.urlsafe_b64encode(body + _crc16(body).to_bytes(2, 'big')).decode()


def same_address(a: str, b: str) -> bool:
    try:
        return parse_address(a) == parse_address(b)
    except ValueError:
        return False


# ------------------------------------------------------------------ message bodies as BOCs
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


class Bits:
    """Builder of a single cell (no references), enough for a comment or a jetton transfer."""

    def __init__(self):
        self.s = ''

    def uint(self, v: int, n: int) -> Bits:
        if n:
            self.s += format(v, f'0{n}b')
        return self

    def coins(self, v: int) -> Bits:
        n = (v.bit_length() + 7) // 8
        return self.uint(n, 4).uint(v, 8 * n)

    def address(self, a: str) -> Bits:
        wc, h = parse_address(a)
        return self.uint(0b100, 3).uint(wc & 0xFF, 8).uint(int.from_bytes(h, 'big'), 256)

    def text(self, t: str) -> Bits:
        for byte in t.encode():
            self.uint(byte, 8)
        return self

    def boc(self) -> str:
        n = len(self.s)
        if n > 1023:
            raise ValueError('does not fit one cell')
        bits = self.s if n % 8 == 0 else self.s + '1' + '0' * (7 - n % 8)  # completion tag
        data = int(bits, 2).to_bytes(len(bits) // 8, 'big') if bits else b''
        cell = bytes([0, (n + 7) // 8 + n // 8]) + data
        size = len(cell)
        off = 1 if size < 256 else 2
        boc = b'\xb5\xee\x9c\x72' + bytes([0x41, off, 1, 1, 0]) + size.to_bytes(off, 'big') + b'\x00' + cell
        return base64.b64encode(boc + _crc32c(boc).to_bytes(4, 'little')).decode()


def comment_payload(text: str) -> str:
    """Text-comment message body (32 zero bits + UTF-8), as TON Connect expects."""
    return Bits().uint(0, 32).text(text).boc()


def jetton_transfer_payload(amount: int, to: str, response: str, comment: str, query_id: int) -> str:
    """TEP-74 jetton `transfer` to our wallet with the comment as an inline forward payload."""
    b = Bits().uint(0x0F8A7EA5, 32).uint(query_id, 64).coins(amount).address(to).address(response)
    b.uint(0, 1)  # no custom payload
    b.coins(1)  # 1 nanoGRAM forwarded, so our wallet gets the transfer notification with the comment
    b.uint(0, 1).uint(0, 32).text(comment)  # forward payload inline: a text comment
    return b.boc()


# ------------------------------------------------------------------ toncenter
def _toncenter() -> tuple[str, dict]:
    s = get_settings()
    base = s.toncenter_url or ('https://testnet.toncenter.com/api/v3' if s.ton_network == 'testnet' else 'https://toncenter.com/api/v3')
    return base.rstrip('/'), ({'X-API-Key': s.toncenter_api_key} if s.toncenter_api_key else {})


async def _get(path: str, params: dict) -> dict:
    base, headers = _toncenter()
    async with httpx.AsyncClient(timeout=10, headers=headers) as c:
        r = await c.get(f'{base}/{path}', params=params)
        r.raise_for_status()
        return r.json()


async def _fetch_transactions(limit: int = 100) -> list[dict]:
    return (await _get('transactions', {'account': get_settings().ton_wallet, 'limit': limit, 'sort': 'desc'})).get('transactions', [])


async def _fetch_jetton_transfers(limit: int = 100) -> list[dict]:
    params = {'owner_address': get_settings().ton_wallet, 'direction': 'in', 'jetton_master': USDT_MASTER, 'limit': limit, 'sort': 'desc'}
    return (await _get('jetton/transfers', params)).get('jetton_transfers', [])


async def _usdt_wallet(owner: str) -> tuple[str, int] | None:
    """The owner's USDT jetton wallet and its balance, or None if they never held USDT."""
    d = await _get('jetton/wallets', {'owner_address': owner, 'jetton_address': USDT_MASTER, 'limit': 1})
    w = (d.get('jetton_wallets') or [None])[0]
    return (w['address'], int(w.get('balance') or 0)) if w else None


async def _gram_balance(owner: str) -> int:
    d = await _get('walletStates', {'address': owner})
    w = (d.get('wallets') or [None])[0]
    return int(w.get('balance') or 0) if w else 0


async def wallet(redis, owner: str) -> dict:
    """What the connected wallet holds: GRAM and USDT, as coins and in USD. Cached for 20 s per wallet."""
    if not enabled():
        raise AppError('PAYMENT_UNAVAILABLE', 'Crypto payments are off', status=503)
    try:
        wc, h = parse_address(owner)
    except ValueError as e:
        raise AppError('VALIDATION', 'Bad wallet address', status=422) from e
    raw = f'{wc}:{h.hex().upper()}'
    key = f'ton:wallet:{raw}'
    cached = await redis.get(key)
    if cached:
        return json.loads(cached)
    try:
        gram = await _gram_balance(raw)
        if not get_settings().toncenter_api_key:
            await asyncio.sleep(1.1)  # toncenter allows 1 rps without a key
        usdt = (await _usdt_wallet(raw) or (None, 0))[1]
    except Exception as e:  # noqa: BLE001
        log.warning('wallet balance failed: %r', e)
        raise AppError('UPSTREAM', 'Wallet balance unavailable', status=502) from e
    try:
        p = await usd_prices(redis)
    except Exception:  # noqa: BLE001
        p = {}
    g, u = gram / 10**GRAM.decimals, usdt / 10**USDT.decimals
    out = {
        'address': friendly(raw, bounceable=False),
        'gram': g,
        'usdt': u,
        'gram_usd': round(g * p['TON'], 2) if 'TON' in p else None,
        'usdt_usd': round(u * p['USDT'], 2) if 'USDT' in p else None,
    }
    await redis.set(key, json.dumps(out), ex=20)
    return out


# ------------------------------------------------------------------ orders
async def create_order(db: AsyncSession, redis, user: User, stars: int, asset: str, sender: str | None, key: str) -> tuple[Order, list[dict]]:
    """Returns the order and the messages the wallet must send."""
    s = get_settings()
    if not enabled():
        raise AppError('PAYMENT_UNAVAILABLE', 'Crypto payments are off', status=503)
    a = ASSETS.get(asset)
    if a is None:
        raise AppError('VALIDATION', 'Unknown asset', status=422)
    if not payments.CUSTOM_MIN <= stars <= payments.CUSTOM_MAX:
        raise AppError('VALIDATION', 'Amount out of range', status=422)
    okey = f'{user.id}:ton:{key}'
    order = (await db.execute(select(Order).where(Order.idempotency_key == okey))).scalar_one_or_none()
    if order is None:
        rate = (await rates(redis))[asset]
        if rate is None:
            raise AppError('PAYMENT_UNAVAILABLE', 'Price is unavailable, try again in a minute', status=503)
        order = Order(
            id=uuid.uuid4(),
            user_id=user.id,
            kind=OrderKind.requests,
            quantity=stars,
            price_stars=0,  # nothing paid in Stars; the crypto amount is amount_nano
            currency=a.code,
            amount_nano=units_for(stars, rate, a),  # base units of the asset (nanoGRAM / microUSDT)
            pay_comment='UH' + ''.join(secrets.choice(_ALPH) for _ in range(8)),
            expires_at=datetime.now(UTC) + timedelta(seconds=s.ton_quote_ttl),
            idempotency_key=okey,
        )
    elif BY_CODE.get(order.currency) is not a:
        raise AppError('VALIDATION', 'Idempotency key reused for another asset', status=409)
    if a is GRAM:
        messages = [{'address': friendly(s.ton_wallet, bounceable=False), 'amount': str(order.amount_nano), 'payload': comment_payload(order.pay_comment)}]
    else:
        if not sender:
            raise AppError('VALIDATION', 'Connect a wallet first', status=422)
        try:
            parse_address(sender)
        except ValueError as e:
            raise AppError('VALIDATION', 'Bad wallet address', status=422) from e
        jw = await _usdt_wallet(sender)
        if jw is None or jw[1] < order.amount_nano:
            raise AppError(
                'INSUFFICIENT_FUNDS', 'Not enough USDT in the connected wallet', status=409,
                details={'need': human(order.amount_nano, a), 'have': human(jw[1] if jw else 0, a)},
            )
        payload = jetton_transfer_payload(order.amount_nano, s.ton_wallet, sender, order.pay_comment, secrets.randbits(63))
        messages = [{'address': friendly(jw[0]), 'amount': str(JETTON_GAS), 'payload': payload}]
    if order not in db:
        db.add(order)
    await db.commit()
    return order, messages


# ------------------------------------------------------------------ spotting the transfer
def _incoming_gram(tx: dict) -> tuple[str, int, str] | None:
    """(comment, nanoGRAM, tx hash) of a successful incoming GRAM transfer with a text comment."""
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


def _incoming_usdt(t: dict) -> tuple[str, int, str] | None:
    """(comment, microUSDT, tx hash) of a successful incoming USDT transfer with a text comment."""
    if t.get('transaction_aborted') or not same_address(t.get('jetton_master') or '', USDT_MASTER):
        return None  # a look-alike token never counts
    if not same_address(t.get('destination') or '', get_settings().ton_wallet):
        return None
    decoded = t.get('decoded_forward_payload') or {}
    comment = (decoded.get('comment') or '').strip() if decoded.get('type') == 'text_comment' else ''
    try:
        amount = int(t.get('amount') or 0)
    except (TypeError, ValueError):
        return None
    if not comment or amount <= 0 or not t.get('transaction_hash'):
        return None
    return comment.upper(), amount, t['transaction_hash']


async def _credit(asset: Asset, comment: str, units: int, tx_hash: str) -> bool:
    notify: list[tuple[int, str, str]] = []
    async with sessionmaker()() as db:
        order = (await db.execute(select(Order).where(Order.pay_comment == comment).with_for_update())).scalar_one_or_none()
        if order is None or order.status != OrderStatus.created or order.currency != asset.code:
            return False
        if units < order.amount_nano:
            # underpaid: credit what was paid, at the quoted rate, never more
            part = order.quantity * units // order.amount_nano
            if part <= 0:
                log.warning('order %s: %s units of %s are too little to credit', order.id, units, asset.code)
                return False
            order.quantity = part
        if not await payments.complete(db, order, f'{asset.code.lower()}:{tx_hash}', notify):
            return False
        await db.commit()
    for uid, lang, text in notify:
        await notifier.send(uid, text, lang, effect='party')
    return True


async def poll() -> dict:
    """Credits every GRAM/USDT order whose transfer has arrived. Safe to run any number of times."""
    if not enabled():
        return {'seen': 0, 'credited': 0}
    found: list[tuple[Asset, tuple[str, int, str]]] = []
    seen = 0
    for asset, fetch, parse in ((GRAM, _fetch_transactions, _incoming_gram), (USDT, _fetch_jetton_transfers, _incoming_usdt)):
        try:
            items = await fetch()
        except Exception as e:  # noqa: BLE001 — the other asset can still be checked
            log.warning('fetching %s transfers failed: %r', asset.code, e)
            continue
        seen += len(items)
        if not get_settings().toncenter_api_key:
            await asyncio.sleep(1.1)  # toncenter allows 1 request a second without a key
        found += [(asset, got) for got in map(parse, items) if got is not None and COMMENT.match(got[0])]
    credited = 0
    for asset, (comment, units, tx_hash) in found:
        try:
            credited += await _credit(asset, comment, units, tx_hash)
        except Exception:  # noqa: BLE001 — one bad transfer must not hold back the rest
            log.exception('crediting %s transfer %s failed', asset.code, tx_hash)
    return {'seen': seen, 'credited': credited}


def manifest() -> dict:
    s = get_settings()
    return {
        'url': s.mini_app_origin_url.rstrip('/'),
        'name': 'UserHunt',
        'iconUrl': f'{s.public_origin}/api/ton/icon.png',
    }
