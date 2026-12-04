from __future__ import annotations

import logging

from aiogram import Dispatcher, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import Message, PreCheckoutQuery
from sqlalchemy import update

from app.db.models import User
from app.db.session import sessionmaker
from app.config import get_settings
from app.services import notifier, payments, support

log = logging.getLogger(__name__)
router = Router()

WELCOME = {
    'ru': '👋 <b>UserHunt</b> — поиск, генерация и мониторинг Telegram username.\n\n'
    'Проверяем доступность через Telegram и Fragment, считаем Rare Score и пишем, когда отслеживаемый username освободится.',
    'en': '👋 <b>UserHunt</b> — find, generate and monitor Telegram usernames.\n\n'
    'We check availability via Telegram and Fragment, compute a Rare Score and message you when a monitored username frees up.',
}


@router.message(CommandStart())
async def on_start(message: Message, command: CommandObject):
    lang = 'ru' if (message.from_user.language_code or '').startswith('ru') else 'en'
    # The user wrote to the bot -> the bot may message them.
    async with sessionmaker()() as db:
        await db.execute(update(User).where(User.id == message.from_user.id).values(can_notify=True))
        await db.commit()
    arg = command.args or ''
    start_param = arg if arg.startswith(('ref_', 'u_')) else None
    await message.answer(WELCOME[lang], reply_markup=notifier.open_button(lang, start_param))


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
