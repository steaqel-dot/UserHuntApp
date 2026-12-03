import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import get_settings

_bot: Bot | None = None


def get_bot() -> Bot:
    global _bot
    if _bot is None:
        _bot = Bot(get_settings().bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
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
