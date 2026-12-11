"""Manual check, username cards, favorites, share."""

from __future__ import annotations

import logging
import uuid

from aiogram.types import InlineQueryResultPhoto
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import idem_key, page, page_params, parse_username
from app.auth.deps import active_user
from app.bot.instance import get_bot
from app.config import get_settings
from app.db.models import Check, Favorite, Ledger, LedgerReason, User
from app.db.session import get_db
from app.errors import AppError
from app.redis import QUEUE_FAST, get_redis
from app.services import billing, card_image, records, settings_store
from app.services.notifier import share_button
from app.services.rarescore import rare_score

log = logging.getLogger(__name__)
router = APIRouter()


class CheckBody(BaseModel):
    username: str


async def _refund(db: AsyncSession, user_id: int, charge: Ledger):
    await billing.apply(db, user_id, -charge.delta, LedgerReason.refund, f'refund:{charge.idempotency_key}', 'ledger', str(charge.id))


@router.post('/check')
async def manual_check(body: CheckBody, key: str = Depends(idem_key), u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    username = parse_username(body.username)
    lkey = f'check:{u.id}:{key}'

    existing = await billing.find(db, lkey)
    if existing is not None:  # replay of the same request: never charge twice
        if existing.ref_id is None:
            raise AppError('IN_PROGRESS', 'This check is still running', status=409)
        chk = await db.get(Check, int(existing.ref_id))
        if chk is None:  # removed from the check log after the retention period
            raise AppError('NOT_FOUND', 'This check is too old', status=404)
        refunded = await billing.find(db, f'refund:{lkey}') is not None
        return {'card': (await records.cards(db, u.id, [chk.username], {chk.username: chk}))[0], 'charged': not refunded, 'balance': u.balance}

    price = int(await settings_store.get(db, 'check_price'))
    charge = await billing.apply(db, u.id, -price, LedgerReason.check, lkey, 'username', username)
    await db.commit()

    redis = await get_redis()
    result = None
    try:
        job = await redis.enqueue_job('manual_check', username, _queue_name=QUEUE_FAST)
        if job is not None:
            result = await job.result(timeout=get_settings().manual_check_timeout, poll_delay=0.3)
    except Exception as e:  # noqa: BLE001 — timeout, worker down, redis error
        log.warning('manual check of %s failed: %r', username, e)
        result = None

    if not result or result.get('check_id') is None:
        await _refund(db, u.id, charge)
        await db.commit()
        raise AppError('CHECKER_UNAVAILABLE', 'Checking is temporarily unavailable; request refunded', status=503,
                       details={'available_at': result.get('available_at') if result else None})

    chk = await db.get(Check, int(result['check_id']))
    charge.ref_type, charge.ref_id = 'check', str(chk.id)
    charged = True
    if chk.status.value == 'error':
        await _refund(db, u.id, charge)
        charged = False
    await db.commit()
    await db.refresh(u)
    return {'card': (await records.cards(db, u.id, [username], {username: chk}))[0], 'charged': charged, 'balance': u.balance}


@router.get('/usernames/{name}')
async def get_card(name: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    """Last known state — free, does not run a new check."""
    return await records.card(db, u.id, parse_username(name))


@router.get('/rarescore/{name}')
async def get_rarescore(name: str, u: User = Depends(active_user)):
    username = parse_username(name)
    return {'username': username, 'rare_score': rare_score(username)}


# ---------- favorites ----------
class FavBody(BaseModel):
    username: str


@router.get('/favorites')
async def list_favorites(limit: int = 200, cursor: str | None = None, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    names = (
        await db.execute(
            select(Favorite.username).where(Favorite.user_id == u.id).order_by(Favorite.created_at.desc()).offset(offset).limit(limit + 1)
        )
    ).scalars().all()
    return page(await records.cards(db, u.id, list(names[:limit])), limit, offset, len(names) > limit)


@router.post('/favorites', status_code=204)
async def add_favorite(body: FavBody, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    username = parse_username(body.username)
    count = (await db.execute(select(func.count()).where(Favorite.user_id == u.id))).scalar_one()
    if count >= 500:
        raise AppError('LIMIT', 'Favorites limit reached (500)', status=409)
    await db.execute(insert(Favorite).values(user_id=u.id, username=username).on_conflict_do_nothing())
    await db.commit()


@router.delete('/favorites/{name}', status_code=204)
async def del_favorite(name: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(Favorite).where(Favorite.user_id == u.id, Favorite.username == parse_username(name)))
    await db.commit()


# ---------- share ----------
@router.post('/share/{name}')
async def share(name: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    username = parse_username(name)
    card = await records.card(db, u.id, username)
    rel = card_image.render(card, u.language)
    s = get_settings()
    image_url = f'{s.public_origin}/media/{rel}'
    status_txt = card_image.status_label(card['status'], u.language)
    caption = f'<b>@{username}</b> — {status_txt}\nRare Score: <b>{card["rare_score"]}/100</b>'
    try:
        prepared = await get_bot().save_prepared_inline_message(
            user_id=u.id,
            result=InlineQueryResultPhoto(
                id=uuid.uuid4().hex,
                photo_url=image_url,
                thumbnail_url=image_url,
                photo_width=card_image.WIDTH,
                photo_height=card_image.HEIGHT,
                caption=caption,
                reply_markup=share_button(u.language, f'u_{username}'),
            ),
            allow_user_chats=True,
            allow_group_chats=True,
            allow_channel_chats=True,
            allow_bot_chats=True,
        )
    except Exception as e:  # noqa: BLE001
        log.warning('savePreparedInlineMessage failed: %r', e)
        raise AppError('SHARE_FAILED', 'Telegram rejected the share card', status=502) from e
    return {'prepared_message_id': prepared.id, 'image_url': image_url}
