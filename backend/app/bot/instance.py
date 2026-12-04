import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotFullInfo

from app.config import get_settings

_bot: Bot | None = None


def _lenient_get_me() -> None:
    """aiogram requires every capability flag of the newest Bot API in getMe. If Telegram leaves
    one out, getMe fails to parse and polling cannot even start — the bot goes deaf and payments
    are never confirmed. A missing flag simply means False."""
    for name, f in BotFullInfo.model_fields.items():
        if name != 'is_bot' and f.annotation is bool and f.is_required():
            f.default = False
    BotFullInfo.model_rebuild(force=True)


_lenient_get_me()


def get_bot() -> Bot:
    global _bot
    if _bot is None:
        s = get_settings()
        session = None
        if s.telegram_api_url:
            from aiogram.client.session.aiohttp import AiohttpSession
            from aiogram.client.telegram import TelegramAPIServer

            session = AiohttpSession(api=TelegramAPIServer.from_base(s.telegram_api_url))
        _bot = Bot(s.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    return _bot


async def close_bot():
    global _bot
    if _bot is not None:
        await _bot.session.close()
    _bot = None


async def resolve_bot_username() -> None:
    """Fills BOT_USERNAME from getMe when it is not configured explicitly."""
    s = get_settings()
    if s.bot_username:
        return
    try:
        me = await get_bot().get_me()
        s.bot_username = me.username or 'UserHuntApp'
    except Exception:  # noqa: BLE001 — links fall back to the default name; never block startup
        logging.getLogger('userhunt').exception('getMe failed; set BOT_USERNAME explicitly')
        s.bot_username = 'UserHuntApp'
