"""Server-side admin commands.

python -m app.cli gen-key                 # SESSION_ENCRYPTION_KEY value
python -m app.cli add-session             # log a service Telegram account in (phone, code, 2FA)
python -m app.cli list-sessions
python -m app.cli remove-session <id>
python -m app.cli make-admin <telegram_id>
python -m app.cli set-webhook             # (re)register webhook + menu button
python -m app.cli selftest                # live check of MTProto sessions and Fragment parser
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from cryptography.fernet import Fernet
from sqlalchemy import delete, select, update


def gen_key():
    print(Fernet.generate_key().decode())


async def add_session():
    from telethon import TelegramClient
    from telethon.errors import SessionPasswordNeededError
    from telethon.sessions import StringSession

    from app.config import get_settings
    from app.db.models import MTProtoSession
    from app.db.session import sessionmaker
    from app.services.crypto import encrypt

    s = get_settings()
    if not (s.tg_api_id and s.tg_api_hash and s.session_encryption_key):
        sys.exit('Set TG_API_ID, TG_API_HASH and SESSION_ENCRYPTION_KEY first.')
    print('Use a SEPARATE service account, not your personal one. It must have no username set.')
    phone = input('Phone (international format, e.g. +79991234567): ').strip()
    client = TelegramClient(StringSession(), s.tg_api_id, s.tg_api_hash, device_model='UserHunt checker')
    await client.connect()
    try:
        await client.send_code_request(phone)
        code = input('Code from Telegram: ').strip()
        try:
            await client.sign_in(phone=phone, code=code)
        except SessionPasswordNeededError:
            await client.sign_in(password=getpass.getpass('2FA password: '))
        me = await client.get_me()
        session_str = client.session.save()
    finally:
        await client.disconnect()
    masked = phone[:4] + '•' * max(0, len(phone) - 7) + phone[-3:]
    async with sessionmaker()() as db:
        row = MTProtoSession(phone_masked=masked, session_enc=encrypt(session_str))
        db.add(row)
        await db.commit()
        print(f'Saved session #{row.id} for {me.first_name} ({masked}). The checker picks it up within a minute.')


async def list_sessions():
    from app.db.models import MTProtoSession
    from app.db.session import sessionmaker

    async with sessionmaker()() as db:
        for r in (await db.execute(select(MTProtoSession).order_by(MTProtoSession.id))).scalars():
            print(f'#{r.id}  {r.phone_masked:16} {r.status.value:9} today={r.checks_today:<5} cooldown={r.cooldown_until}  {r.last_error or ""}')


async def remove_session(sid: int):
    from app.db.models import MTProtoSession
    from app.db.session import sessionmaker

    async with sessionmaker()() as db:
        await db.execute(delete(MTProtoSession).where(MTProtoSession.id == sid))
        await db.commit()
    print(f'Removed session #{sid}')


async def make_admin(uid: int):
    from app.db.models import User
    from app.db.session import sessionmaker

    async with sessionmaker()() as db:
        res = await db.execute(update(User).where(User.id == uid).values(is_admin=True))
        await db.commit()
    print('OK' if res.rowcount else 'User not found — open the Mini App once first, or add the id to ADMIN_IDS.')


async def set_webhook():
    from app.bot.instance import close_bot
    from app.main import configure_bot

    await configure_bot()
    await close_bot()
    print('Webhook and menu button configured.')


async def selftest():
    """Live verification on the server: Fragment parser and every MTProto session."""
    import secrets

    from app.redis import close_redis
    from app.services.checker import Checker, CheckerUnavailable
    from app.services.fragment import FragmentClient
    from app.services.session_pool import PRIORITY_MANUAL, SessionPool

    ok = True
    frag = FragmentClient(redis=None)
    print('— Fragment —')
    # We only require that the page markup is recognised (status != unknown) for well-known names.
    for name in ('durov', 'telegram', 'crypto'):
        try:
            info = await frag.lookup(name)
            good = info.status != 'unknown'
            ok &= good
            print(f'  {name:10} -> {info.status:12} price={info.price_ton}  {"OK" if good else "UNEXPECTED (parser may need an update)"}')
        except Exception as e:  # noqa: BLE001
            ok = False
            print(f'  {name:10} -> ERROR {e!r}')

    print('— t.me pre-filter —')
    from app.services.tme import TmeClient

    tme = TmeClient()
    for name, expect in (
        ('durov', True),
        ('telegram', True),
        ('uh' + secrets.token_hex(10), None),
    ):
        got = await tme.taken(name)
        good = got is expect
        ok &= good
        print(f'  {name:24} -> {"taken" if got else "unknown"}  {"OK" if good else "UNEXPECTED (t.me markup changed?)"}')
    await tme.close()

    print('— MTProto —')
    pool = SessionPool()
    await pool.reload(force=True)
    if not pool.live():
        print('  no live sessions (python -m app.cli add-session)')
        ok = False
    else:
        checker = Checker(pool, frag, redis=None)
        random_name = 'uh' + secrets.token_hex(10)
        for name, expect in (
            ('telegram', {'taken', 'fragment_sold', 'invalid'}),
            (random_name, {'free'}),
        ):
            try:
                out = await checker.check(name, PRIORITY_MANUAL, with_fragment=False, max_wait=30)
                good = out.status in expect
                ok &= good
                print(f'  {name:24} -> {out.status:18} {"OK" if good else "UNEXPECTED"} {out.error_code or ""}')
            except CheckerUnavailable as e:
                ok = False
                print(f'  {name:24} -> unavailable (next at {e.available_at})')
    await pool.close()
    await frag.close()
    await close_redis()
    print('SELFTEST', 'PASSED' if ok else 'FAILED')
    sys.exit(0 if ok else 1)


def main():
    p = argparse.ArgumentParser(prog='python -m app.cli')
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('gen-key')
    sub.add_parser('add-session')
    sub.add_parser('list-sessions')
    rs = sub.add_parser('remove-session')
    rs.add_argument('id', type=int)
    ma = sub.add_parser('make-admin')
    ma.add_argument('telegram_id', type=int)
    sub.add_parser('set-webhook')
    sub.add_parser('selftest')
    a = p.parse_args()
    if a.cmd == 'gen-key':
        return gen_key()
    coro = {
        'add-session': lambda: add_session(),
        'list-sessions': lambda: list_sessions(),
        'remove-session': lambda: remove_session(a.id),
        'make-admin': lambda: make_admin(a.telegram_id),
        'set-webhook': lambda: set_webhook(),
        'selftest': lambda: selftest(),
    }[a.cmd]()
    asyncio.run(coro)


if __name__ == '__main__':
    main()
