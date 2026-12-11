"""End-to-end API flows on real PostgreSQL/Redis with fake Telegram + Fragment."""

import re
import uuid

import pytest
from sqlalchemy import func, select

from app.db.models import Ledger, LedgerReason, MonitorEvent, SearchJob
from app.db.session import sessionmaker
from tests.conftest import auth

ADMIN = 1000


def key():
    return {'Idempotency-Key': uuid.uuid4().hex}


async def me(http, uid):
    r = await http.get('/api/me', headers=auth(uid))
    assert r.status_code == 200, r.text
    return r.json()


async def test_auth_required_and_invalid(http):
    assert (await http.get('/api/me')).status_code == 401
    bad = auth(1)['Authorization'].replace('Test', 'Evil')
    r = await http.get('/api/me', headers={'Authorization': bad})
    assert r.status_code == 401 and r.json()['error']['code'] == 'UNAUTHORIZED'


async def test_signup_bonus_and_referral(http, fake_bot):
    ref = await me(http, 2001)
    assert ref['balance'] == 30  # signup bonus, stars
    await me(http, 2002)  # second call must not grant the bonus again
    friend = (await http.get('/api/me', headers=auth(2003, start_param=f'ref_{ref["referral_code"]}'))).json()
    assert friend['balance'] == 30
    assert (await me(http, 2001))['balance'] == 40  # +10 for the invited user
    # same friend opening again with the link does not pay twice
    await http.get('/api/me', headers=auth(2003, start_param=f'ref_{ref["referral_code"]}'))
    assert (await me(http, 2001))['balance'] == 40
    r = (await http.get('/api/referrals', headers=auth(2001))).json()
    assert r['invited'] == 1 and r['earned'] == 10


async def test_manual_check_charges_once_and_refunds_on_failure(http, checker_env):
    client, pool = checker_env['client'], checker_env['pool']
    uid = 3001
    await me(http, uid)
    client.overrides['kavorix'] = 'free'
    h = {**auth(uid), **key()}
    r = await http.post('/api/check', json={'username': '@Kavorix'}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['card']['status'] == 'free' and body['charged'] and body['balance'] == 27
    # replay with the same Idempotency-Key: same result, no second charge
    r2 = await http.post('/api/check', json={'username': 'kavorix'}, headers=h)
    assert r2.json()['balance'] == 27 and r2.json()['card']['status'] == 'free'

    # invalid username: rejected locally, not charged
    r = await http.post('/api/check', json={'username': '1bad'}, headers={**auth(uid), **key()})
    assert r.status_code == 400 and r.json()['error']['code'] == 'INVALID_USERNAME'
    assert (await me(http, uid))['balance'] == 27

    # every session in FloodWait -> 503, request refunded
    client.flood_all = True
    r = await http.post('/api/check', json={'username': 'zenvaro'}, headers={**auth(uid), **key()})
    client.flood_all = False
    for p in pool.sessions.values():
        p.cooldown_until = None
    assert r.status_code == 503 and r.json()['error']['code'] == 'CHECKER_UNAVAILABLE'
    assert (await me(http, uid))['balance'] == 27  # the 3 stars came back

    # collectible: purchase available -> Fragment price
    checker_env['fragment'].data['crypto'] = ('auction', '42000')
    client.overrides['crypto'] = 'purchase'
    r = await http.post('/api/check', json={'username': 'crypto'}, headers={**auth(uid), **key()})
    c = r.json()['card']
    assert c['status'] == 'fragment_available' and c['fragment']['price_ton'] == '42000' and c['collectible']

    # taken + Fragment says sold -> fragment_sold
    checker_env['fragment'].data['durov'] = ('sold', '1000')
    client.overrides['durov'] = 'taken'
    r = await http.post('/api/check', json={'username': 'durov'}, headers={**auth(uid), **key()})
    assert r.json()['card']['status'] == 'fragment_sold'
    assert (await me(http, uid))['balance'] == 21
    await _set_balance(uid, 2)  # less than one check

    r = await http.post('/api/check', json={'username': 'another'}, headers={**auth(uid), **key()})
    assert r.status_code == 402 and r.json()['error']['code'] == 'INSUFFICIENT_BALANCE'

    card = (await http.get('/api/usernames/kavorix', headers=auth(uid))).json()
    assert card['status'] == 'free' and card['checked_at'] and 1 <= card['rare_score'] <= 100


async def test_search_resumes_without_recharge(http, checker_env):
    client, pool, w = checker_env['client'], checker_env['pool'], checker_env['w']
    uid = 4001
    await me(http, uid)
    body = {
        'mode': 'auto',
        'filters': {
            'length_min': 6,
            'length_max': 7,
            'chars': 'letters',
            'category': 'regular',
        },
        'target': 3,
    }
    h = {**auth(uid), **key()}
    job = (await http.post('/api/search', json=body, headers=h)).json()
    again = (await http.post('/api/search', json=body, headers=h)).json()
    assert again['id'] == job['id']  # idempotent
    assert again['max_checks'] == 100 and (await me(http, uid))['balance'] == 0  # cheapest depth: 100 names for 30 stars
    r = await http.post('/api/search', json=body, headers={**auth(uid), **key()})
    assert r.status_code == 409 and r.json()['error']['details']['job_id'] == job['id']

    # first run: Telegram rate-limits after the first call -> job pauses
    calls_before = len(client.calls)
    original = client.__call__

    class Limited:
        n = 0

    async def limited(req):
        Limited.n += 1
        if Limited.n > 1:
            client.flood_all = True
        return await original(req)

    pool.sessions[1].client = limited
    await w._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:test')
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'running' and st['waiting_until'] is not None
    checked_first = st['checked']
    assert checked_first == 1
    # live scanner shows only names that were really checked
    assert [r['username'] for r in st['recent']] == client.calls[calls_before:][:1]

    # recover and resume from the cursor
    client.flood_all = False
    pool.sessions[1].client = client
    for p in pool.sessions.values():
        p.cooldown_until = None
    await w._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:test')
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'done'
    assert st['found'] == 3 and len(st['results']) == 3
    assert all(c['status'] == 'free' for c in st['results'])
    listed = (await http.get('/api/search', headers=auth(uid))).json()['items']
    assert listed[0]['preview'] == [c['username'] for c in st['results']][:3]  # home timeline chips
    assert (await me(http, uid))['found_total'] == 3
    names = client.calls[calls_before:]
    assert len(names) == len(set(names)), 'no username may be checked twice after resume'

    async with sessionmaker()() as db:
        charges = (await db.execute(select(func.count()).where(Ledger.user_id == uid, Ledger.reason == LedgerReason.search))).scalar_one()
    assert charges == 1
    assert (await me(http, uid))['balance'] == 0


async def test_theme_search(http, checker_env):
    """«By meaning»: the theme is turned into words once, stored with the job, and names are built from them."""
    uid = 4003
    await me(http, uid)
    await _set_balance(uid, 100)
    prev = (await http.get('/api/themes', params={'q': 'кофе'}, headers=auth(uid))).json()  # the preview is free
    assert prev['theme'] == 'coffee' and 'latte' in prev['words']
    body = {'mode': 'generator', 'pattern': 'theme', 'theme': 'кофе', 'filters': {'length_min': 5, 'length_max': 8}, 'target': 3}
    # a premium mode: locked until it is paid for once
    assert (await me(http, uid))['theme_unlocked'] is False
    assert (await http.get('/api/shop', headers=auth(uid))).json()['theme_price'] == 149
    r = await http.post('/api/search', json=body, headers={**auth(uid), **key()})
    assert r.status_code == 403 and r.json()['error']['code'] == 'THEME_LOCKED'
    r = await http.post('/api/search/theme/unlock', headers=auth(uid))
    assert r.status_code == 402 and r.json()['error']['code'] == 'INSUFFICIENT_BALANCE'
    await _set_balance(uid, 209)
    u1 = (await http.post('/api/search/theme/unlock', headers=auth(uid))).json()
    u2 = (await http.post('/api/search/theme/unlock', headers=auth(uid))).json()  # a double tap charges once
    assert u1 == u2 == {'theme_unlocked': True, 'balance': 60}
    m = await me(http, uid)
    assert m['theme_unlocked'] is True and m['balance'] == 60
    body['theme'] = ''
    r = await http.post('/api/search', json=body, headers={**auth(uid), **key()})
    assert r.status_code == 422 and r.json()['error']['code'] == 'THEME_EMPTY'
    assert (await me(http, uid))['balance'] == 60  # nothing charged
    job = (await http.post('/api/search', json={**body, 'theme': 'кофе'}, headers={**auth(uid), **key()})).json()
    assert job['pattern'] == 'theme' and job['filters']['theme'] == 'кофе' and job['filters']['words'] == prev['words']
    calls_before = len(checker_env['client'].calls)
    await checker_env['w']._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:theme')
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['checked'] > 0
    checked = checker_env['client'].calls[calls_before:]
    assert checked and sum(any(w[:4] in n for w in prev['words'] if len(w) >= 4) for n in checked) >= len(checked) * 0.6


async def test_search_stop_and_fail_refund(http, checker_env):
    w = checker_env['w']
    uid = 4002
    await me(http, uid)
    await _set_balance(uid, 60)
    body = {
        'mode': 'generator',
        'pattern': 'pronounceable',
        'filters': {'length_min': 5, 'length_max': 6},
        'target': 5,
    }
    job = (await http.post('/api/search', json=body, headers={**auth(uid), **key()})).json()
    stopped = (await http.post(f'/api/search/{job["id"]}/stop', headers=auth(uid))).json()
    assert stopped['status'] == 'cancelled'
    assert (await me(http, uid))['balance'] == 30  # stopping does not refund

    job2 = (await http.post('/api/search', json=body, headers={**auth(uid), **key()})).json()
    assert (await me(http, uid))['balance'] == 0
    async with sessionmaker()() as db:
        j = await db.get(SearchJob, uuid.UUID(job2['id']))
        from datetime import UTC, datetime, timedelta

        j.last_progress_at = datetime.now(UTC) - timedelta(hours=7)
        j.created_at = datetime.now(UTC) - timedelta(hours=7)
        await db.commit()
    await w.maintenance_once()
    st = (await http.get(f'/api/search/{job2["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'failed'
    assert (await me(http, uid))['balance'] == 30  # the whole price is refunded

    r = await http.post(
        '/api/search',
        json={
            **body,
            'filters': {'length_min': 5, 'length_max': 5, 'starts_with': 'abcdef'},
        },
        headers={**auth(uid), **key()},
    )
    assert r.status_code == 422


async def test_payments_and_slots(http, fake_bot):
    from app.services import payments

    ref = await me(http, 5001)
    uid = 5002
    await http.get('/api/me', headers=auth(uid, start_param=f'ref_{ref["referral_code"]}'))
    shop = (await http.get('/api/shop', headers=auth(uid))).json()
    assert 'products' not in shop  # bonus packs are gone: any amount, 1 ⭐ = 1 ⭐
    assert shop['next_slot_price'] == 50 and shop['free_requests'] == 30 and shop['check_price'] == 3
    assert [t['depth'] for t in shop['search_tiers']] == [100, 250, 500, 1000]

    o = (
        await http.post(
            '/api/orders',
            json={'kind': 'requests', 'quantity': 50},
            headers={**auth(uid), **key()},
        )
    ).json()
    inv = fake_bot.invoices[-1]
    assert inv['currency'] == 'XTR' and inv['prices'][0].amount == 50 and inv['payload'] == o['order_id']
    # nothing is credited before Telegram confirms the payment
    assert (await me(http, uid))['balance'] == 30
    assert await payments.validate_pre_checkout(uid, o['order_id'], 'XTR', 50) is None
    assert await payments.validate_pre_checkout(uid, o['order_id'], 'XTR', 1) is not None
    assert await payments.validate_pre_checkout(9999, o['order_id'], 'XTR', 50) is not None

    await payments.on_successful_payment(uid, o['order_id'], 'charge-1', 'XTR', 50)
    await payments.on_successful_payment(uid, o['order_id'], 'charge-1', 'XTR', 50)  # duplicate update
    assert (await me(http, uid))['balance'] == 80
    assert (await me(http, 5001))['balance'] == 30 + 10 + 15  # join + first purchase bonus
    order = (await http.get(f'/api/orders/{o["order_id"]}', headers=auth(uid))).json()
    assert order['status'] == 'paid'

    # slots are bought from the balance; a retry with the same key charges once
    assert (await http.post('/api/orders', json={'kind': 'slot'}, headers={**auth(uid), **key()})).status_code == 422
    h = {**auth(uid), **key()}
    r = (await http.post('/api/slots', json={}, headers=h)).json()
    assert r == {'slots_total': 2, 'balance': 30}
    assert (await http.post('/api/slots', json={}, headers=h)).json() == {'slots_total': 2, 'balance': 30}
    shop = (await http.get('/api/shop', headers=auth(uid))).json()
    assert shop['slots_total'] == 2 and shop['next_slot_price'] == 75
    r = await http.post('/api/slots', json={}, headers={**auth(uid), **key()})
    assert r.status_code == 402 and r.json()['error']['code'] == 'INSUFFICIENT_BALANCE'

    # unknown payment payload -> automatic refund, nothing credited
    await payments.on_successful_payment(uid, str(uuid.uuid4()), 'charge-x', 'XTR', 50)
    assert 'charge-x' in [c for _, c in fake_bot.refunds]

    # admin refund of the top-up takes the stars back (never below zero)
    r = await http.post(f'/api/admin/payments/{o["order_id"]}/refund', headers=auth(ADMIN))
    assert r.status_code == 200, r.text
    assert (await me(http, uid))['balance'] == 0
    hist = (await http.get('/api/orders', headers=auth(uid))).json()['items']
    assert [h['status'] for h in hist] == ['refunded']


async def test_custom_amount_top_up(http, fake_bot):
    """A top-up for any amount: 1 star = 1 request, no bonus, bounds checked on the server."""
    from app.services import payments

    uid = 5101
    start = (await me(http, uid))['balance']
    shop = (await http.get('/api/shop', headers=auth(uid))).json()
    assert shop['custom_min'] == 10 and shop['custom_max'] == 10_000
    o = (await http.post('/api/orders', json={'kind': 'requests', 'quantity': 37}, headers={**auth(uid), **key()})).json()
    inv = fake_bot.invoices[-1]
    assert inv['currency'] == 'XTR' and inv['prices'][0].amount == 37 and inv['payload'] == o['order_id']
    assert await payments.validate_pre_checkout(uid, o['order_id'], 'XTR', 37) is None
    assert await payments.validate_pre_checkout(uid, o['order_id'], 'XTR', 36) is not None
    assert (await me(http, uid))['balance'] == start  # nothing before Telegram confirms
    await payments.on_successful_payment(uid, o['order_id'], 'charge-custom', 'XTR', 37)
    assert (await me(http, uid))['balance'] == start + 37
    for bad in (9, 10_001, 0, -5):
        r = await http.post('/api/orders', json={'kind': 'requests', 'quantity': bad}, headers={**auth(uid), **key()})
        assert r.status_code == 422, bad
    r = await http.post('/api/orders', json={'kind': 'requests'}, headers={**auth(uid), **key()})
    assert r.status_code == 422  # the amount is required
    r = await http.post('/api/orders', json={'kind': 'requests', 'product_id': 1}, headers={**auth(uid), **key()})
    assert r.status_code == 422  # packs are no longer sold


async def test_monitoring_notifies_on_change(http, checker_env, fake_bot):
    client, w = checker_env['client'], checker_env['w']
    uid = 6001
    await me(http, uid)
    r = await http.post(
        '/api/monitors',
        json={'usernames': ['watchme', 'second', '1bad']},
        headers=auth(uid),
    )
    body = r.json()
    assert body['added'] == ['watchme']
    assert {s['reason'] for s in body['skipped']} == {'no_slots', 'invalid'}
    r = await http.post('/api/monitors', json={'usernames': ['third']}, headers=auth(uid))
    assert r.status_code == 409 and r.json()['error']['code'] == 'NO_FREE_SLOTS'

    # enable notifications (bot sends a real test message)
    r = await http.post('/api/me/notifications', headers=auth(uid))
    assert r.json()['can_notify'] is True

    client.overrides['watchme'] = 'taken'
    await w.monitor_once()
    m = (await http.get('/api/monitors', headers=auth(uid))).json()['items'][0]
    assert m['last_status'] == 'taken' and m['last_checked_at']
    sent_before = len(fake_bot.sent)
    # not due yet -> not checked again
    assert await w.monitor_once() == 0

    from sqlalchemy import update

    from app.db.models import Monitor

    async with sessionmaker()() as db:
        await db.execute(update(Monitor).values(next_check_at=func.now()))
        await db.commit()
    client.overrides['watchme'] = 'free'
    await w.monitor_once()
    assert len(fake_bot.sent) == sent_before + 1
    assert fake_bot.sent[-1][0] == uid and 'watchme' in fake_bot.sent[-1][1]
    # good news comes as the card image with a 🎉 effect
    assert fake_bot.photos and fake_bot.photos[-1][0] == uid and fake_bot.kw[-1].get('message_effect_id')
    async with sessionmaker()() as db:
        assert (await db.execute(select(func.count()).select_from(MonitorEvent))).scalar_one() >= 1

    assert (await http.delete('/api/monitors/watchme', headers=auth(uid))).status_code == 204
    assert (await http.get('/api/monitors', headers=auth(uid))).json()['slots_used'] == 0


async def test_effect_falls_back_to_plain_text(http, fake_bot):
    from app.services import notifier

    fake_bot.reject_effects = True
    try:
        assert await notifier.send(9301, 'hello', 'ru', effect='party') is None
        assert fake_bot.sent[-1] == (9301, 'hello') and 'message_effect_id' not in fake_bot.kw[-1]
    finally:
        fake_bot.reject_effects = False


async def test_favorites_share_language(http, fake_bot):
    uid = 7001
    await me(http, uid)
    assert (await http.post('/api/favorites', json={'username': 'melora'}, headers=auth(uid))).status_code == 204
    favs = (await http.get('/api/favorites', headers=auth(uid))).json()['items']
    assert favs[0]['username'] == 'melora' and favs[0]['is_favorite'] and favs[0]['status'] is None
    r = (await http.post('/api/share/melora', headers=auth(uid))).json()
    assert r['prepared_message_id'] == 'prepared-1' and r['image_url'].startswith('https://userhunt.test/media/cards/melora-')
    assert (await http.patch('/api/me', json={'language': 'en'}, headers=auth(uid))).json()['language'] == 'en'
    assert (await http.delete('/api/favorites/melora', headers=auth(uid))).status_code == 204


async def test_admin(http):
    uid = 8001
    await me(http, uid)
    assert (await http.get('/api/admin/stats', headers=auth(uid))).status_code == 403
    s = (await http.get('/api/admin/stats', headers=auth(ADMIN))).json()
    assert s['users_total'] >= 1 and 'checker' in s
    users = (await http.get('/api/admin/users?q=8001', headers=auth(ADMIN))).json()['items']
    assert users[0]['id'] == uid
    r = await http.post(f'/api/admin/users/{uid}/balance', json={'delta': 10}, headers=auth(ADMIN))
    assert r.json()['balance'] == 40
    r = await http.post(f'/api/admin/users/{uid}/block', json={'reason': 'spam'}, headers=auth(ADMIN))
    assert r.json()['is_blocked']
    assert (await http.get('/api/shop', headers=auth(uid))).status_code == 403
    assert (await http.get('/api/me', headers=auth(uid))).json()['is_blocked'] is True
    await http.post(f'/api/admin/users/{uid}/unblock', json={}, headers=auth(ADMIN))
    assert (await http.get('/api/shop', headers=auth(uid))).status_code == 200

    p = (await http.get('/api/admin/prices', headers=auth(ADMIN))).json()
    p['slot_prices'] = [60, 80, 120]
    assert 'products' not in p
    p['check_price'], p['theme_price'] = 4, 199
    p['search_tiers'] = [{'depth': 300, 'price': 80}, {'depth': 150, 'price': 40}]
    p2 = (await http.put('/api/admin/prices', json=p, headers=auth(ADMIN))).json()
    assert p2['slot_prices'] == [60, 80, 120]
    assert p2['theme_price'] == 199 and p2['check_price'] == 4 and p2['search_tiers'] == [{'depth': 150, 'price': 40}, {'depth': 300, 'price': 80}]
    p['search_tiers'] = [{'depth': 150, 'price': 40}, {'depth': 150, 'price': 50}]
    assert (await http.put('/api/admin/prices', json=p, headers=auth(ADMIN))).status_code == 422
    # put the defaults back for the other tests
    p['theme_price'] = 149
    p['check_price'], p['search_tiers'] = 3, [{'depth': d, 'price': c} for d, c in ((100, 30), (250, 60), (500, 100), (1000, 175))]
    assert (await http.put('/api/admin/prices', json=p, headers=auth(ADMIN))).status_code == 200
    assert (await http.get('/api/shop', headers=auth(uid))).json()['next_slot_price'] == 60
    for path in ('payments', 'searches', 'monitors', 'sessions'):
        assert (await http.get(f'/api/admin/{path}', headers=auth(ADMIN))).status_code == 200


async def test_admin_grant_by_username(http, fake_bot):
    uid = 8101
    r = await http.get('/api/me', headers=auth(uid, username='Lucky_User'))
    assert r.json()['balance'] == 30
    body = {'user': '@lucky_user', 'amount': 10}
    assert (await http.post('/api/admin/grant', json=body, headers=auth(uid, username='Lucky_User'))).status_code == 403
    h = {**auth(ADMIN), 'Idempotency-Key': 'grant-test-0001'}
    r = await http.post('/api/admin/grant', json=body, headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d['applied'] == 10 and d['user']['balance'] == 40 and d['notified'] is True
    assert fake_bot.sent[-1][0] == uid and '10' in fake_bot.sent[-1][1]
    # retry with the same key does not grant twice
    d = (await http.post('/api/admin/grant', json=body, headers=h)).json()
    assert d['replay'] is True and d['user']['balance'] == 40
    # by ID, negative amount is clamped to the balance, no notification
    sent = len(fake_bot.sent)
    d = (
        await http.post(
            '/api/admin/grant',
            json={'user': str(uid), 'amount': -100},
            headers=auth(ADMIN),
        )
    ).json()
    assert d['applied'] == -40 and d['user']['balance'] == 0 and len(fake_bot.sent) == sent
    r = await http.post(
        '/api/admin/grant',
        json={'user': 'nobody_here', 'amount': 5},
        headers=auth(ADMIN),
    )
    assert r.status_code == 404 and r.json()['error']['code'] == 'USER_NOT_FOUND'
    assert (
        await http.post(
            '/api/admin/grant',
            json={'user': 'lucky_user', 'amount': 0},
            headers=auth(ADMIN),
        )
    ).status_code == 422


async def test_webhook_secret(http):
    r = await http.post('/api/telegram/webhook', json={'update_id': 1})
    assert r.status_code == 403
    from app.config import get_settings

    token = get_settings().webhook_token
    assert re.fullmatch(r'[0-9a-f]{64}', token)
    raw = get_settings().webhook_secret
    r = await http.post(
        '/api/telegram/webhook',
        json={'update_id': 1},
        headers={'X-Telegram-Bot-Api-Secret-Token': raw},
    )
    assert r.status_code == 403  # Telegram sends the derived token, not the raw secret


async def _redis():
    from app.redis import get_redis

    return await get_redis()


async def test_cors_for_github_pages(http):
    r = await http.options(
        '/api/me',
        headers={
            'Origin': 'https://someone.github.io',
            'Access-Control-Request-Method': 'GET',
            'Access-Control-Request-Headers': 'authorization,idempotency-key',
        },
    )
    assert r.status_code == 200
    assert r.headers['access-control-allow-origin'] == 'https://someone.github.io'
    r = await http.options(
        '/api/me',
        headers={
            'Origin': 'https://evil.example',
            'Access-Control-Request-Method': 'GET',
        },
    )
    assert 'access-control-allow-origin' not in r.headers


async def test_admin_adds_checker_account(http, monkeypatch):
    """Phone -> code -> 2FA password from the panel; the session lands in the DB encrypted."""
    from cryptography.fernet import Fernet
    from telethon import errors

    from app.config import get_settings
    from app.db.models import MTProtoSession
    from app.services import crypto, session_login

    monkeypatch.setattr(get_settings(), 'session_encryption_key', Fernet.generate_key().decode())
    calls = []

    class Me:
        first_name = 'Checker'
        username = None

    class FakeClient:
        def __init__(self, session=''):
            self.session = self
            self.state = session or 'authkey'

        def save(self):
            return self.state

        async def connect(self):
            pass

        async def disconnect(self):
            pass

        async def send_code_request(self, phone):
            calls.append(('send', phone))
            return type('Sent', (), {'phone_code_hash': 'HASH'})()

        async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
            calls.append(('sign_in', self.state, code, phone_code_hash, password))
            if code == '00000':
                raise errors.PhoneCodeInvalidError(request=None)
            if code:
                self.state = 'authkey+code'
                raise errors.SessionPasswordNeededError(request=None)
            if password != 'secret':
                raise errors.PasswordHashInvalidError(request=None)
            self.state = 'authkey+authorized'

        async def get_me(self):
            return Me()

    monkeypatch.setattr(session_login, '_client', lambda session='': FakeClient(session))
    assert session_login._norm_phone('8 (999) 123-45-67') == '+79991234567'
    assert session_login._norm_phone('+44 7911 123456') == '+447911123456'

    assert (
        await http.post(
            '/api/admin/sessions/login',
            json={'phone': '+7 999 123-45-67'},
            headers=auth(8201),
        )
    ).status_code == 403
    r = await http.post(
        '/api/admin/sessions/login',
        json={'phone': '+7 999 123-45-67'},
        headers=auth(ADMIN),
    )
    assert r.status_code == 200, r.text
    flow = r.json()['flow_id']
    assert calls[-1] == ('send', '+79991234567') and r.json()['next'] == 'code'

    url = f'/api/admin/sessions/login/{flow}'
    r = await http.post(url, json={'code': '00000'}, headers=auth(ADMIN))
    assert r.status_code == 422 and r.json()['error']['code'] == 'CODE_INVALID'
    r = await http.post(url, json={'code': '12 345'}, headers=auth(ADMIN))
    assert r.json()['next'] == 'password'
    assert calls[-1][1:4] == ('authkey', '12345', 'HASH')
    r = await http.post(url, json={'password': 'nope'}, headers=auth(ADMIN))
    assert r.json()['error']['code'] == 'PASSWORD_INVALID'
    r = await http.post(url, json={'password': 'secret'}, headers=auth(ADMIN))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d['next'] == 'done' and d['phone_masked'] == '+799•••••567' and d['has_username'] is False

    async with sessionmaker()() as db:
        row = await db.get(MTProtoSession, d['session_id'])
        assert crypto.decrypt(row.session_enc) == 'authkey+authorized'
    assert any(s['id'] == d['session_id'] for s in (await http.get('/api/admin/sessions', headers=auth(ADMIN))).json())

    # the flow is single use
    assert (await http.post(url, json={'password': 'secret'}, headers=auth(ADMIN))).json()['error']['code'] == 'LOGIN_EXPIRED'
    assert (await http.delete(f'/api/admin/sessions/{d["session_id"]}', headers=auth(ADMIN))).status_code == 204
    assert (await http.delete(f'/api/admin/sessions/{d["session_id"]}', headers=auth(ADMIN))).status_code == 404


async def test_search_prefilter_skips_account_calls(http, checker_env):
    """Names the public t.me page shows as taken never reach an account; results still come from MTProto."""
    client, w = checker_env['client'], checker_env['w']
    uid = 4003
    await me(http, uid)

    class FakeTme:
        hits: list[str] = []

        async def taken(self, u):
            if len(u) % 2 == 0:
                self.hits.append(u)
                return True
            return None

    w.S.checker.tme = FakeTme()
    await _set_balance(uid, 60)
    try:
        body = {
            'mode': 'auto',
            'filters': {
                'length_min': 7,
                'length_max': 8,
                'chars': 'letters',
                'category': 'regular',
            },
            'target': 20,  # deep enough that ranking reaches both lengths
            'depth': 250,
        }
        job = (await http.post('/api/search', json=body, headers={**auth(uid), **key()})).json()
        before = len(client.calls)
        await w._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:test')
    finally:
        w.S.checker.tme = None
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'done' and st['found'] == 20, {k: st[k] for k in ('status', 'found', 'checked', 'max_checks', 'error', 'waiting_reason')}
    assert all(len(c['username']) % 2 == 1 and c['status'] == 'free' for c in st['results'])
    called = client.calls[before:]
    assert FakeTme.hits and not set(FakeTme.hits) & set(called)
    async with sessionmaker()() as db:
        from app.db.models import Check

        n = (await db.execute(select(func.count()).where(Check.source == 'tme'))).scalar_one()
    assert n == len(FakeTme.hits)


async def _set_balance(uid: int, value: int):
    from app.db.models import User

    async with sessionmaker()() as db:
        (await db.get(User, uid)).balance = value
        await db.commit()


async def test_search_depth_is_priced(http):
    uid = 4101
    await me(http, uid)
    await _set_balance(uid, 100)
    body = {'mode': 'auto', 'filters': {'length_min': 6, 'length_max': 7, 'chars': 'letters', 'category': 'regular'}, 'target': 3}
    r = await http.post('/api/search', json={**body, 'depth': 300}, headers={**auth(uid), **key()})
    assert r.status_code == 422 and r.json()['error']['details']['depths'] == [100, 250, 500, 1000]
    r = await http.post('/api/search', json={**body, 'depth': 500}, headers={**auth(uid), **key()})
    assert r.json()['max_checks'] == 500 and (await me(http, uid))['balance'] == 0
    await http.post(f'/api/search/{r.json()["id"]}/stop', headers=auth(uid))
    r = await http.post('/api/search', json={**body, 'depth': 1000}, headers={**auth(uid), **key()})
    assert r.status_code == 402 and r.json()['error']['code'] == 'INSUFFICIENT_BALANCE'


async def test_empty_search_returns_90_percent(http, checker_env):
    """A search that finishes without a single hit gives back 90% of its price, exactly once."""
    w = checker_env['w']
    uid = 4102
    await me(http, uid)

    class AllTaken:
        async def taken(self, u):
            return True

    w.S.checker.tme = AllTaken()
    try:
        body = {'mode': 'auto', 'filters': {'length_min': 6, 'length_max': 7, 'chars': 'letters', 'category': 'regular'}, 'target': 3}
        job = (await http.post('/api/search', json=body, headers={**auth(uid), **key()})).json()
        assert (await me(http, uid))['balance'] == 0
        await w._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:test')
        await w._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:test')
    finally:
        w.S.checker.tme = None
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'done' and st['found'] == 0 and st['checked'] == 100
    assert (await me(http, uid))['balance'] == 27  # 90% of 30


async def test_support_chat(http, fake_bot):
    from app.services import support

    uid, admin = 7101, 1000
    await me(http, uid)
    await me(http, admin)
    sent = len(fake_bot.sent)

    r = await http.post('/api/support', json={'text': 'Где мои звёзды? <b>'}, headers=auth(uid))
    assert r.status_code == 200 and r.json()['from_admin'] is False
    # the admin got it in the bot, escaped and tagged so a reply finds the user
    note = [t for c, t in fake_bot.sent[sent:] if c == admin][-1]
    assert '&lt;b&gt;' in note and f'#u{uid}' in note
    assert support.tagged_user(note) == uid

    assert (await http.post('/api/support', json={'text': '   '}, headers=auth(uid))).status_code == 422
    assert (await http.get('/api/admin/support', headers=auth(uid))).status_code == 403

    threads = (await http.get('/api/admin/support', headers=auth(admin))).json()['items']
    th = next(x for x in threads if x['user']['id'] == uid)
    assert th['unread'] == 1 and th['last']['text'].startswith('Где мои')
    assert (await http.get('/api/admin/stats', headers=auth(admin))).json()['support_unread'] >= 1

    r = await http.post(f'/api/admin/support/{uid}', json={'text': 'Уже начислили'}, headers=auth(admin))
    assert r.status_code == 200 and r.json()['from_admin'] is True
    assert fake_bot.sent[-1][0] == uid and 'Уже начислили' in fake_bot.sent[-1][1]
    assert (await me(http, uid))['support_unread'] == 1

    chat = (await http.get('/api/support', headers=auth(uid))).json()
    assert [m['text'] for m in chat['items']] == ['Где мои звёзды? <b>', 'Уже начислили']
    assert (await me(http, uid))['support_unread'] == 0
    thread = (await http.get(f'/api/admin/support/{uid}', headers=auth(admin))).json()
    assert thread['user']['id'] == uid and thread['items'][0]['read'] is True

    # a user cannot flood the admins
    codes = [(await http.post('/api/support', json={'text': f'спам {i}'}, headers=auth(uid))).status_code for i in range(6)]
    assert 429 in codes


async def test_support_reply_from_bot(fake_bot):
    """An admin answers by replying to the bot's notification; strangers' replies are ignored."""
    from types import SimpleNamespace

    from app.bot.handlers import on_admin_reply
    from app.db.models import SupportMessage, User

    uid = 7102
    async with sessionmaker()() as db:
        db.add(User(id=uid, first_name='Bo', referral_code='sup7102', language='en'))
        await db.commit()

    replies: list[str] = []

    def msg(from_id, text):
        async def reply(t):
            replies.append(t)

        return SimpleNamespace(
            from_user=SimpleNamespace(id=from_id), text=text, reply=reply, reply_to_message=SimpleNamespace(text=f'🆘 ... #u{uid}', caption=None)
        )

    await on_admin_reply(msg(555, 'not an admin'))
    await on_admin_reply(msg(1000, 'Hello from support'))
    assert replies == ['✅ Ответ отправлен']
    assert fake_bot.sent[-1][0] == uid and 'Support replied' in fake_bot.sent[-1][1]
    async with sessionmaker()() as db:
        rows = (await db.execute(select(SupportMessage.text).where(SupportMessage.user_id == uid))).scalars().all()
    assert rows == ['Hello from support']


async def test_reconcile_credits_lost_payments(http, fake_bot):
    """A paid order whose successful_payment never arrived is credited from Telegram's Star
    transactions, exactly once; foreign or mismatched transactions are left alone."""
    from types import SimpleNamespace

    from app.services import payments

    uid, admin = 5201, 1000
    start = (await me(http, uid))['balance']
    o = (await http.post('/api/orders', json={'kind': 'requests', 'quantity': 15}, headers={**auth(uid), **key()})).json()
    other = (await http.post('/api/orders', json={'kind': 'requests', 'quantity': 20}, headers={**auth(uid), **key()})).json()

    def tx(i, payload, amount, user_id=uid):
        return SimpleNamespace(
            id=f'tx-{i}', amount=amount, source=SimpleNamespace(type='user', transaction_type='invoice_payment', user=SimpleNamespace(id=user_id), invoice_payload=payload)
        )

    fake_bot.star_txs = [
        tx(1, 'not-an-order', 50),
        tx(2, o['order_id'], 15),  # the lost one
        tx(3, other['order_id'], 19),  # amount does not match the order
        tx(4, other['order_id'], 20, user_id=999),  # someone else's payment
    ]
    refunds = len(fake_bot.refunds)
    r = await http.post('/api/admin/payments/reconcile', headers=auth(admin))
    assert r.status_code == 200 and r.json() == {'transactions_seen': 4, 'credited': 1}
    assert (await me(http, uid))['balance'] == start + 15
    assert len(fake_bot.refunds) == refunds  # reconciling never refunds on its own
    assert (await http.get(f'/api/orders/{o["order_id"]}', headers=auth(uid))).json()['status'] == 'paid'
    assert (await http.get(f'/api/orders/{other["order_id"]}', headers=auth(uid))).json()['status'] == 'created'

    # running again (or the webhook arriving late) does not credit twice
    assert (await payments.reconcile(await _redis()))['credited'] == 0
    await payments.on_successful_payment(uid, o['order_id'], 'tx-2', 'XTR', 15)
    assert (await me(http, uid))['balance'] == start + 15

    h = (await http.get('/api/admin/payments/health', headers=auth(admin))).json()
    assert h['webhook']['last_error_message'] == 'Connection timed out' and h['last_reconcile']['credited'] == 1
    fake_bot.star_txs = []


async def test_order_sync_credits_right_after_payment(http, fake_bot):
    """The app asks the server to sync an order the moment Telegram says «paid»: it is credited from
    the Star transactions even if the payment update itself never came."""
    from types import SimpleNamespace

    uid = 5301
    start = (await me(http, uid))['balance']
    o = (await http.post('/api/orders', json={'kind': 'requests', 'quantity': 15}, headers={**auth(uid), **key()})).json()
    r = await http.post(f'/api/orders/{o["order_id"]}/sync', headers=auth(uid))
    assert r.status_code == 200 and r.json()['status'] == 'created'  # not paid in Telegram yet

    fake_bot.star_txs = [
        SimpleNamespace(id='tx-sync', amount=15, source=SimpleNamespace(type='user', transaction_type='invoice_payment', user=SimpleNamespace(id=uid), invoice_payload=o['order_id']))
    ]
    await (await _redis()).delete('stars:sync_lock')
    r = await http.post(f'/api/orders/{o["order_id"]}/sync', headers=auth(uid))
    assert r.json()['status'] == 'paid' and (await me(http, uid))['balance'] == start + 15
    assert (await http.post(f'/api/orders/{o["order_id"]}/sync', headers=auth(5302))).status_code == 404  # not yours
    fake_bot.star_txs = []


async def test_polling_mode_removes_webhook(fake_bot, monkeypatch):
    """BOT_MODE=polling (the default) drops the webhook so getUpdates works; nothing is set."""
    import app.main as m
    from app.config import get_settings

    calls: list[str] = []

    async def delete_webhook(**kw):
        calls.append(f'delete:{kw.get("drop_pending_updates")}')

    async def set_webhook(*a, **kw):
        calls.append('set')

    async def set_chat_menu_button(**kw):
        calls.append('menu')

    monkeypatch.setattr(fake_bot, 'delete_webhook', delete_webhook, raising=False)
    monkeypatch.setattr(fake_bot, 'set_webhook', set_webhook, raising=False)
    monkeypatch.setattr(fake_bot, 'set_chat_menu_button', set_chat_menu_button, raising=False)
    assert get_settings().bot_mode == 'polling'
    await m.configure_bot()
    assert calls == ['delete:False', 'menu']  # pending payments are kept
    monkeypatch.setattr(get_settings(), 'bot_mode', 'webhook')
    calls.clear()
    await m.configure_bot()
    assert calls == ['set', 'menu']


async def test_public_status_shows_bot_health_without_secrets(http):
    import os

    r = await http.get('/api/status')
    assert r.status_code == 200
    body = r.json()
    assert set(body['bot']) >= {'mode', 'polling', 'updates', 'last_error'}
    assert body['webhook']['set'] is True and body['webhook']['last_error'] == 'Connection timed out'
    assert os.environ['BOT_TOKEN'] not in r.text and os.environ['WEBHOOK_SECRET'] not in r.text


def test_get_me_tolerates_missing_capability_flags():
    """A getMe without the newest Bot API flags must still parse, or polling never starts."""
    from aiogram.types import BotFullInfo

    import app.bot.instance  # noqa: F401 — applies the lenient model

    me = BotFullInfo.model_validate({'id': 1, 'is_bot': True, 'first_name': 'UH', 'username': 'uh_bot'})
    assert me.username == 'uh_bot' and me.can_manage_bots is False


def test_open_button_launches_the_mini_app():
    """A t.me/<bot> link under the bot's own message only reopens the chat; it must be a web_app button."""
    from app.services.notifier import open_button, share_button

    b = open_button('ru', 'u_velor').inline_keyboard[0][0]
    assert b.web_app is not None and b.url is None
    assert b.web_app.url.endswith('sp=u_velor')
    assert share_button('ru', 'u_velor').inline_keyboard[0][0].url.endswith('startapp=u_velor')


async def test_long_telegram_charge_id_is_credited(http):
    """Real Stars charge ids can exceed 128 characters; storing one must not fail the payment."""
    from app.services import payments

    uid = 5301
    start = (await me(http, uid))['balance']
    o = (await http.post('/api/orders', json={'kind': 'requests', 'quantity': 15}, headers={**auth(uid), **key()})).json()
    charge = 'stxL' + 'x' * 250
    await payments.on_successful_payment(uid, o['order_id'], charge, 'XTR', 15)
    assert (await me(http, uid))['balance'] == start + 15
    assert (await http.get(f'/api/orders/{o["order_id"]}', headers=auth(uid))).json()['status'] == 'paid'


WALLET = 'UQAr9YLqnZHf4w7HIJyfujrw32EADu7saljfwv9tuE_01B-d'
PAYER = '0:' + '11' * 32
PAYER_USDT_WALLET = '0:' + '22' * 32


@pytest.fixture
def chain(monkeypatch):
    """Fake market prices and toncenter: $3 per GRAM, $1 per USDT, ⭐ = $0.015."""
    from app.config import get_settings
    from app.services import ton

    monkeypatch.setattr(get_settings(), 'ton_wallet', WALLET)
    monkeypatch.setattr(get_settings(), 'toncenter_api_key', 'test')  # no 1 rps pause
    state = {'txs': [], 'jettons': [], 'usdt_balance': 10**9, 'gram_balance': 12_480_000_000}

    async def usd():
        return {'TON': 3.0, 'USDT': 1.0}

    async def txs(limit=100):
        return state['txs']

    async def jettons(limit=100):
        return state['jettons']

    async def usdt_wallet(owner):
        return (PAYER_USDT_WALLET, state['usdt_balance']) if state['usdt_balance'] is not None else None

    monkeypatch.setattr(ton, '_fetch_usd', usd)
    monkeypatch.setattr(ton, '_fetch_transactions', txs)
    monkeypatch.setattr(ton, '_fetch_jetton_transfers', jettons)
    async def gram_balance(owner):
        return state['gram_balance']

    monkeypatch.setattr(ton, '_usdt_wallet', usdt_wallet)
    monkeypatch.setattr(ton, '_gram_balance', gram_balance)
    return state


def gram_tx(h, comment, value, **kw):
    return {'hash': h, 'description': {'aborted': False}, 'in_msg': {'source': PAYER, 'value': str(value), 'bounced': False,
            'message_content': {'decoded': {'type': 'text_comment', 'comment': comment}}, **kw}}


def usdt_tx(h, comment, amount, master='0:B113A994B5024A16719F69139328EB759596C38A25F59028B146FECDC3621DFE', **kw):
    return {'transaction_hash': h, 'transaction_aborted': False, 'jetton_master': master, 'amount': str(amount), 'source': PAYER,
            'destination': '0:2BF582EA9D91DFE30EC7209C9FBA3AF0DF61000EEEEC6A58DFC2FF6DB84FF4D4',
            'decoded_forward_payload': {'type': 'text_comment', 'comment': comment}, **kw}


async def test_gram_topup_end_to_end(http, chain):
    """Quote at the market rate -> wallet transfer with the order's comment -> credited once;
    an underpayment credits proportionally; foreign comments and bounced transfers are ignored."""
    from app.services import ton

    await (await _redis()).delete(ton.RATE_KEY)
    uid = 5401
    start = (await me(http, uid))['balance']
    shop = (await http.get('/api/shop', headers=auth(uid))).json()
    assert shop['crypto'] == {'gram': 200.0, 'usdt': pytest.approx(66.6667, rel=1e-4)}

    r = await http.post('/api/ton/orders', json={'stars': 100}, headers={**auth(uid), **key()})
    assert r.status_code == 200, r.text
    o = r.json()
    assert o['amount'] == '0.5' and o['stars'] == 100 and o['asset'] == 'gram'
    (msg,) = o['messages']
    assert msg['amount'] == '500000000' and ton.same_address(msg['address'], WALLET) and msg['payload']
    comment = (await _order_comment(o['order_id']))

    chain['txs'][:] = [gram_tx('h0', 'hello', 10**9), gram_tx('h1', comment, 500_000_000, bounced=True)]
    s = (await http.post(f'/api/orders/{o["order_id"]}/sync', headers=auth(uid))).json()
    assert s['status'] == 'created' and (await me(http, uid))['balance'] == start

    chain['txs'].append(gram_tx('h2', comment.lower(), 500_000_000))
    await (await _redis()).delete('ton:sync_lock')
    s = (await http.post(f'/api/orders/{o["order_id"]}/sync', headers=auth(uid))).json()
    assert s['status'] == 'paid' and s['currency'] == 'TON' and s['amount_crypto'] == '0.5'
    assert (await me(http, uid))['balance'] == start + 100
    assert (await ton.poll())['credited'] == 0  # seen again: never twice

    # underpaid order: 0.25 of 0.5 GRAM -> half the stars
    o2 = (await http.post('/api/ton/orders', json={'stars': 100}, headers={**auth(uid), **key()})).json()
    chain['txs'].append(gram_tx('h3', await _order_comment(o2['order_id']), 250_000_000))
    assert (await ton.poll())['credited'] == 1
    assert (await me(http, uid))['balance'] == start + 150

    # Stars refunds cannot touch a crypto order
    r = await http.post(f'/api/admin/payments/{o["order_id"]}/refund', headers=auth(1000))
    assert r.status_code == 409


async def test_usdt_topup_end_to_end(http, chain):
    """USDT: a jetton transfer from the payer's own USDT wallet; a look-alike token with the same
    comment is ignored; not enough USDT is refused before the wallet is asked."""
    import base64

    from app.services import ton

    await (await _redis()).delete(ton.RATE_KEY)
    uid = 5403
    start = (await me(http, uid))['balance']

    r = await http.post('/api/ton/orders', json={'stars': 100, 'asset': 'usdt'}, headers={**auth(uid), **key()})
    assert r.status_code == 422  # the wallet must be connected first

    chain['usdt_balance'] = 1_000_000  # 1 USDT, the order needs 1.5
    r = await http.post('/api/ton/orders', json={'stars': 100, 'asset': 'usdt', 'sender': PAYER}, headers={**auth(uid), **key()})
    assert r.status_code == 409 and r.json()['error']['details'] == {'need': '1.5', 'have': '1'}

    chain['usdt_balance'] = 10**9
    o = (await http.post('/api/ton/orders', json={'stars': 100, 'asset': 'usdt', 'sender': PAYER}, headers={**auth(uid), **key()})).json()
    assert o['amount'] == '1.5'
    (msg,) = o['messages']
    assert ton.same_address(msg['address'], PAYER_USDT_WALLET) and msg['amount'] == str(ton.JETTON_GAS)
    body = base64.b64decode(msg['payload'])
    assert body[:4] == b'\xb5\xee\x9c\x72'
    comment = await _order_comment(o['order_id'])
    assert comment.encode() in body  # the comment rides in the forward payload

    chain['jettons'][:] = [usdt_tx('j1', comment, 1_500_000, master='0:' + 'ab' * 32)]  # fake token
    assert (await ton.poll())['credited'] == 0
    chain['jettons'].append(usdt_tx('j2', comment, 1_500_000))
    assert (await ton.poll())['credited'] == 1
    assert (await me(http, uid))['balance'] == start + 100
    o_ = (await http.get(f'/api/orders/{o["order_id"]}', headers=auth(uid))).json()
    assert o_['currency'] == 'USDT' and o_['amount_crypto'] == '1.5' and o_['status'] == 'paid'
    assert (await http.get('/api/orders/summary', headers=auth(uid))).json() == {'total': 100, 'stars': 0, 'gram': 0, 'usdt': 100}
    # the same comment paid in GRAM does not complete a USDT order (and it is already paid anyway)
    chain['txs'][:] = [gram_tx('g9', comment, 10**9)]
    assert (await ton.poll())['credited'] == 0


async def test_wallet_balances(http, chain):
    """The top-up cards show what the connected wallet holds; bad addresses are refused."""
    from app.services import ton

    r = await _redis()
    await r.delete(ton.RATE_KEY, f'ton:wallet:{PAYER.upper()}')
    chain['usdt_balance'] = 410_000
    w = (await http.get('/api/ton/wallet', params={'address': PAYER}, headers=auth(5404))).json()
    assert w == {'address': ton.friendly(PAYER, bounceable=False), 'gram': 12.48, 'usdt': 0.41, 'gram_usd': 37.44, 'usdt_usd': 0.41}
    chain['usdt_balance'] = None  # never held USDT; still cached for 20 s, so the next read is the same
    assert (await http.get('/api/ton/wallet', params={'address': ton.friendly(PAYER)}, headers=auth(5404))).json()['usdt'] == 0.41
    await r.delete(f'ton:wallet:{PAYER.upper()}')
    assert (await http.get('/api/ton/wallet', params={'address': PAYER}, headers=auth(5404))).json()['usdt'] == 0
    assert (await http.get('/api/ton/wallet', params={'address': 'nope'}, headers=auth(5404))).status_code == 422


async def _order_comment(order_id: str) -> str:
    import uuid as _uuid

    from app.db.models import Order
    from app.db.session import sessionmaker

    async with sessionmaker()() as db:
        return (await db.get(Order, _uuid.UUID(order_id))).pay_comment


async def test_crypto_off_without_wallet(http, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), 'ton_wallet', '')
    shop = (await http.get('/api/shop', headers=auth(5402))).json()
    assert shop['crypto'] is None
    r = await http.post('/api/ton/orders', json={'stars': 100}, headers={**auth(5402), **key()})
    assert r.status_code == 503


async def test_ton_manifest(http):
    m = (await http.get('/api/ton/manifest.json')).json()
    assert m['name'] == 'UserHunt' and m['iconUrl'].endswith('/api/ton/icon.png')
    assert (await http.get('/api/ton/icon.png')).headers['content-type'] == 'image/png'


async def test_search_space_checked_before_charge_and_unused_refunded(http, checker_env):
    """Narrow filters: a deep tier is refused before charging; the cheapest tier runs out of names,
    finishes as «exhausted» and returns the unchecked share of the price."""
    uid = 4010
    await me(http, uid)
    await _set_balance(uid, 300)
    narrow = {'length_min': 5, 'length_max': 5, 'chars': 'letters', 'category': 'regular', 'starts_with': 'zqx'}
    r = await http.post('/api/search', json={'mode': 'auto', 'filters': narrow, 'target': 20, 'depth': 1000}, headers={**auth(uid), **key()})
    assert r.status_code == 422 and r.json()['error']['code'] == 'SEARCH_SPACE_SMALL'
    d = r.json()['error']['details']
    assert d['available'] < 1000 and d['depth'] == 500
    assert (await me(http, uid))['balance'] == 300  # nothing charged

    tiny = {**narrow, 'starts_with': 'zqxw'}  # 26 names at most, the cheapest tier is still allowed
    job = (await http.post('/api/search', json={'mode': 'auto', 'filters': tiny, 'target': 20, 'depth': 100}, headers={**auth(uid), **key()})).json()
    assert job['max_checks'] == 100 and (await me(http, uid))['balance'] == 270
    await checker_env['w']._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:tiny')
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'done' and st['error'] == 'exhausted'
    assert 0 < st['checked'] <= 26 and st['found'] < 20
    back = 30 * (100 - st['checked']) // 100
    if st['found'] == 0:
        back = max(back, 27)
    assert (await me(http, uid))['balance'] == 270 + back
    # running it again never refunds twice
    await checker_env['w']._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:tiny')
    assert (await me(http, uid))['balance'] == 270 + back


async def test_check_log_keeps_90_days_and_what_is_still_in_use(http):
    """Old checks are pruned, but never the last check of a username (its known status) nor the
    checks behind search results (both cascade from checks)."""
    from datetime import UTC, datetime, timedelta

    from app.db.models import Check, JobStatus, SearchResult, UsernameState, UStatus
    from app.workers.checker import prune_checks

    old = datetime.now(UTC) - timedelta(days=91)
    recent = datetime.now(UTC) - timedelta(days=89)
    async with sessionmaker()() as db:
        def chk(name, at):
            c = Check(username=name, status=UStatus.taken, source='mtproto', checked_at=at)
            db.add(c)
            return c

        gone = chk('prunedold', old)
        superseded = chk('keptstate', old)
        last = chk('keptstate', old - timedelta(days=1))  # older, but still the name's last known check
        in_result = chk('keptresult', old)
        fresh = chk('freshcheck', recent)
        await db.flush()
        db.add(UsernameState(username='keptstate', last_status=UStatus.taken, last_check_id=last.id, checked_at=last.checked_at))
        job = SearchJob(id=uuid.uuid4(), user_id=(await me(http, 4020))['id'], mode='auto', filters={}, seed=1, status=JobStatus.done, target=1, max_checks=100, idempotency_key='prune-test')
        db.add(job)
        await db.flush()
        db.add(SearchResult(job_id=job.id, position=0, username='keptresult', check_id=in_result.id))
        await db.commit()
        ids = {'gone': gone.id, 'superseded': superseded.id, 'last': last.id, 'in_result': in_result.id, 'fresh': fresh.id}

    assert await prune_checks(90) >= 2
    async with sessionmaker()() as db:
        left = set((await db.execute(select(Check.id).where(Check.id.in_(ids.values())))).scalars())
        assert left == {ids['last'], ids['in_result'], ids['fresh']}
        assert await db.get(UsernameState, 'keptstate') is not None
        assert (await db.execute(select(func.count()).where(SearchResult.job_id == job.id))).scalar_one() == 1
    assert await prune_checks(0) == 0  # 0 keeps everything


async def test_search_learns_lengths_from_past_checks(http, checker_env):
    from datetime import UTC, datetime

    from app.db.models import Check, UsernameState, UStatus
    from app.services import learning

    now = datetime.now(UTC)
    async with sessionmaker()() as db:
        names = [('takn' + chr(97 + i // 26) + chr(97 + i % 26), UStatus.taken) for i in range(150)]
        names += [('freenm' + chr(97 + i // 26) + chr(97 + i % 26), UStatus.free) for i in range(150)]
        for u, st in names:
            c = Check(username=u, status=st, source='mtproto', checked_at=now)
            db.add(c)
            await db.flush()
            db.add(UsernameState(username=u, last_status=st, last_check_id=c.id, checked_at=now))
        await db.commit()
    await (await _redis()).delete(learning.CACHE_KEY)

    uid = 4030
    await me(http, uid)
    await _set_balance(uid, 100)
    body = {'mode': 'auto', 'filters': {'length_min': 6, 'length_max': 8, 'chars': 'letters', 'category': 'regular'}, 'target': 3}
    job = (await http.post('/api/search', json=body, headers={**auth(uid), **key()})).json()
    w = dict(job['filters']['bias']['len'])
    assert w[8] > w[6]  # 8-letter names were free, 6-letter ones taken
    await checker_env['w']._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:learn')
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'done' and st['checked'] > 0
