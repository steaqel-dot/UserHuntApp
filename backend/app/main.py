from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager

from aiogram.types import MenuButtonWebApp, Update, WebAppInfo
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import admin, me, monitors, search, shop, support, usernames
from app.bot import status as bot_status
from app.bot.handlers import build_dispatcher
from app.bot.instance import close_bot, get_bot, resolve_bot_username
from app.config import get_settings
from app.db import session as dbs
from app.errors import AppError
from app.redis import close_redis

logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO'), format='%(asctime)s %(levelname)s %(name)s: %(message)s')
log = logging.getLogger('userhunt')
dp = build_dispatcher()
bot_status.install(dp)


UPDATES = ['message', 'pre_checkout_query']


async def configure_bot():
    """Sets up how updates arrive (see BOT_MODE) and the menu button that opens the Mini App."""
    s = get_settings()
    bot = get_bot()
    if s.bot_mode == 'webhook':
        await bot.set_webhook(f'{s.public_origin}/api/telegram/webhook', secret_token=s.webhook_token, allowed_updates=UPDATES, drop_pending_updates=False)
        log.info('webhook set to %s/api/telegram/webhook', s.public_origin)
    else:
        # getUpdates does not work while a webhook is set; pending updates (payments!) are kept
        await bot.delete_webhook(drop_pending_updates=False)
    await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text='UserHunt', web_app=WebAppInfo(url=s.mini_app_origin_url)))


async def run_polling():
    """BOT_MODE=polling: the bot fetches its updates from Telegram itself, like a long-running bot
    process. aiogram retries with backoff on network errors, so a hiccup never loses a payment."""
    log.info('bot: polling for updates')
    while True:
        bot_status.STATE['polling'] = True
        try:
            await dp.start_polling(get_bot(), allowed_updates=UPDATES, handle_signals=False, close_bot_session=False, polling_timeout=25)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — e.g. getMe failed at start; never leave the bot deaf
            log.exception('polling stopped')
            bot_status.note_error(f'polling: {type(e).__name__}: {e}')
        finally:
            bot_status.STATE['polling'] = False
        await asyncio.sleep(5)


async def reconcile_loop():
    """Every few minutes: credit payments whose successful_payment update got lost."""
    from app.redis import get_redis
    from app.services import payments

    while True:
        await asyncio.sleep(int(os.getenv('RECONCILE_EVERY', '60')))
        try:
            r = await get_redis()
            if not await r.set('stars:reconcile_lock', '1', nx=True, ex=120):
                continue  # another instance is on it
            res = await payments.reconcile(r)
            await r.set('stars:last_reconcile', json.dumps({**res, 'at': int(time.time())}))
            if res['credited']:
                log.warning('reconcile credited %s missed payments', res['credited'])
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception('payment reconcile failed')


async def ton_loop():
    """Watches the TON wallet for incoming top-ups (the app also triggers a check right after paying)."""
    from app.redis import get_redis
    from app.services import ton

    while True:
        await asyncio.sleep(int(os.getenv('TON_POLL_EVERY', '15')))
        try:
            r = await get_redis()
            if not await r.set('ton:poll_lock', '1', nx=True, ex=30):
                continue
            res = await ton.poll()
            await r.set('ton:last_poll', json.dumps({**res, 'at': int(time.time())}))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning('TON poll failed: %r', e)


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    os.makedirs(s.media_dir, exist_ok=True)
    await resolve_bot_username()
    tasks: list[asyncio.Task] = []
    bot_status.STATE.update(mode=s.bot_mode, started_at=int(time.time()))
    if os.getenv('SET_WEBHOOK_ON_START', '1') == '1':
        try:
            await configure_bot()
        except Exception as e:  # noqa: BLE001 — API must still start; webhook can be set with the CLI
            log.exception('failed to configure the bot')
            bot_status.note_error(f'configure: {type(e).__name__}: {e}')
        if s.bot_mode == 'polling':
            tasks.append(asyncio.create_task(run_polling()))
    if os.getenv('RECONCILE_PAYMENTS', '1') == '1':
        tasks.append(asyncio.create_task(reconcile_loop()))
        if s.ton_wallet:
            tasks.append(asyncio.create_task(ton_loop()))
    yield
    for t in tasks:
        t.cancel()
    await close_bot()
    await close_redis()
    await dbs.dispose()


app = FastAPI(title='UserHunt API', lifespan=lifespan, docs_url='/api/docs', openapi_url='/api/openapi.json')


if get_settings().cors_origins:
    # Mini App hosted on another origin (GitHub Pages) calling this API
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_methods=['GET', 'POST', 'PATCH', 'PUT', 'DELETE'],
        allow_headers=['Authorization', 'Content-Type', 'Idempotency-Key'],
        max_age=86400,
    )


@app.exception_handler(AppError)
async def app_error(_: Request, e: AppError):
    return JSONResponse({'error': {'code': e.code, 'message': e.message, 'details': e.details}}, status_code=e.status)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, e: RequestValidationError):
    details = [{'loc': list(x.get('loc', [])), 'msg': x.get('msg')} for x in e.errors()]
    return JSONResponse({'error': {'code': 'VALIDATION', 'message': 'Invalid request', 'details': details}}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(_: Request, e: Exception):
    log.exception('unhandled error', exc_info=e)
    return JSONResponse({'error': {'code': 'INTERNAL', 'message': 'Internal error'}}, status_code=500)


for r in (me.router, usernames.router, search.router, monitors.router, shop.router, support.router, admin.router):
    app.include_router(r, prefix='/api')


@app.post('/api/telegram/webhook', include_in_schema=False)
async def telegram_webhook(request: Request):
    if request.headers.get('X-Telegram-Bot-Api-Secret-Token') != get_settings().webhook_token:
        return JSONResponse({'ok': False}, status_code=403)
    update = Update.model_validate(await request.json(), context={'bot': get_bot()})
    # Exceptions propagate -> HTTP 500 -> Telegram retries; payment handling is idempotent.
    await dp.feed_update(get_bot(), update)
    return {'ok': True}


_hook_cache: dict = {'at': 0.0, 'value': None}


@app.get('/api/status', include_in_schema=False)
async def status():
    """Public, secret-free health of the bot: is it receiving updates, the latest error, version."""
    from app.redis import get_redis

    if time.time() - _hook_cache['at'] > 30:
        try:
            info = await get_bot().get_webhook_info()
            _hook_cache['value'] = {
                'set': bool(info.url),
                'pending': info.pending_update_count,
                'last_error': info.last_error_message,
                'last_error_at': info.last_error_date.timestamp() if info.last_error_date else None,
            }
        except Exception as e:  # noqa: BLE001
            _hook_cache['value'] = {'error': f'{type(e).__name__}: {e}'[:200]}
        _hook_cache['at'] = time.time()
    last = ton_last = None
    try:
        r = await get_redis()
        raw, raw_ton = await r.get('stars:last_reconcile'), await r.get('ton:last_poll')
        last = json.loads(raw) if raw else None
        ton_last = json.loads(raw_ton) if raw_ton else None
    except Exception:  # noqa: BLE001
        pass
    return {
        'version': (os.getenv('RENDER_GIT_COMMIT') or '')[:7],
        'now': int(time.time()),
        'bot': bot_status.STATE,
        'webhook': _hook_cache['value'],
        'last_reconcile': last,
        'ton': {'enabled': bool(get_settings().ton_wallet), 'last_poll': ton_last},
    }


@app.get('/api/ton/manifest.json', include_in_schema=False)
async def ton_manifest():
    """TON Connect app manifest; wallets fetch it from anywhere, hence the open CORS."""
    from app.services import ton

    return JSONResponse(ton.manifest(), headers={'Access-Control-Allow-Origin': '*'})


@app.get('/api/ton/icon.png', include_in_schema=False)
async def ton_icon():
    from fastapi.responses import FileResponse

    return FileResponse(os.path.join(os.path.dirname(__file__), 'bot', 'assets', 'icon.png'), headers={'Access-Control-Allow-Origin': '*', 'Cache-Control': 'public, max-age=86400'})


@app.get('/api/healthz', include_in_schema=False)
async def healthz():
    return {'ok': True}


_media = get_settings().media_dir
os.makedirs(_media, exist_ok=True)
app.mount('/media', StaticFiles(directory=_media), name='media')

# Single-service hosting (Render): the API also serves the built Mini App. Must be mounted last.
_dist = get_settings().frontend_dist
if _dist and os.path.isdir(_dist):
    app.mount('/', StaticFiles(directory=_dist, html=True), name='web')
