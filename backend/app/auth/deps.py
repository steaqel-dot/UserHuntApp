from __future__ import annotations

import logging
import secrets
import time
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.init_data import InitDataError, validate
from app.config import get_settings
from app.db.models import LedgerReason, User
from app.db.session import get_db
from app.errors import AppError
from app.redis import get_redis
from app.services import billing, notifier, settings_store

log = logging.getLogger(__name__)
_ALPH = 'abcdefghijkmnpqrstuvwxyz23456789'


def _code() -> str:
    return ''.join(secrets.choice(_ALPH) for _ in range(8))


async def _rate_limit(user_id: int, limit: int = 90):
    r = await get_redis()
    key = f'rl:{user_id}:{int(time.time() // 60)}'
    n = await r.incr(key)
    if n == 1:
        await r.expire(key, 70)
    if n > limit:
        raise AppError('RATE_LIMITED', 'Too many requests', status=429)


async def current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    s = get_settings()
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('tma '):
        raise AppError('UNAUTHORIZED', 'Telegram initData required', status=401)
    try:
        data = validate(auth[4:], s.bot_token, s.init_data_max_age)
    except InitDataError as e:
        raise AppError('UNAUTHORIZED', str(e), status=401) from e

    tu = data.user
    await _rate_limit(tu.id)
    now = datetime.now(UTC)
    lang = 'ru' if (tu.language_code or '').lower().startswith('ru') else 'en'
    created = (
        await db.execute(
            insert(User)
            .values(
                id=tu.id,
                first_name=tu.first_name,
                username=tu.username,
                photo_url=tu.photo_url,
                language=lang,
                referral_code=_code(),
                is_admin=tu.id in s.admin_ids,
                last_seen_at=now,
            )
            .on_conflict_do_nothing(index_elements=['id'])
            .returning(User.id)
        )
    ).scalar_one_or_none()

    referrer_notify: tuple[int, str, int] | None = None
    if created is not None:
        conf = await settings_store.get_all(db)
        await billing.apply(db, tu.id, conf['free_requests'], LedgerReason.signup_bonus, f'signup:{tu.id}')
        sp = data.start_param or ''
        if not sp:  # opened from the bot's button after /start ref_<code>: the code was kept then
            sp = (await (await get_redis()).getdel(f'startref:{tu.id}')) or ''
            sp = sp.decode() if isinstance(sp, bytes) else sp
        if sp.startswith('ref_'):
            ref = (await db.execute(select(User).where(User.referral_code == sp[4:]))).scalar_one_or_none()
            if ref is not None and ref.id != tu.id and not ref.is_blocked:
                me = await db.get(User, tu.id)
                me.referred_by = ref.id
                bonus = conf['referral_join_bonus']
                if await billing.apply(db, ref.id, bonus, LedgerReason.referral_join, f'refjoin:{tu.id}', 'user', str(tu.id)):
                    referrer_notify = (ref.id, ref.language, bonus)
        await db.commit()
        if referrer_notify:
            rid, rlang, bonus = referrer_notify
            await notifier.send(rid, notifier.tr(rlang)['ref_join'].format(n=bonus), rlang, effect='party')

    user = await db.get(User, tu.id)
    assert user is not None
    changed = False
    for attr, val in (('first_name', tu.first_name), ('username', tu.username), ('photo_url', tu.photo_url)):
        if getattr(user, attr) != val:
            setattr(user, attr, val)
            changed = True
    if tu.id in s.admin_ids and not user.is_admin:
        user.is_admin = True
        changed = True
    if user.last_seen_at is None or now - user.last_seen_at > timedelta(minutes=5):
        user.last_seen_at = now
        changed = True
    if changed:
        await db.commit()
    request.state.user_id = user.id
    return user


async def active_user(user: User = Depends(current_user)) -> User:
    if user.is_blocked:
        raise AppError('BLOCKED', user.block_reason or 'Blocked', status=403)
    return user


async def admin_user(user: User = Depends(active_user)) -> User:
    if not user.is_admin:
        raise AppError('FORBIDDEN', 'Admins only', status=403)
    return user
