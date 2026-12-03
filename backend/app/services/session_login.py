"""Logging a service Telegram account in from the admin panel (phone -> code -> optional 2FA).

The half-finished login lives in Redis for a few minutes: the MTProto auth key (encrypted) plus
phone_code_hash, so every step can run on a fresh connection and any web worker can serve it.
"""

from __future__ import annotations

import json
import re
import secrets

from telethon import TelegramClient, errors
from telethon.sessions import StringSession

from app.config import get_settings
from app.db.models import MTProtoSession
from app.errors import AppError
from app.services.crypto import decrypt, encrypt

TTL = 600  # Telegram login codes expire in a few minutes anyway
KEY = 'mtlogin:{}'


def _client(session: str = '') -> TelegramClient:
    s = get_settings()
    if not (s.tg_api_id and s.tg_api_hash and s.session_encryption_key):
        raise AppError('NOT_CONFIGURED', 'TG_API_ID, TG_API_HASH and SESSION_ENCRYPTION_KEY must be set', status=503)
    return TelegramClient(StringSession(session), s.tg_api_id, s.tg_api_hash, device_model='UserHunt checker', receive_updates=False)


def mask(phone: str) -> str:
    return phone[:4] + '•' * max(0, len(phone) - 7) + phone[-3:]


def _norm_phone(raw: str) -> str:
    digits = re.sub(r'\D', '', raw)
    if len(digits) == 11 and digits[0] == '8' and not raw.strip().startswith('+'):
        digits = '7' + digits[1:]  # Russian/Kazakh numbers are often copied as 8 999 ...
    if not 7 <= len(digits) <= 15:
        raise AppError('PHONE_INVALID', 'Phone number looks wrong', status=422)
    return '+' + digits


def _tg_error(e: Exception) -> AppError:
    if isinstance(e, errors.FloodWaitError):
        return AppError('LOGIN_FLOOD', f'Telegram asks to wait {e.seconds} s', status=429, details={'seconds': e.seconds})
    table = {
        errors.PhoneNumberInvalidError: ('PHONE_INVALID', 'Phone number is invalid'),
        errors.PhoneNumberBannedError: ('PHONE_BANNED', 'This number is banned in Telegram'),
        errors.PhoneCodeInvalidError: ('CODE_INVALID', 'Wrong code'),
        errors.PhoneCodeExpiredError: ('CODE_EXPIRED', 'Code expired, start again'),
        errors.PasswordHashInvalidError: ('PASSWORD_INVALID', 'Wrong 2FA password'),
    }
    for cls, (code, msg) in table.items():
        if isinstance(e, cls):
            return AppError(code, msg, status=422)
    return AppError('LOGIN_FAILED', f'Telegram error: {type(e).__name__}', status=502)


async def _load(r, flow_id: str, admin_id: int) -> dict:
    raw = await r.get(KEY.format(flow_id))
    st = json.loads(raw) if raw else None
    if not st or st['admin'] != admin_id:
        raise AppError('LOGIN_EXPIRED', 'Login expired, start again', status=410)
    return st


async def _save(r, flow_id: str, st: dict):
    await r.set(KEY.format(flow_id), json.dumps(st), ex=TTL)


async def start(r, admin_id: int, phone_raw: str) -> dict:
    phone = _norm_phone(phone_raw)
    client = _client()
    await client.connect()
    try:
        sent = await client.send_code_request(phone)
        session = client.session.save()
    except errors.RPCError as e:
        raise _tg_error(e) from e
    finally:
        await client.disconnect()
    flow_id = secrets.token_urlsafe(16)
    st = {'admin': admin_id, 'phone': phone, 'hash': sent.phone_code_hash, 'session': encrypt(session).decode(), 'step': 'code'}
    await _save(r, flow_id, st)
    return {'flow_id': flow_id, 'next': 'code', 'phone_masked': mask(phone)}


async def _finish(db, client: TelegramClient, phone: str) -> dict:
    me = await client.get_me()
    row = MTProtoSession(phone_masked=mask(phone), session_enc=encrypt(client.session.save()))
    db.add(row)
    await db.commit()
    return {'next': 'done', 'session_id': row.id, 'phone_masked': row.phone_masked, 'name': me.first_name or '', 'has_username': bool(me.username)}


async def submit(r, db, admin_id: int, flow_id: str, code: str | None = None, password: str | None = None) -> dict:
    st = await _load(r, flow_id, admin_id)
    client = _client(decrypt(st['session'].encode()))
    await client.connect()
    try:
        try:
            if st['step'] == 'code':
                if not code:
                    raise AppError('CODE_REQUIRED', 'Enter the code', status=422)
                await client.sign_in(phone=st['phone'], code=re.sub(r'\D', '', code), phone_code_hash=st['hash'])
            else:
                if not password:
                    raise AppError('PASSWORD_REQUIRED', 'Enter the 2FA password', status=422)
                await client.sign_in(password=password)
        except errors.SessionPasswordNeededError:
            st['step'] = 'password'
            st['session'] = encrypt(client.session.save()).decode()
            await _save(r, flow_id, st)
            return {'next': 'password', 'phone_masked': mask(st['phone'])}
        except errors.RPCError as e:
            if isinstance(e, errors.PhoneCodeExpiredError):
                await r.delete(KEY.format(flow_id))
            raise _tg_error(e) from e
        result = await _finish(db, client, st['phone'])
        await r.delete(KEY.format(flow_id))
        return result
    finally:
        await client.disconnect()
