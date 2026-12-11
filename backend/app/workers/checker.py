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
from app.services import billing, notifier, records
from app.services.checker import Checker, CheckerUnavailable
from app.services.fragment import FragmentClient
from app.services.generator import Spec, resume
from app.services.session_pool import (
    PRIORITY_MANUAL,
    PRIORITY_MONITOR,
    PRIORITY_SEARCH,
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
        consecutive_errors = 0
        max_cursor = job.max_checks * 40

        exhausted = False
        while not exhausted:
            await db.refresh(job)
            if job.status != JobStatus.running:
                return  # cancelled by the user
            if job.found >= job.target or job.checked >= job.max_checks or job.cursor >= max_cursor:
                break

            # Take the next batch of names that really need a check; recently seen taken names are skipped free.
            # Every name keeps its stream position so a pause resumes exactly at the first unchecked one.
            batch: list[tuple[str, int]] = []
            pos = job.cursor
            want = min(s.search_parallel, job.max_checks - job.checked)
            while len(batch) < want and pos < max_cursor:
                u = next(stream, None)
                if u is None:
                    exhausted = True  # search space exhausted
                    break
                pos += 1
                known = await db.get(UsernameState, u)
                if known and known.last_status in SKIP_KNOWN and known.checked_at > _now() - SKIP_KNOWN_FOR:
                    continue  # skip without spending a Telegram call
                batch.append((u, pos - 1))
            if not batch:
                job.cursor = pos
                job.heartbeat_at = _now()
                await db.commit()
                if pos >= max_cursor:
                    break
                continue

            # Check the batch in parallel: the pool spreads the calls over all live accounts.
            outs = await asyncio.gather(
                *(
                    S.checker.check(
                        u,
                        PRIORITY_SEARCH,
                        with_fragment=False,
                        max_wait=45,
                        prefilter=True,
                    )
                    for u, _ in batch
                ),
                return_exceptions=True,
            )
            unavailable: CheckerUnavailable | None = None
            job.cursor = pos
            for (u, at), out in zip(batch, outs, strict=True):
                if isinstance(out, CheckerUnavailable):
                    # stop here: this name and the rest of the batch are checked again after the pause
                    unavailable = out
                    job.cursor = at
                    break
                if isinstance(out, BaseException):
                    raise out
                consecutive_errors = consecutive_errors + 1 if out.status == 'error' else 0
                chk = await records.record(db, out)
                job.checked += 1
                job.heartbeat_at = _now()
                if out.status != 'error':
                    job.last_progress_at = _now()
                if is_found(out.status, category) and job.found < job.target:
                    db.add(
                        SearchResult(
                            job_id=job.id,
                            position=job.found,
                            username=u,
                            check_id=chk.id,
                        )
                    )
                    job.found += 1
                try:
                    key = f'job:{job.id}:recent'
                    await redis.lpush(key, json.dumps([u, out.status]))
                    await redis.ltrim(key, 0, RECENT_KEEP - 1)
                    await redis.expire(key, 3600)
                except Exception:  # noqa: BLE001 — cosmetic only
                    pass
            await db.commit()
            await redis.expire(lock_key, 120)

            if unavailable is not None:
                # FloodWait on every session or no sessions: pause; maintenance resumes at waiting_until.
                # Names of this batch that were not checked are picked up again on resume (cursor not advanced).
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
    sem = asyncio.Semaphore(4)
    stop = asyncio.Event()

    async def one(username: str):
        if stop.is_set():
            return
        async with sem:
            if stop.is_set():
                return
            try:
                out = await S.checker.check(username, PRIORITY_MONITOR, with_fragment=True, max_wait=60)
            except CheckerUnavailable:
                stop.set()
                return
            await _apply_monitor_result(username, out, s.monitor_interval)

    await asyncio.gather(*(one(u) for u in due))
    return len(due)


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
    await S.pool.reload()
    redis = await get_redis()
    live = S.pool.live()
    await redis.set(
        'checker:stats',
        json.dumps(
            {
                'ts': time.time(),
                'capacity_per_hour': S.pool.capacity_per_hour(),
                'live_sessions': len(live),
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
        max_jobs=50,
        handle_signals=False,
        keep_result=60,
    )
    tasks = [
        asyncio.create_task(fast.async_run()),
        asyncio.create_task(slow.async_run()),
        asyncio.create_task(monitor_loop()),
        asyncio.create_task(maintenance_loop()),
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
