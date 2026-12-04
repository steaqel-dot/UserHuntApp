"""What the bot is doing right now, for GET /api/status — no secrets, safe to show publicly."""

from __future__ import annotations

import logging
import time
from typing import Any

STATE: dict[str, Any] = {
    'mode': None,
    'started_at': None,
    'polling': False,
    'updates': 0,
    'last_update_at': None,
    'payments': 0,
    'last_payment_at': None,
    'last_error': None,
    'last_error_at': None,
}


def note_error(msg: str) -> None:
    STATE['last_error'] = msg[:300]
    STATE['last_error_at'] = int(time.time())


class _ErrorCatcher(logging.Handler):
    """aiogram logs polling failures (e.g. a Conflict with another getUpdates consumer) and keeps
    retrying; remember the latest one so it is visible without server logs."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                msg = f'{type(record.exc_info[1]).__name__}: {record.exc_info[1]}'
            note_error(f'{record.name}: {msg}')
        except Exception:  # noqa: BLE001
            pass


def install(dp) -> None:
    handler = _ErrorCatcher(level=logging.ERROR)
    for name in ('aiogram.dispatcher', 'aiogram.event'):
        logging.getLogger(name).addHandler(handler)

    @dp.update.outer_middleware()
    async def _count(handler_, event, data):
        STATE['updates'] += 1
        STATE['last_update_at'] = int(time.time())
        msg = getattr(event, 'message', None)
        if msg is not None and getattr(msg, 'successful_payment', None) is not None:
            STATE['payments'] += 1
            STATE['last_payment_at'] = STATE['last_update_at']
        return await handler_(event, data)
