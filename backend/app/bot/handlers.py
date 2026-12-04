from __future__ import annotations

import logging
from pathlib import Path

from aiogram import Dispatcher, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import FSInputFile, Message, PreCheckoutQuery
from sqlalchemy import update

from app.db.models import User
from app.db.session import sessionmaker
from app.config import get_settings
from app.redis import get_redis
from app.services import notifier, payments, support

log = logging.getLogger(__name__)
router = Router()

WELCOME = {
    'ru': '👋 <b>Добро пожаловать в UserHunt!</b>\n\n'
    'Здесь ты можешь находить свободные Telegram-юзернеймы, проверять их доступность и подбирать интересные варианты.\n\n'
    '🔎 Быстрый поиск. Удобный интерфейс. Никакой лишней сложности.\n\n'
    'Начни поиск прямо сейчас!',
    'en': '👋 <b>Welcome to UserHunt!</b>\n\n'
    'Find free Telegram usernames, check whether they are available and pick interesting options.\n\n'
    '🔎 Fast search. A handy interface. Nothing overcomplicated.\n\n'
    'Start searching right now!',
}
BANNER = Path(__file__).parent / 'assets' / 'welcome.jpg'
BANNER_KEY = 'bot:welcome_file_id'


async def send_welcome(message: Message, lang: str, markup) -> None:
    """Banner with the welcome text as its caption. The upload happens once; afterwards Telegram's
    file_id is reused. If the photo cannot be sent, the text still goes out."""
    r = await get_redis()
    file_id = await r.get(BANNER_KEY)
    file_id = file_id.decode() if isinstance(file_id, bytes) else file_id
    try:
        sent = await message.answer_photo(file_id or FSInputFile(BANNER), caption=WELCOME[lang], reply_markup=markup)
        if not file_id and sent.photo:
            await r.set(BANNER_KEY, sent.photo[-1].file_id)
        return
    except Exception as e:  # noqa: BLE001
        log.warning('welcome banner failed: %r', e)
        if file_id:
            await r.delete(BANNER_KEY)
    await message.answer(WELCOME[lang], reply_markup=markup)


@router.message(CommandStart())
async def on_start(message: Message, command: CommandObject):
    lang = 'ru' if (message.from_user.language_code or '').startswith('ru') else 'en'
    # The user wrote to the bot -> the bot may message them.
    async with sessionmaker()() as db:
        await db.execute(update(User).where(User.id == message.from_user.id).values(can_notify=True))
        await db.commit()
    arg = command.args or ''
    start_param = arg if arg.startswith(('ref_', 'u_')) else None
    if start_param and start_param.startswith('ref_'):
        # the Mini App button cannot carry it into initData: keep it for the first sign-in
        await (await get_redis()).set(f'startref:{message.from_user.id}', start_param[:64], ex=7 * 86400)
    await send_welcome(message, lang, notifier.open_button(lang, start_param))


@router.pre_checkout_query()
async def on_pre_checkout(q: PreCheckoutQuery):
    err = await payments.validate_pre_checkout(q.from_user.id, q.invoice_payload, q.currency, q.total_amount)
    await q.answer(ok=err is None, error_message=err)


@router.message(F.successful_payment)
async def on_paid(message: Message):
    sp = message.successful_payment
    await payments.on_successful_payment(
        message.from_user.id, sp.invoice_payload, sp.telegram_payment_charge_id, sp.currency, sp.total_amount
    )


@router.message(F.reply_to_message, F.text)
async def on_admin_reply(message: Message):
    """An admin answers a support request by replying to the bot's «#u<id>» notification."""
    if message.from_user.id not in get_settings().admin_ids:
        return
    user_id = support.tagged_user(message.reply_to_message.text or message.reply_to_message.caption)
    if user_id is None:
        return
    try:
        async with sessionmaker()() as db:
            await support.from_admin(db, message.from_user.id, user_id, message.text)
            await support.mark_read(db, user_id, admin_side=True)
    except Exception as e:  # noqa: BLE001 — tell the admin instead of failing silently
        log.warning('support reply to %s failed: %s', user_id, e)
        await message.reply(f'⚠️ Не отправлено: {e}')
        return
    await message.reply('✅ Ответ отправлен')


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    dp.include_router(router)
    return dp
