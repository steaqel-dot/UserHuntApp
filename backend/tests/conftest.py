"""Test setup: real PostgreSQL + Redis, fake Telegram (bot + MTProto client) and fake Fragment.

Requires a PostgreSQL database and Redis; override with TEST_DATABASE_URL / TEST_REDIS_URL.
"""

import json
import os
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

os.environ.setdefault('TEST_DATABASE_URL', 'postgresql+asyncpg://userhunt:userhunt@localhost:5432/userhunt_test')
os.environ['DATABASE_URL'] = os.environ['TEST_DATABASE_URL']
os.environ['REDIS_URL'] = os.environ.get('TEST_REDIS_URL', 'redis://localhost:6379/15')
os.environ['BOT_TOKEN'] = '123456:TEST-TOKEN'
os.environ['WEBHOOK_SECRET'] = 'test-webhook-secret-123'
os.environ['PUBLIC_URL'] = 'https://userhunt.test'
os.environ['ADMIN_IDS'] = '1000'
os.environ['CORS_ORIGINS'] = 'https://someone.github.io/UserHuntApp/'
os.environ['SESSION_MIN_INTERVAL'] = '0'
os.environ['SESSION_BURST'] = '0'
os.environ['FRAGMENT_INDEX_MINUTES'] = '0'
os.environ['WARM_TARGET'] = '0'
os.environ['PROBE_SESSIONS'] = '0'
os.environ['MANUAL_CHECK_TIMEOUT'] = '10'
os.environ['SET_WEBHOOK_ON_START'] = '0'
os.environ['RECONCILE_PAYMENTS'] = '0'
os.environ['MEDIA_DIR'] = str(Path(__file__).parent / '.media')
os.environ['TG_API_ID'] = '1'
os.environ['TG_API_HASH'] = 'x'

import asyncio  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from telethon import errors as tle  # noqa: E402

from app.auth.init_data import sign  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent


@pytest.fixture(scope='session', autouse=True)
def migrated_db():
    env = dict(os.environ)
    for cmd in (['downgrade', 'base'], ['upgrade', 'head']):
        subprocess.run([sys.executable, '-m', 'alembic', *cmd], cwd=BACKEND, env=env, check=True, capture_output=True)
    yield


# ---------------------------------------------------------------- fake Telegram bot
class FakeInvoiceLink(str):
    pass


class FakeBot:
    def __init__(self):
        self.sent: list[tuple[int, str]] = []
        self.invoices: list[dict] = []
        self.refunds: list[tuple[int, str]] = []
        self.prepared: list[dict] = []
        self.forbidden: set[int] = set()
        self.photos: list[tuple[int, str, dict]] = []
        self.kw: list[dict] = []
        self.reject_effects = False
        self.star_txs: list = []

    async def send_message(self, chat_id, text, **kw):
        if chat_id in self.forbidden:
            from aiogram.exceptions import TelegramForbiddenError
            from aiogram.methods import SendMessage

            raise TelegramForbiddenError(method=SendMessage(chat_id=chat_id, text=text), message='bot was blocked by the user')
        if self.reject_effects and kw.get('message_effect_id'):
            from aiogram.exceptions import TelegramBadRequest
            from aiogram.methods import SendMessage

            raise TelegramBadRequest(method=SendMessage(chat_id=chat_id, text=text), message='Bad Request: EFFECT_ID_INVALID')
        self.sent.append((chat_id, text))
        self.kw.append(kw)

    async def send_photo(self, chat_id, photo, caption=None, **kw):
        self.photos.append((chat_id, caption, kw))
        self.sent.append((chat_id, caption))
        self.kw.append(kw)

    async def create_invoice_link(self, **kw):
        self.invoices.append(kw)
        return f'https://t.me/$invoice-{kw["payload"]}'

    async def refund_star_payment(self, user_id, telegram_payment_charge_id):
        self.refunds.append((user_id, telegram_payment_charge_id))
        return True

    async def get_star_transactions(self, offset=0, limit=100):
        from types import SimpleNamespace

        return SimpleNamespace(transactions=self.star_txs[offset : offset + limit])

    async def get_webhook_info(self):
        from types import SimpleNamespace

        return SimpleNamespace(url='https://userhunt.test/api/telegram/webhook', pending_update_count=3, last_error_date=None,
                               last_error_message='Connection timed out', allowed_updates=['message', 'pre_checkout_query'])

    async def save_prepared_inline_message(self, **kw):
        self.prepared.append(kw)

        class P:
            id = 'prepared-1'

        return P()


@pytest.fixture(scope='session')
def fake_bot():
    import app.bot.instance as inst

    bot = FakeBot()
    inst._bot = bot
    return bot


# ---------------------------------------------------------------- fake MTProto + Fragment
class FakeClient:
    """Behaves like TelegramClient.__call__(CheckUsernameRequest)."""

    def __init__(self):
        self.overrides: dict[str, str] = {}
        self.calls: list[str] = []
        self.flood_all = False

    async def __call__(self, req):
        u = req.username
        if self.flood_all:
            raise tle.FloodWaitError(request=req, capture=600)
        self.calls.append(u)  # only calls that produced an answer
        mode = self.overrides.get(u)
        if mode is None:
            mode = 'free' if sum(map(ord, u)) % 3 == 0 else 'taken'
        if mode == 'free':
            return True
        if mode == 'taken':
            raise tle.UsernameOccupiedError(request=req)
        if mode == 'purchase':
            raise tle.UsernamePurchaseAvailableError(request=req)
        if mode == 'invalid':
            raise tle.UsernameInvalidError(request=req)
        raise AssertionError(mode)

    async def disconnect(self):
        pass


class FakeFragment:
    def __init__(self):
        from app.services.fragment import FragmentInfo

        self.Info = FragmentInfo
        self.data: dict[str, tuple[str, str | None]] = {}

    async def lookup(self, u):
        st, price = self.data.get(u, ('unavailable', None))
        return self.Info(st, price, None, f'https://fragment.com/username/{u}')

    async def close(self):
        pass


@pytest.fixture(scope='session')
async def checker_env(fake_bot):
    """Starts the in-process checker (fast arq worker) with fake MTProto and Fragment."""
    from arq.worker import Worker, func

    from app.redis import QUEUE_FAST, get_redis, redis_settings
    from app.services.checker import Checker
    from app.services.session_pool import PoolSession, SessionPool
    from app.workers import checker as w

    r = await get_redis()
    await r.flushdb()
    pool = SessionPool()
    client = FakeClient()
    pool.sessions[1] = PoolSession(id=1, phone_masked='+7•••123', client=client)
    pool._last_reload = time.monotonic() + 10**9  # never reload from DB in tests
    frag = FakeFragment()
    w.S.pool, w.S.fragment = pool, frag
    w.S.checker = Checker(pool, frag, redis=None)
    worker = Worker(
        functions=[func(w.manual_check, name='manual_check', keep_result=60)],
        queue_name=QUEUE_FAST,
        redis_settings=redis_settings(),
        handle_signals=False,
        poll_delay=0.05,
    )
    task = asyncio.create_task(worker.async_run())
    yield {'pool': pool, 'client': client, 'fragment': frag, 'w': w}
    task.cancel()
    await worker.close()


# ---------------------------------------------------------------- API client
def init_data(user_id: int, first_name='Test', start_param: str | None = None, lang='ru', age=0, username: str | None = None) -> str:
    fields = {
        'auth_date': str(int(time.time()) - age),
        'query_id': 'AAE',
        'user': json.dumps({'id': user_id, 'first_name': first_name, 'language_code': lang, **({'username': username} if username else {})}, separators=(',', ':')),
    }
    if start_param:
        fields['start_param'] = start_param
    fields['hash'] = sign(fields, os.environ['BOT_TOKEN'])
    return urllib.parse.urlencode(fields)


@pytest.fixture(scope='session')
async def http(fake_bot, checker_env):
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://t') as c:
        yield c


def auth(user_id: int, **kw) -> dict:
    return {'Authorization': f'tma {init_data(user_id, **kw)}'}


@pytest.fixture(autouse=True)
def _reset_checker(request):
    """Each test starts with a healthy, un-rate-limited fake MTProto session."""
    if 'checker_env' in request.fixturenames:
        env = request.getfixturevalue('checker_env')
        env['client'].flood_all = False
        for p in env['pool'].sessions.values():
            p.cooldown_until = None
            p.client = env['client']
    yield
