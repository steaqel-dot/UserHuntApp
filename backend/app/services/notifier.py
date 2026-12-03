"""Telegram notifications from the bot. Best-effort: failures are logged, never raised."""

from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import update

from app.bot.instance import get_bot
from app.config import get_settings
from app.db.models import User
from app.db.session import sessionmaker

log = logging.getLogger(__name__)

TEXTS = {
    'ru': {
        'open': 'Открыть UserHunt',
        'notify_on': '🔔 Уведомления включены. Мы напишем, когда статус отслеживаемых username изменится.',
        'granted': '🎁 Вам начислено запросов: {n}. Баланс: {balance}.',
        'ref_join': '🎁 По вашей ссылке пришёл новый пользователь: +{n} запроса.',
        'ref_buy': '🎁 Ваш друг совершил первую покупку: +{n} запросов.',
        'paid_requests': '✅ Оплата получена: +{n} запросов.',
        'paid_slot': '✅ Оплата получена: новый слот мониторинга (всего {n}).',
        'refunded': '↩️ Платёж возвращён администратором.',
        'change': '🔔 <b>@{u}</b>: {old} → <b>{new}</b>',
        'price': '🔔 <b>@{u}</b>: цена на Fragment {old} → <b>{new} TON</b>',
        'status': {
            'free': 'свободен',
            'taken': 'занят',
            'invalid': 'недоступен',
            'fragment_available': 'продаётся на Fragment',
            'fragment_sold': 'продан на Fragment',
            'fragment_unknown': 'Fragment: нет данных',
            None: 'не проверялся',
        },
    },
    'en': {
        'open': 'Open UserHunt',
        'notify_on': '🔔 Notifications are on. We will message you when a monitored username changes status.',
        'granted': '🎁 You received {n} requests. Balance: {balance}.',
        'ref_join': '🎁 A new user joined with your link: +{n} requests.',
        'ref_buy': '🎁 Your friend made their first purchase: +{n} requests.',
        'paid_requests': '✅ Payment received: +{n} requests.',
        'paid_slot': '✅ Payment received: new monitoring slot (total {n}).',
        'refunded': '↩️ The payment was refunded by an administrator.',
        'change': '🔔 <b>@{u}</b>: {old} → <b>{new}</b>',
        'price': '🔔 <b>@{u}</b>: Fragment price {old} → <b>{new} TON</b>',
        'status': {
            'free': 'available',
            'taken': 'taken',
            'invalid': 'unavailable',
            'fragment_available': 'for sale on Fragment',
            'fragment_sold': 'sold on Fragment',
            'fragment_unknown': 'Fragment: no data',
            None: 'not checked',
        },
    },
}


def tr(lang: str) -> dict:
    return TEXTS.get(lang, TEXTS['en'])


def open_button(lang: str, start_param: str | None = None) -> InlineKeyboardMarkup:
    url = get_settings().mini_app_link(start_param)
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=tr(lang)['open'], url=url)]])


async def send(user_id: int, text: str, lang: str = 'ru', start_param: str | None = None) -> str | None:
    """Returns None on success or an error string."""
    try:
        await get_bot().send_message(user_id, text, reply_markup=open_button(lang, start_param), disable_web_page_preview=True)
        return None
    except TelegramForbiddenError as e:
        # user blocked the bot / never started it
        async with sessionmaker()() as db:
            await db.execute(update(User).where(User.id == user_id).values(can_notify=False))
            await db.commit()
        return f'forbidden: {e.message}'[:250]
    except TelegramRetryAfter as e:
        return f'retry_after {e.retry_after}'
    except TelegramBadRequest as e:
        return f'bad_request: {e.message}'[:250]
    except Exception as e:  # noqa: BLE001
        log.exception('notify %s failed', user_id)
        return f'{type(e).__name__}'
