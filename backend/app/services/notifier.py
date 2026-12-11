"""Telegram notifications from the bot. Best-effort: failures are logged, never raised."""

from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from urllib.parse import quote

from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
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
        'granted': '🎁 Вам начислено {n} ⭐. Баланс: {balance} ⭐.',
        'ref_join': '🎁 По вашей ссылке пришёл новый пользователь: +{n} ⭐.',
        'ref_buy': '🎁 Ваш друг совершил первую покупку: +{n} ⭐.',
        'paid_requests': '✅ Баланс пополнен: +{n} ⭐.',
        'paid_slot': '✅ Оплата получена: новый слот мониторинга (всего {n}).',
        'refunded': '↩️ Платёж возвращён администратором.',
        'search_empty': '🔍 Поиск ничего не нашёл — вернули 90%: +{n} ⭐. Баланс: {balance} ⭐.',
        'search_exhausted': '🔍 Варианты под эти фильтры закончились: проверено {checked} из {max}, найдено {found}. За непроверенные вернули +{n} ⭐. Баланс: {balance} ⭐.',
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
        'granted': '🎁 You received {n} ⭐. Balance: {balance} ⭐.',
        'ref_join': '🎁 A new user joined with your link: +{n} ⭐.',
        'ref_buy': '🎁 Your friend made their first purchase: +{n} ⭐.',
        'paid_requests': '✅ Balance topped up: +{n} ⭐.',
        'paid_slot': '✅ Payment received: new monitoring slot (total {n}).',
        'refunded': '↩️ The payment was refunded by an administrator.',
        'search_empty': '🔍 The search found nothing, 90% is back: +{n} ⭐. Balance: {balance} ⭐.',
        'search_exhausted': '🔍 These filters ran out of names: checked {checked} of {max}, found {found}. +{n} ⭐ back for the unchecked ones. Balance: {balance} ⭐.',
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


# Telegram message effects (Bot API 7.4, private chats only). Used sparingly for good news.
EFFECTS = {
    'party': '5046509860389126442',  # 🎉
    'like': '5107584321108051014',  # 👍
}


def tr(lang: str) -> dict:
    return TEXTS.get(lang, TEXTS['en'])


def open_button(lang: str, start_param: str | None = None) -> InlineKeyboardMarkup:
    """«Open UserHunt» under the bot's own messages: a web_app button opens the Mini App right away
    (a plain t.me/<bot> link would only open this same chat). Telegram passes no start_param to such
    buttons, so it travels in the URL as ?sp= and the app reads it from there."""
    try:
        url = get_settings().mini_app_origin_url
    except RuntimeError:  # no public URL configured: a t.me link is all we have
        return share_button(lang, start_param)
    if start_param:
        url += ('&' if '?' in url else '?') + 'sp=' + quote(start_param, safe='')
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=tr(lang)['open'], web_app=WebAppInfo(url=url))]])


def share_button(lang: str, start_param: str | None = None) -> InlineKeyboardMarkup:
    """For messages shared into other chats, where web_app buttons are not allowed."""
    url = get_settings().mini_app_link(start_param)
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=tr(lang)['open'], url=url)]])


async def _deliver(user_id: int, text: str, markup, effect_id: str | None, photo: bytes | None):
    bot = get_bot()
    kw = {'reply_markup': markup}
    if effect_id:
        kw['message_effect_id'] = effect_id
    if photo:
        await bot.send_photo(user_id, BufferedInputFile(photo, 'userhunt.png'), caption=text, **kw)
    else:
        await bot.send_message(user_id, text, disable_web_page_preview=True, **kw)


async def send(
    user_id: int,
    text: str,
    lang: str = 'ru',
    start_param: str | None = None,
    effect: str | None = None,
    photo: bytes | None = None,
) -> str | None:
    """Returns None on success or an error string. `effect` adds a Telegram message effect,
    `photo` sends the text as the caption of an image; both fall back to plain text."""
    markup = open_button(lang, start_param)
    try:
        try:
            await _deliver(user_id, text, markup, EFFECTS.get(effect or ''), photo)
        except TelegramBadRequest as e:
            if not (effect or photo):
                raise
            log.warning('rich notification to %s failed (%s); sending plain text', user_id, e.message)
            await _deliver(user_id, text, markup, None, None)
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
