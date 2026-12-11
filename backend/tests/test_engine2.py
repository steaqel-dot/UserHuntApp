"""Search Engine 2.0: fair pool, pacing, adaptive interval, holds, Fragment lot index, monitoring
through t.me, mutations, metrics and the ETA."""

import asyncio
import itertools
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.db.session import sessionmaker
from tests.conftest import FakeClient, auth
from tests.test_api import _redis, _set_balance, key, me


# ---------------------------------------------------------------- pool
class _Slow(FakeClient):
    """Answers after a short pause, so the waiters really queue."""

    async def __call__(self, req):
        await asyncio.sleep(0.01)
        return await super().__call__(req)


def _pool(n=1):
    from app.services.session_pool import PoolSession, SessionPool

    pool = SessionPool()
    for i in range(n):
        pool.sessions[100 + i] = pool.setup(PoolSession(id=100 + i, phone_masked='x', client=_Slow()))
    return pool


async def test_fair_queue_shares_accounts_by_weight_and_manual_goes_first():
    from app.services.session_pool import PRIORITY_MANUAL, PRIORITY_SEARCH

    pool = _pool(1)
    served: list[str] = []

    async def call(flow, weight, priority=PRIORITY_SEARCH):
        async with pool.acquire(priority, 10, flow, weight):
            served.append(flow)
            await asyncio.sleep(0.002)

    # a big search (60 waiting calls) and a small one (10) arrive together; the paid one weighs 2
    tasks = [asyncio.create_task(call('big', 1.0)) for _ in range(60)]
    tasks += [asyncio.create_task(call('paid', 2.0)) for _ in range(30)]
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(call('manual', 1.0, PRIORITY_MANUAL)))
    await asyncio.gather(*tasks)
    first = served[:31]
    assert served.index('manual') <= 2  # manual jumps the queue
    # while both searches wait, the paid one gets about two calls for each call of the other
    assert 18 <= first.count('paid') <= 22, first
    await pool.close()


async def test_pacing_spreads_the_daily_cap_and_fails_fast_when_the_wait_is_too_long():
    from app.services.session_pool import NoSessionAvailable

    pool = _pool(1)
    p = pool.sessions[100]
    p.burst, p.refill, p.tokens = 2.0, 400 / 86400, -1.0
    for _ in range(2):
        async with pool.acquire(1, 1):
            pass
    t0 = time.monotonic()
    with pytest.raises(NoSessionAvailable) as e:
        async with pool.acquire(1, 5):
            pass
    assert time.monotonic() - t0 < 1  # did not sit out the 5 s: the next token is ~3.6 min away
    assert e.value.available_at > datetime.now(UTC) + timedelta(minutes=2)
    assert pool.capacity_per_hour() <= 17  # 400/day = ~16.7 per hour once the burst is spent
    await pool.close()


async def test_flood_slows_the_account_down_and_three_floods_rest_it():
    pool = _pool(1)
    pool.s.session_min_interval = 4.0
    try:
        p = pool.sessions[100]
        await pool.flood(p, 10)
        assert p.interval == 6.0 and p.cooldown_until < datetime.now(UTC) + timedelta(seconds=20)
        await pool.flood(p, 10)
        await pool.flood(p, 10)
        assert p.interval == 13.5
        assert p.cooldown_until > datetime.now(UTC) + timedelta(minutes=29)  # quarantined
        assert pool.snapshot()[0]['floods_1h'] == 3
    finally:
        pool.s.session_min_interval = 0.0
        await pool.close()


# ---------------------------------------------------------------- search
async def test_found_names_are_held_from_other_users(http, checker_env):
    w = checker_env['w']
    body = {'mode': 'auto', 'filters': {'length_min': 6, 'length_max': 6, 'chars': 'letters', 'category': 'regular'}, 'target': 5}
    a, b = 4501, 4502
    for uid in (a, b):
        await me(http, uid)
        await _set_balance(uid, 30)
    redis = await _redis()
    job_a = (await http.post('/api/search', json=body, headers={**auth(a), **key()})).json()
    await w._run_search(uuid.UUID(job_a['id']), redis, 'searchlock:ha')
    found_a = [c['username'] for c in (await http.get(f'/api/search/{job_a["id"]}', headers=auth(a))).json()['results']]
    assert len(found_a) == 5
    assert [await redis.get(f'hold:{u}') for u in found_a] == [str(a).encode()] * 5

    # user B's search walks the very same stream: A's finds are skipped, not handed out again
    async with sessionmaker()() as db:
        from app.db.models import SearchJob

        seed = (await db.get(SearchJob, uuid.UUID(job_a['id']))).seed
    job_b = (await http.post('/api/search', json=body, headers={**auth(b), **key()})).json()
    async with sessionmaker()() as db:
        jb = await db.get(SearchJob, uuid.UUID(job_b['id']))
        jb.seed, jb.filters = seed, (await db.get(SearchJob, uuid.UUID(job_a['id']))).filters
        await db.commit()
    await w._run_search(uuid.UUID(job_b['id']), redis, 'searchlock:hb')
    found_b = [c['username'] for c in (await http.get(f'/api/search/{job_b["id"]}', headers=auth(b))).json()['results']]
    assert found_b and not set(found_b) & set(found_a)


async def test_fragment_lot_index_is_checked_first_without_accounts(http, checker_env):
    from app.config import get_settings
    from app.db.models import FragmentLot

    w, client, frag = checker_env['w'], checker_env['client'], checker_env['fragment']
    now = datetime.now(UTC)
    lots = ['lotzen', 'lotmira', 'lotkavo']
    async with sessionmaker()() as db:
        for u in lots + ['oldlotx']:
            db.add(FragmentLot(username=u, status='for_sale', price_ton='50', seen_at=now if u != 'oldlotx' else now - timedelta(hours=5)))
        await db.commit()
    for u in lots:
        frag.data[u] = ('for_sale', '50')
    frag.data['lotmira'] = ('sold', '50')  # sold since the listing was read: must not be reported

    s = get_settings()
    s.fragment_index_minutes = 30
    try:
        uid = 4503
        await me(http, uid)
        body = {'mode': 'auto', 'filters': {'length_min': 6, 'length_max': 7, 'chars': 'letters', 'category': 'collectible', 'starts_with': 'l'}, 'target': 2}
        job = (await http.post('/api/search', json=body, headers={**auth(uid), **key()})).json()
    finally:
        s.fragment_index_minutes = 0
    assert set(job['filters']['lots']) == set(lots)  # fresh lots only, matching the filters
    before = len(client.calls)
    await w._run_search(uuid.UUID(job['id']), await _redis(), 'searchlock:lots')
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['status'] == 'done' and {c['username'] for c in st['results']} == {'lotzen', 'lotkavo'}
    assert all(c['status'] == 'fragment_available' for c in st['results'])
    assert not set(client.calls[before:]) & set(lots)  # no account call for the listed lots


def test_fragment_listing_parser():
    from app.services.fragment import FragmentParseError, parse_listing

    row = '''<tr class="tm-row-selectable"><td><a href="/username/{u}" class="table-cell">
      <div class="table-cell-value tm-value">@{u}</div></a></td>
      <td class="thin-last-col"><a href="/username/{u}" class="table-cell"><div class="table-cell-value tm-value icon-before icon-ton">{p}</div>
      <div class="table-cell-desc"><time datetime="2027-01-01T00:00:00+00:00">soon</time></div></a></td>
      <td class="wide-last-col wide-only"><a href="/username/{u}" class="table-cell"><div class="table-cell-value tm-value {cls}">{st}</div></a></td></tr>'''
    html = '<table class="table tm-table"><tbody>' + ''.join(
        row.format(u=u, p=p, cls=c, st=st)
        for u, p, c, st in (
            ('alpha', '1,250', 'tm-status-avail', 'For sale'),
            ('bravo', '99', 'tm-status-avail', 'On auction'),
            ('charlie', '7', 'tm-status-unavail', 'Sold'),
        )
    ) + '<tr class="tm-row-selectable"><td colspan="3"><a class="js-load-more" data-next-offset="500">Show more</a></td></tr></tbody></table>'
    lots = {i.url.rsplit('/', 1)[-1]: i for i in parse_listing(html)}
    assert set(lots) == {'alpha', 'bravo'}
    assert lots['alpha'].status == 'for_sale' and lots['alpha'].price_ton == '1250' and lots['alpha'].ends_at is None
    assert lots['bravo'].status == 'auction' and lots['bravo'].ends_at == '2027-01-01T00:00:00+00:00'
    with pytest.raises(FragmentParseError):
        parse_listing('<html><body>maintenance</body></html>')


async def test_monitoring_uses_tme_once_an_account_confirmed_the_name(http, checker_env):
    from sqlalchemy import update

    from app.db.models import Monitor
    from app.workers.checker import MON_CONFIRMED

    w, client = checker_env['w'], checker_env['client']
    redis = await _redis()

    class Tme:
        calls: list[str] = []

        async def taken(self, u):
            self.calls.append(u)
            return True

    uid = 6501
    await me(http, uid)
    assert (await http.post('/api/monitors', json={'usernames': ['tmewatch']}, headers=auth(uid))).json()['added'] == ['tmewatch']
    client.overrides['tmewatch'] = 'taken'
    old_tme, old_redis = w.S.checker.tme, w.S.checker.redis
    w.S.checker.tme, w.S.checker.redis = Tme(), redis
    try:
        await redis.delete(MON_CONFIRMED.format('tmewatch'), 'chk:1:tmewatch')
        await w.monitor_once()  # first time: an account checks (nothing confirmed yet)
        assert client.calls[-1] == 'tmewatch' and await redis.exists(MON_CONFIRMED.format('tmewatch'))
        n = len(client.calls)
        await redis.delete('chk:1:tmewatch')
        async with sessionmaker()() as db:
            await db.execute(update(Monitor).where(Monitor.username == 'tmewatch').values(next_check_at=datetime.now(UTC)))
            await db.commit()
        await w.monitor_once()  # now t.me answers: no account call
        assert len(client.calls) == n and Tme.calls == ['tmewatch']
        m = (await http.get('/api/monitors', headers=auth(uid))).json()['items'][0]
        assert m['last_status'] == 'taken'
    finally:
        w.S.checker.tme, w.S.checker.redis = old_tme, old_redis


# ---------------------------------------------------------------- discovery
def test_mutations_stay_close_to_recent_finds():
    import random

    from app.services.generator import Spec, arm_of, candidates, mutate

    rng = random.Random(1)
    for _ in range(200):
        m = mutate(rng, 'kavomi', 6)
        assert len(m) == 6 and m.isalpha() and sum(a != b for a, b in zip(m, 'kavomi', strict=True)) <= 4
    assert len(mutate(rng, 'kavomi', 8)) == 8 and len(mutate(rng, 'kavomi', 5)) == 5

    bias = {'arms': [['pron', 0.1], ['rand', 0.1], ['mut', 0.8]], 'seeds': ['kavomi', 'lunera']}
    spec = Spec.from_filters({'length_min': 6, 'length_max': 6, 'bias': bias}, 'auto', None)
    names = list(itertools.islice(candidates(7, spec), 300))
    muts = [u for u in names if arm_of(u, spec) == 'mut']
    assert len(muts) > 100  # a large share of the names come from the seeds
    # the stream stays deterministic per seed, so a paused job resumes on the same names
    assert names == list(itertools.islice(candidates(7, spec), 300))


def test_ranking_prefers_what_the_history_says_is_free():
    from app.services import learning

    rows = [('zuvexa' + c, True) for c in 'abcdefghij'] * 30 + [('qqtrmp' + c, False) for c in 'abcdefghij'] * 30
    model = learning.compute(rows)['model']
    assert learning.rank_key(model, 'zuvexo') > learning.rank_key(model, 'qqtrmz')
    assert learning.logit(None, 'abc') is None and learning.rank_key(None, 'abcdef') > 0


async def test_metrics_and_eta(http, checker_env):
    from app.services import metrics

    redis = await _redis()
    metrics.bump('src_mtproto', 30)
    metrics.bump('src_tme', 60)
    metrics.bump('skip_known', 10)
    await metrics.flush(redis)
    s = metrics.summary(await metrics.window(redis, 5), 5)
    assert s['src_mtproto'] >= 30 and s['names'] >= 100 and 0 < s['mtproto_share'] <= 1

    uid = 4504
    await me(http, uid)
    body = {'mode': 'auto', 'filters': {'length_min': 6, 'length_max': 7, 'chars': 'letters', 'category': 'regular'}, 'target': 3}
    job = (await http.post('/api/search', json=body, headers={**auth(uid), **key()})).json()
    await redis.set('checker:stats', json.dumps({'ts': time.time(), 'capacity_per_hour': 600, 'mtproto_share': 0.5, 'queue': {'search_flows': 2}}))
    st = (await http.get(f'/api/search/{job["id"]}', headers=auth(uid))).json()
    assert st['eta_seconds'] == int(100 * 0.5 / (600 / 2) * 3600)  # 100 names, half need an account
    await http.post(f'/api/search/{job["id"]}/stop', headers=auth(uid))
    r = await http.get('/api/admin/stats', headers=auth(1000))
    assert r.status_code == 200 and 'search' in r.json()['checker']
