"""Support chat: a user writes in the Mini App, admins get it in the bot and answer either in the
admin panel or by replying to the bot's message. Answers reach the user in the app and as a bot message."""

from __future__ import annotations

import html
import logging
import re
import time

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import SupportMessage, User
from app.errors import AppError
from app.redis import get_redis
from app.services import notifier

log = logging.getLogger(__name__)

MAX_LEN = 2000
PER_MINUTE = 5
TAG = re.compile(r'#u(\d+)\b')

TEXTS = {
    'ru': {'answer': '💬 <b>Ответ поддержки</b>\n\n{text}'},
    'en': {'answer': '💬 <b>Support replied</b>\n\n{text}'},
}


def msg_dict(m: SupportMessage) -> dict:
    return {'id': m.id, 'from_admin': m.from_admin, 'text': m.text, 'created_at': m.created_at, 'read': m.read_at is not None}


def clean(text: str) -> str:
    text = (text or '').strip()
    if not text:
        raise AppError('VALIDATION', 'Message is empty', status=422)
    if len(text) > MAX_LEN:
        raise AppError('VALIDATION', f'Message is longer than {MAX_LEN} characters', status=422)
    return text


async def _throttle(user_id: int) -> None:
    r = await get_redis()
    key = f'support:{user_id}:{int(time.time() // 60)}'
    n = await r.incr(key)
    if n == 1:
        await r.expire(key, 70)
    if n > PER_MINUTE:
        raise AppError('RATE_LIMITED', 'Too many messages, try again in a minute', status=429)


async def from_user(db: AsyncSession, u: User, text: str) -> SupportMessage:
    text = clean(text)
    await _throttle(u.id)
    uid = u.id
    who = html.escape(u.first_name or 'User') + (f' (@{html.escape(u.username)})' if u.username else '')
    m = SupportMessage(user_id=uid, from_admin=False, text=text)
    db.add(m)
    await db.commit()
    await db.refresh(m)
    note = f'🆘 <b>Поддержка</b> · {who}\nID {uid}\n\n{html.escape(text)}\n\n<i>Ответьте на это сообщение, чтобы написать пользователю.</i> #u{uid}'
    for admin_id in get_settings().admin_ids:
        await notifier.send(admin_id, note, 'ru', start_param=f'sup_{uid}')
    return m


async def from_admin(db: AsyncSession, admin_id: int, user_id: int, text: str) -> SupportMessage:
    text = clean(text)
    u = await db.get(User, user_id)
    if u is None:
        raise AppError('NOT_FOUND', 'User not found', status=404)
    lang = u.language
    m = SupportMessage(user_id=user_id, from_admin=True, admin_id=admin_id, text=text)
    db.add(m)
    await db.commit()
    await db.refresh(m)
    t = TEXTS.get(lang, TEXTS['en'])
    await notifier.send(user_id, t['answer'].format(text=html.escape(text)), lang, start_param='support')
    return m


def tagged_user(replied_text: str | None) -> int | None:
    """The user a support notification was about, from its «#u<id>» tag."""
    found = TAG.findall(replied_text or '')
    return int(found[-1]) if found else None


async def mark_read(db: AsyncSession, user_id: int, admin_side: bool) -> None:
    """The user read the admins' answers (admin_side=False) or an admin read the user's messages."""
    await db.execute(
        update(SupportMessage)
        .where(SupportMessage.user_id == user_id, SupportMessage.from_admin.is_(not admin_side), SupportMessage.read_at.is_(None))
        .values(read_at=func.now())
    )
    await db.commit()


async def history(db: AsyncSession, user_id: int, before: int | None, limit: int) -> tuple[list[SupportMessage], bool]:
    q = select(SupportMessage).where(SupportMessage.user_id == user_id)
    if before:
        q = q.where(SupportMessage.id < before)
    rows = (await db.execute(q.order_by(SupportMessage.id.desc()).limit(limit + 1))).scalars().all()
    return list(reversed(rows[:limit])), len(rows) > limit
