"""The checker process: the only process that owns MTProto sessions.

Runs in one asyncio loop:
* arq worker on QUEUE_FAST — manual checks (user is waiting);
* arq worker on QUEUE_SLOW — search jobs (resumable, see docs §2.5);
* monitor loop — every username due is checked, users notified on status change;
* maintenance loop — reloads sessions, re-queues stalled/waiting searches, fails hopeless ones
  with a refund, publishes pool stats for the admin panel.

Start: python -m app.workers.checker
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import signal
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from arq.worker import Worker, func
from sqlalchemy import and_, or_, select, text, update
from sqlalchemy import func as sa_func

from app.config import get_settings
from app.db.models import (
    JobStatus,
    Ledger,
    LedgerReason,
    Monitor,
    MonitorEvent,
    SearchJob,
    SearchResult,
    User,
    UsernameState,
    UStatus,
)
from app.db.session import sessionmaker
from app.redis import QUEUE_FAST, QUEUE_SLOW, get_redis, redis_settings
from app.services import billing, learning, lot_index, metrics, notifier, probe, records, stock
from app.services.checker import Checker, CheckerUnavailable, Outcome
from app.services.fragment import FragmentClient
from app.services.generator import Spec, arm_of, candidates, resume
from app.services.session_pool import (
    PRIORITY_MANUAL,
    PRIORITY_MONITOR,
    PRIORITY_SEARCH,
    PRIORITY_WARM,
    SessionPool,
)
from app.services.tme import TmeClient

log = logging.getLogger('userhunt.checker')


class State:
    pool: SessionPool
    checker: Checker
    fragment: FragmentClient
    tme: TmeClient
    next_prune: float = 0.0  # monotonic time of the next check-log cleanup
    next_lots: float = 0.0  # monotonic time of the next Fragment lot index refresh
    probe: list = []  # last report of the limit probe


S = State()


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- manual check
async def manual_check(ctx, username: str) -> dict:
    try:
        out = await S.checker.check(username, PRIORITY_MANUAL, with_fragment=True, max_wait=30)
    except CheckerUnavailable as e:
        return {
            'check_id': None,
            'available_at': e.available_at.isoformat() if e.available_at else None,
        }
    async with sessionmaker()() as db:
        chk = await records.record(db, out)
        await db.commit()
        return {'check_id': chk.id, 'status': out.status}


# ---------------------------------------------------------------- search jobs
SKIP_KNOWN = {UStatus.taken, UStatus.invalid, UStatus.fragment_sold}
SKIP_KNOWN_FOR = timedelta(days=30)  # taken names almost never come back; monitoring is there for those that do


def is_found(status: str, category: str) -> bool:
    if category == 'regular':
        return status == 'free'
    if category == 'collectible':
        return status == 'fragment_available'
    return status in ('free', 'fragment_available')


async def _fail_and_refund(db, job: SearchJob, reason: str):
    job.status = JobStatus.failed
    job.error = reason
    job.finished_at = _now()
    job.waiting_until = None
    charge = await billing.find(db, f'search:{job.id}')
    await billing.apply(
        db,
        job.user_id,
        -charge.delta if charge is not None else 0,
        LedgerReason.refund,
        f'refund:search:{job.id}',
        'search',
        str(job.id),
    )


EMPTY_REFUND_PERCENT = 90


async def _refund_empty(db, job: SearchJob) -> int:
    """A finished search that found nothing returns 90% of its price. Idempotent per job."""
    charge = await billing.find(db, f'search:{job.id}')
    amount = (-charge.delta) * EMPTY_REFUND_PERCENT // 100 if charge is not None and charge.delta < 0 else 0
    if amount <= 0:
        return 0
    ok = await billing.apply(db, job.user_id, amount, LedgerReason.refund, f'refund90:search:{job.id}', 'search', str(job.id))
    return amount if ok else 0


async def _refund_unused(db, job: SearchJob) -> int:
    """The filters ran out of names before the paid depth: the unchecked share of the price goes
    back (at least 90% when nothing was found). Idempotent per job."""
    charge = await billing.find(db, f'search:{job.id}')
    price = -charge.delta if charge is not None and charge.delta < 0 else 0
    unused = max(0, job.max_checks - job.checked)
    amount = price * unused // max(1, job.max_checks)
    if job.found == 0:
        amount = max(amount, price * EMPTY_REFUND_PERCENT // 100)
    if amount <= 0:
        return 0
    ok = await billing.apply(db, job.user_id, amount, LedgerReason.refund, f'refund_unused:search:{job.id}', 'search', str(job.id))
    return amount if ok else 0


async def run_search(ctx, job_id: str):
    redis = await get_redis()
    lock_key = f'searchlock:{job_id}'
    token = uuid.uuid4().hex
    if not await redis.set(lock_key, token, nx=True, ex=120):
        return 'locked'  # another runner is active
    try:
        await _run_search(uuid.UUID(job_id), redis, lock_key)
    finally:
        if await redis.get(lock_key) == token.encode():
            await redis.delete(lock_key)


RECENT_KEEP = 8
BLOCK = 48  # names ranked together; must stay below 63 (one bit each in SearchJob.done_mask)
PAID_WEIGHT = 2.0  # searches of users who ever bought stars get twice the share of the accounts
HOLD_KEY = stock.HOLD_KEY


async def _search_weight(db, user_id: int) -> float:
    paid = (await db.execute(select(Ledger.id).where(Ledger.user_id == user_id, Ledger.reason == LedgerReason.purchase).limit(1))).first()
    return PAID_WEIGHT if paid else 1.0


async def _held_by_others(redis, names: list[str], user_id: int) -> set[str]:
    """Names another user's search found free recently: not handed out twice (soft hold)."""
    if not names:
        return set()
    try:
        vals = await redis.mget([HOLD_KEY.format(u) for u in names])
    except Exception:  # noqa: BLE001 — without Redis nothing is held
        return set()
    me = str(user_id).encode()
    return {u for u, v in zip(names, vals, strict=True) if v is not None and v != me}


async def _model(db, redis) -> dict | None:
    try:
        return (await learning.stats(db, redis)).get('model')
    except Exception:  # noqa: BLE001 — ranking is optional
        log.exception('learning model unavailable; checking in stream order')
        return None


async def _run_search(jid: uuid.UUID, redis, lock_key: str):
    s = get_settings()
    async with sessionmaker()() as db:
        job = await db.get(SearchJob, jid)
        if job is None or job.status not in (JobStatus.queued, JobStatus.running):
            return
        job.status = JobStatus.running
        job.waiting_until = None
        job.waiting_reason = None
        job.heartbeat_at = _now()
        await db.commit()
        spec = Spec.from_filters(job.filters, job.mode, job.pattern)
        stream = resume(job.seed, spec, job.cursor)
        category = spec.category
        lots = set(spec.lots)
        first = lots | set(spec.warm)  # listed lots and stock names keep their order and go first
        flow = f'search:{job.id}'
        weight = await _search_weight(db, job.user_id)
        model = await _model(db, redis)
        await db.commit()  # never hold a DB connection while waiting for accounts
        consecutive_errors = 0
        max_cursor = job.max_checks * 40
        hold_ttl = max(1, s.search_hold_hours) * 3600

        exhausted = False
        while not exhausted:
            await db.refresh(job)
            if job.status != JobStatus.running:
                return  # cancelled by the user
            if job.found >= job.target or job.checked >= job.max_checks or job.cursor >= max_cursor:
                break

            # The next block of the deterministic stream. Bits of done_mask mark the names of this block
            # already handled, so a pause resumes exactly where it stopped, without checking anything twice.
            block: list[str] = []
            while len(block) < BLOCK and job.cursor + len(block) < max_cursor:
                u = next(stream, None)
                if u is None:
                    exhausted = True  # search space exhausted
                    break
                block.append(u)
            if not block:
                break
            mask = job.done_mask or 0
            pending = [(i, u) for i, u in enumerate(block) if not (mask >> i) & 1]

            # Free skips: names the shared base knows as taken, and names another user just found free.
            names = [u for _, u in pending]
            known = {
                r.username: r
                for r in (
                    await db.execute(
                        select(UsernameState.username, UsernameState.last_status, UsernameState.checked_at).where(UsernameState.username.in_(names))
                    )
                ).all()
            } if names else {}
            held = await _held_by_others(redis, names, job.user_id)
            todo: list[tuple[int, str]] = []
            for i, u in pending:
                k = known.get(u)
                if k is not None and k.last_status in SKIP_KNOWN and k.checked_at > _now() - SKIP_KNOWN_FOR:
                    mask |= 1 << i
                    metrics.bump('skip_known')
                elif u in held:
                    mask |= 1 << i
                    metrics.bump('skip_held')
                else:
                    todo.append((i, u))
            # Smart ranking: listed Fragment lots first (in their order), then the names most likely
            # to be free (and rarer-looking) first. Order only: every name is still really checked.
            todo.sort(key=lambda t: (0, t[0]) if t[1] in first else (1, -learning.rank_key(model, t[1]) if model else 0.0, t[0]))
            job.done_mask = mask
            job.heartbeat_at = _now()
            await db.commit()

            for k in range(0, len(todo), max(1, s.search_parallel)):
                await db.refresh(job)
                if job.status != JobStatus.running:
                    return
                room = job.max_checks - job.checked
                if job.found >= job.target or room <= 0:
                    break
                chunk = todo[k : k + min(max(1, s.search_parallel), room)]
                await db.commit()
                # Checked in parallel through the pool's fair queue: this search is one flow among all.
                outs = await asyncio.gather(
                    *(
                        S.checker.check(
                            u,
                            PRIORITY_SEARCH,
                            with_fragment=False,
                            max_wait=45,
                            prefilter=True,
                            flow=flow,
                            weight=weight,
                            fragment_first=u in lots,
                        )
                        for _, u in chunk
                    ),
                    return_exceptions=True,
                )
                unavailable: CheckerUnavailable | None = None
                for (i, u), out in zip(chunk, outs, strict=True):
                    if isinstance(out, CheckerUnavailable):
                        # not checked: its bit stays clear and it is checked after the pause
                        unavailable = unavailable or out
                        continue
                    if isinstance(out, BaseException):
                        raise out
                    mask |= 1 << i
                    consecutive_errors = consecutive_errors + 1 if out.status == 'error' else 0
                    chk = await records.record(db, out)
                    job.checked += 1
                    job.heartbeat_at = _now()
                    if out.status != 'error':
                        job.last_progress_at = _now()
                        await learning.record_arm(redis, arm_of(u, spec), out.status == 'free')
                    if is_found(out.status, category) and job.found < job.target:
                        db.add(SearchResult(job_id=job.id, position=job.found, username=u, check_id=chk.id))
                        job.found += 1
                        metrics.bump('found')
                        if u in spec.warm:
                            metrics.bump('stock_used')
                        try:
                            await redis.set(HOLD_KEY.format(u), job.user_id, nx=True, ex=hold_ttl)
                        except Exception:  # noqa: BLE001 — the hold is a courtesy
                            pass
                    try:
                        key = f'job:{job.id}:recent'
                        await redis.lpush(key, json.dumps([u, out.status]))
                        await redis.ltrim(key, 0, RECENT_KEEP - 1)
                        await redis.expire(key, 3600)
                    except Exception:  # noqa: BLE001 — cosmetic only
                        pass
                job.done_mask = mask
                await db.commit()
                await redis.expire(lock_key, 120)

                if unavailable is not None:
                    # FloodWait on every session or no sessions: pause; maintenance resumes at waiting_until.
                    job.waiting_until = unavailable.available_at or (_now() + timedelta(minutes=5))
                    job.waiting_reason = 'flood' if unavailable.available_at else 'no_sessions'
                    job.heartbeat_at = _now()
                    if _now() - (job.last_progress_at or job.created_at) > timedelta(hours=s.search_fail_after_hours):
                        await _fail_and_refund(db, job, 'Checker unavailable for too long; request refunded')
                    await db.commit()
                    return
                if consecutive_errors >= 10:
                    job.waiting_until = _now() + timedelta(minutes=5)
                    job.waiting_reason = 'errors'
                    job.heartbeat_at = _now()
                    await db.commit()
                    return

            if mask == (1 << len(block)) - 1:
                job.cursor += len(block)
                job.done_mask = 0
                job.heartbeat_at = _now()
                await db.commit()
            else:
                break  # target or depth reached in the middle of the block

        await db.refresh(job)
        if job.status == JobStatus.running:
            job.status = JobStatus.done
            job.finished_at = _now()
            job.waiting_until = None
            ran_out = job.found < job.target and job.checked < job.max_checks and (exhausted or job.cursor >= max_cursor)
            if ran_out:
                job.error = 'exhausted'  # the filters hold no more names: not a failure, shown as a note
                back = await _refund_unused(db, job)
            else:
                back = await _refund_empty(db, job) if job.found == 0 else 0
            await db.commit()
            if back:
                user = await db.get(User, job.user_id)
                if user is not None and user.can_notify and not user.is_blocked:
                    tr = notifier.tr(user.language)
                    text = (
                        tr['search_exhausted'].format(checked=job.checked, max=job.max_checks, found=job.found, n=back, balance=user.balance)
                        if ran_out
                        else tr['search_empty'].format(n=back, balance=user.balance)
                    )
                    await notifier.send(user.id, text, user.language)


# ---------------------------------------------------------------- free-name stock
class _Stock:
    size: int = 0
    size_at: float = 0.0


async def warm_once() -> int:
    """Checks a few likely names with budget nobody else wants. Returns how many were checked."""
    s = get_settings()
    if s.warm_target <= 0 or not S.pool.has_spare():
        return 0
    redis = S.checker.redis or await get_redis()
    async with sessionmaker()() as db:
        if time.monotonic() - _Stock.size_at > 60:
            _Stock.size, _Stock.size_at = await stock.size(db), time.monotonic()
        if _Stock.size >= s.warm_target:
            return 0
        spec = await stock.demand_spec(db)
        names: list[str] = []
        for u in candidates(random.SystemRandom().randrange(1, 2**62), spec):
            names.append(u)
            if len(names) >= BLOCK:
                break
        known = set(
            (
                await db.execute(
                    select(UsernameState.username).where(UsernameState.username.in_(names), UsernameState.checked_at > _now() - SKIP_KNOWN_FOR)
                )
            ).scalars()
        ) if names else set()
        model = await _model(db, redis)
    held = await _held_by_others(redis, names, 0)  # user 0: every hold counts
    todo = [u for u in names if u not in known and u not in held]
    todo.sort(key=lambda u: -learning.rank_key(model, u) if model else 0.0)
    done = 0
    for u in todo[:6]:
        try:
            out = await S.checker.check(u, PRIORITY_WARM, with_fragment=False, max_wait=2, prefilter=True, flow='warm')
        except CheckerUnavailable:
            break  # the spare budget is gone: back to waiting
        async with sessionmaker()() as db:
            await records.record(db, out)
            await db.commit()
        done += 1
        metrics.bump('warm_checks')
        if out.status == 'free':
            metrics.bump('warm_free')
            _Stock.size += 1
        await asyncio.sleep(0.3)  # gentle on the public t.me pages the pre-filter reads
    return done


async def warm_loop():
    while True:
        try:
            n = await warm_once()
            await asyncio.sleep(1 if n else 30)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception('free-name stock iteration failed')
            await asyncio.sleep(60)


# ---------------------------------------------------------------- monitoring
def _price(out_fragment: dict | None) -> Decimal | None:
    p = (out_fragment or {}).get('price_ton')
    try:
        return Decimal(p) if p is not None else None
    except Exception:  # noqa: BLE001
        return None


async def monitor_once(limit: int = 200) -> int:
    s = get_settings()
    async with sessionmaker()() as db:
        due = (
            (
                await db.execute(
                    select(Monitor.username).where(Monitor.active.is_(True), Monitor.next_check_at <= _now()).group_by(Monitor.username).order_by(sa_func.min(Monitor.next_check_at)).limit(limit)
                )
            )
            .scalars()
            .all()
        )
    if not due:
        return 0
    async with sessionmaker()() as db:
        last = dict((await db.execute(select(UsernameState.username, UsernameState.last_status).where(UsernameState.username.in_(due)))).all())
    redis = S.checker.redis
    sem = asyncio.Semaphore(4)
    stop = asyncio.Event()

    async def one(username: str):
        if stop.is_set():
            return
        async with sem:
            if stop.is_set():
                return
            out = await _monitor_tme(username, last.get(username), redis)
            if out is None:
                try:
                    out = await S.checker.check(username, PRIORITY_MONITOR, with_fragment=True, max_wait=60, flow='monitor', weight=MONITOR_WEIGHT)
                except CheckerUnavailable:
                    stop.set()
                    return
                if redis is not None and out.status != 'error' and out.source in ('mtproto', 'fragment'):
                    await redis.set(MON_CONFIRMED.format(username), 1, ex=MON_CONFIRM_EVERY)
            await _apply_monitor_result(username, out, s.monitor_interval)

    await asyncio.gather(*(one(u) for u in due))
    return len(due)


MONITOR_WEIGHT = 2.0  # all monitoring together weighs as much as two searches in the fair queue
MON_CONFIRMED = 'mon:mt:{}'  # set while an account confirmed the name recently
MON_CONFIRM_EVERY = 6 * 3600  # an account re-confirms a name t.me keeps showing as taken this often


async def _monitor_tme(username: str, last_status, redis):
    """A name known as taken, confirmed by an account in the last 6 hours, whose public t.me page
    still shows a profile, is still taken: no account call. Anything else (page without a profile,
    Fragment names, no confirmation yet, t.me unavailable) goes to the full check."""
    tme = S.checker.tme
    if tme is None or redis is None or last_status != UStatus.taken:
        return None
    try:
        if not await redis.exists(MON_CONFIRMED.format(username)):
            return None
        if await tme.taken(username):
            metrics.bump('src_tme')
            return Outcome(username, 'taken', 'tme')
    except Exception:  # noqa: BLE001 — fall back to the account
        log.debug('t.me monitor shortcut failed for %s', username, exc_info=True)
    return None


async def _apply_monitor_result(username: str, out, interval: int):
    notify: list[tuple[int, str, str]] = []
    async with sessionmaker()() as db:
        if out.status == 'error':
            await db.execute(update(Monitor).where(Monitor.username == username, Monitor.active.is_(True)).values(next_check_at=_now() + timedelta(seconds=60)))
            await records.record(db, out)
            await db.commit()
            return
        await records.record(db, out)
        new_status = UStatus(out.status)
        new_price = _price(out.fragment)
        rows = (await db.execute(select(Monitor, User).join(User, User.id == Monitor.user_id).where(Monitor.username == username, Monitor.active.is_(True)).with_for_update(of=Monitor))).all()
        for m, user in rows:
            old_status, old_price = m.last_status, m.last_price_ton
            status_to_store = new_status
            # "Fragment: no data" is not a real change — keep the last confirmed status
            if new_status == UStatus.fragment_unknown and old_status in (
                UStatus.fragment_available,
                UStatus.fragment_sold,
            ):
                status_to_store = old_status
            changed = old_status is not None and status_to_store != old_status
            price_changed = not changed and status_to_store == UStatus.fragment_available and old_price is not None and new_price is not None and new_price != old_price
            m.last_status = status_to_store
            m.last_price_ton = new_price if new_price is not None else (old_price if status_to_store == old_status else None)
            m.last_checked_at = _now()
            m.next_check_at = _now() + timedelta(seconds=interval)
            if changed or price_changed:
                ev = MonitorEvent(
                    monitor_id=m.id,
                    old_status=old_status.value if old_status else None,
                    new_status=status_to_store.value,
                )
                db.add(ev)
                tr = notifier.tr(user.language)
                if changed:
                    text = tr['change'].format(
                        u=username,
                        old=tr['status'].get(old_status.value if old_status else None, ''),
                        new=tr['status'].get(status_to_store.value, status_to_store.value),
                    )
                else:
                    text = tr['price'].format(
                        u=username,
                        old=f'{old_price:,.0f}'.replace(',', ' '),
                        new=f'{new_price:,.0f}'.replace(',', ' '),
                    )
                good = changed and status_to_store in (
                    UStatus.free,
                    UStatus.fragment_available,
                )
                if user.can_notify and not user.is_blocked:
                    notify.append((user.id, user.language, text, good))
        await db.commit()
    images: dict[str, bytes | None] = {}
    for uid, lang, text, good in notify:
        photo = None
        if good:
            if lang not in images:
                images[lang] = await _card_png(username, uid, lang)
            photo = images[lang]
        await notifier.send(
            uid,
            text,
            lang,
            f'u_{username}',
            effect='party' if good else None,
            photo=photo,
        )


async def _card_png(username: str, user_id: int, lang: str) -> bytes | None:
    """The same share card as in the app, attached to 'username is available' notifications."""
    try:
        from app.services import card_image

        async with sessionmaker()() as db:
            card = await records.card(db, user_id, username)
        rel = await asyncio.to_thread(card_image.render, card, lang)
        return (Path(get_settings().media_dir) / rel).read_bytes()
    except Exception:  # noqa: BLE001 — the text notification is what matters
        log.exception('card image for %s failed', username)
        return None


async def monitor_loop():
    while True:
        try:
            n = await monitor_once()
            await asyncio.sleep(2 if n else 15)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception('monitor loop iteration failed')
            await asyncio.sleep(15)


# ---------------------------------------------------------------- check-log retention
PRUNE_BATCH = 5000
PRUNE_EVERY = 3600  # seconds

# Old rows of the check log, except the ones still in use: the last check of every username
# (its known status, which search uses to skip taken names) and the checks behind search results
# (a user's search history). Both point at checks with ON DELETE CASCADE, so deleting those rows
# would silently delete the status and the results too.
_PRUNE_SQL = text(
    '''
    DELETE FROM checks WHERE id IN (
        SELECT c.id FROM checks c
        WHERE c.checked_at < :cutoff
          AND NOT EXISTS (SELECT 1 FROM usernames u WHERE u.last_check_id = c.id)
          AND NOT EXISTS (SELECT 1 FROM search_results r WHERE r.check_id = c.id)
        LIMIT :n
    )
    '''
)


async def prune_checks(days: int, max_batches: int = 20) -> int:
    """Deletes checks older than `days`, in small batches so the table is never locked for long."""
    if days <= 0:
        return 0
    cutoff = _now() - timedelta(days=days)
    total = 0
    for _ in range(max_batches):
        async with sessionmaker()() as db:
            res = await db.execute(_PRUNE_SQL, {'cutoff': cutoff, 'n': PRUNE_BATCH})
            await db.commit()
        total += res.rowcount or 0
        if (res.rowcount or 0) < PRUNE_BATCH:
            break
    return total


# ---------------------------------------------------------------- maintenance
async def maintenance_once():
    s = get_settings()
    if time.monotonic() >= S.next_prune:
        S.next_prune = time.monotonic() + PRUNE_EVERY
        try:
            n = await prune_checks(s.checks_retention_days)
            if n:
                log.info('check log: removed %d checks older than %d days', n, s.checks_retention_days)
        except Exception:  # noqa: BLE001 — cleanup must never stop the maintenance loop
            log.exception('check log cleanup failed')
    if s.fragment_index_minutes > 0 and time.monotonic() >= S.next_lots:
        S.next_lots = time.monotonic() + s.fragment_index_minutes * 60
        try:
            n = await lot_index.refresh(S.fragment)
            log.info('fragment lot index: %d lots seen', n)
        except Exception:  # noqa: BLE001 — the index is a hint; searches work without it
            log.exception('fragment lot index refresh failed')
    await S.pool.reload()
    redis = await get_redis()
    try:
        S.probe = await probe.tick(S.pool, redis)
    except Exception:  # noqa: BLE001 — the probe is an experiment; checking goes on without it
        log.exception('limit probe failed')
    await metrics.flush(redis)
    live = S.pool.live()
    hour = metrics.summary(await metrics.window(redis, 60), 60)
    await redis.set(
        'checker:stats',
        json.dumps(
            {
                'ts': time.time(),
                'capacity_per_hour': S.pool.capacity_per_hour(),
                'live_sessions': len(live),
                'queue': S.pool.queue(),
                'probe': S.probe,
                'stock': _Stock.size,
                'sessions': S.pool.snapshot(),
                'hour': hour,
                # share of a search's names that needed an account in the last hour (for the ETA)
                'mtproto_share': round(hour['src_mtproto'] / hour['names'], 3) if hour['names'] >= 50 else None,
            }
        ),
        ex=300,
    )
    t = _now()
    async with sessionmaker()() as db:
        jobs = (
            (
                await db.execute(
                    select(SearchJob).where(
                        SearchJob.status.in_([JobStatus.queued, JobStatus.running]),
                        or_(
                            and_(
                                SearchJob.waiting_until.is_(None),
                                or_(
                                    SearchJob.heartbeat_at.is_(None),
                                    SearchJob.heartbeat_at < t - timedelta(minutes=2),
                                ),
                                SearchJob.created_at < t - timedelta(seconds=20),
                            ),
                            SearchJob.waiting_until <= t,
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        for job in jobs:
            if t - (job.last_progress_at or job.created_at) > timedelta(hours=s.search_fail_after_hours):
                await _fail_and_refund(db, job, 'Checker unavailable for too long; request refunded')
                continue
            if await redis.exists(f'searchlock:{job.id}'):
                continue
            await redis.enqueue_job(
                'run_search',
                str(job.id),
                _queue_name=QUEUE_SLOW,
                _job_id=f'search:{job.id}:{uuid.uuid4().hex[:6]}',
            )
        await db.commit()


async def maintenance_loop():
    while True:
        try:
            await maintenance_once()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception('maintenance failed')
        await asyncio.sleep(30)


# ---------------------------------------------------------------- entrypoint
async def main():
    logging.basicConfig(
        level=os.getenv('LOG_LEVEL', 'INFO'),
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )
    s = get_settings()
    if not s.tg_api_id or not s.tg_api_hash:
        raise SystemExit('TG_API_ID / TG_API_HASH are required for the checker (my.telegram.org)')
    from app.bot.instance import resolve_bot_username

    await resolve_bot_username()
    redis = await get_redis()
    S.pool = SessionPool()
    await S.pool.reload(force=True)
    if not S.pool.live():
        log.warning('No live MTProto sessions. Add one: python -m app.cli add-session')
    S.fragment = FragmentClient(redis)
    S.tme = TmeClient()
    S.checker = Checker(S.pool, S.fragment, redis, S.tme)

    fast = Worker(
        functions=[func(manual_check, name='manual_check', timeout=90, keep_result=120)],
        queue_name=QUEUE_FAST,
        redis_settings=redis_settings(),
        max_jobs=20,
        handle_signals=False,
        keep_result=120,
    )
    slow = Worker(
        functions=[func(run_search, name='run_search', timeout=6 * 3600, max_tries=1)],
        queue_name=QUEUE_SLOW,
        redis_settings=redis_settings(),
        max_jobs=500,  # a waiting search holds no DB connection and no account: it is just a waiter in the fair queue
        handle_signals=False,
        keep_result=60,
    )
    tasks = [
        asyncio.create_task(fast.async_run()),
        asyncio.create_task(slow.async_run()),
        asyncio.create_task(monitor_loop()),
        asyncio.create_task(maintenance_loop()),
        asyncio.create_task(warm_loop()),
    ]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    log.info('checker started with %d live session(s)', len(S.pool.live()))
    await stop.wait()
    log.info('shutting down…')
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await fast.close()
    await slow.close()
    await S.fragment.close()
    await S.tme.close()
    await S.pool.close()


if __name__ == '__main__':
    asyncio.run(main())
