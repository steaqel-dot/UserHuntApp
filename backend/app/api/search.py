from __future__ import annotations

import asyncio
import json
import logging
import random
import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import idem_key, job_dict, now, page, page_params
from app.auth.deps import active_user
from app.config import get_settings
from app.db.models import Check, JobStatus, LedgerReason, SearchJob, SearchResult, User
from app.db.session import get_db
from app.errors import AppError
from app.redis import QUEUE_SLOW, get_redis
from app.services import billing, learning, lot_index, records, settings_store, stock, themes
from app.services.fragment import FragmentClient
from app.services.generator import Spec, capacity, spec_problem

log = logging.getLogger(__name__)
router = APIRouter()

_part = Field(default='', max_length=16, pattern=r'^[a-z0-9_]*$')


class Filters(BaseModel):
    length_min: int = Field(ge=4, le=32)
    length_max: int = Field(ge=4, le=32)
    chars: Literal['letters', 'digits', 'mixed'] = 'letters'
    allow_underscore: bool = False
    starts_with: str = _part
    ends_with: str = _part
    contains: str = _part
    category: Literal['regular', 'collectible', 'all'] = 'regular'


class CreateSearch(BaseModel):
    mode: Literal['auto', 'generator']
    filters: Filters
    pattern: Literal['word', 'pronounceable', 'repeat', 'word_number', 'short', 'theme'] | None = None
    theme: str = Field(default='', max_length=40)  # «by meaning»: what the names should be about
    target: int = Field(default=5, ge=1, le=20)
    depth: int = Field(default=0, ge=0, le=100000)  # names to check at most; 0 = the cheapest tier


@router.get('/themes')
async def theme_words(q: str = '', u: User = Depends(active_user)):
    """Preview for the «by meaning» generator: which words a theme turns into."""
    key, words = themes.related(q[:40])
    return {'theme': key, 'words': words}


async def enqueue_search(job_id: uuid.UUID):
    r = await get_redis()
    await r.enqueue_job('run_search', str(job_id), _queue_name=QUEUE_SLOW, _job_id=f'search:{job_id}:{uuid.uuid4().hex[:6]}')


@router.post('/search/theme/unlock')
async def unlock_theme(u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    """Unlocks the «by meaning» generator for good, paid once from the balance. One ledger key per
    user, so a retry or a double tap never charges twice."""
    if not u.theme_unlocked:
        price = await settings_store.get(db, 'theme_price')
        await billing.apply(db, u.id, -int(price), LedgerReason.premium, f'theme_unlock:{u.id}', 'premium', 'theme')
        u.theme_unlocked = True
        await db.commit()
        await db.refresh(u)
    return {'theme_unlocked': True, 'balance': u.balance}


@router.post('/search')
async def create_search(body: CreateSearch, key: str = Depends(idem_key), u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    jkey = f'{u.id}:{key}'
    existing = (await db.execute(select(SearchJob).where(SearchJob.idempotency_key == jkey))).scalar_one_or_none()
    if existing is not None:
        return job_dict(existing)

    filters = body.filters.model_dump()
    filters['gen'] = 2  # generator v2 (more words, names, syllables); older jobs keep their own version
    if body.mode == 'generator' and body.pattern == 'theme':
        if not u.theme_unlocked:
            raise AppError('THEME_LOCKED', 'The «by meaning» generator is a premium mode: unlock it first', status=403)
        _, words = themes.related(body.theme)
        if not words:
            raise AppError('THEME_EMPTY', 'Nothing to build names from: type a word or a theme', status=422)
        filters.update(theme=body.theme.strip(), words=words)
    spec = Spec.from_filters(filters, body.mode, body.pattern)
    problem = spec_problem(spec)
    if problem:
        raise AppError('VALIDATION', problem, status=422)

    active = (
        await db.execute(
            select(SearchJob.id).where(SearchJob.user_id == u.id, SearchJob.status.in_([JobStatus.queued, JobStatus.running])).limit(1)
        )
    ).scalar_one_or_none()
    if active is not None:
        raise AppError('ACTIVE_SEARCH_EXISTS', 'You already have a running search', status=409, details={'job_id': str(active)})

    conf = await settings_store.get_all(db)
    tiers = settings_store.search_tiers(conf)
    depth = body.depth or tiers[0]['depth']
    price = settings_store.search_price(conf, depth)
    if price is None:
        raise AppError('VALIDATION', 'Unknown search depth', status=422, details={'depths': [t['depth'] for t in tiers]})
    # Fragment names: lots that can be bought now (from the lot index) are frozen into the job and
    # checked first, on Fragment only
    if filters['category'] != 'regular':
        lots = await _index_lots(db, spec, filters, depth)
        if lots:
            filters['lots'] = lots
            spec = Spec.from_filters(filters, body.mode, body.pattern)
    # the free-name stock: names found free in idle time that match these filters are re-checked first
    if filters['category'] != 'collectible' and get_settings().warm_target > 0:
        try:
            warm = await stock.take(db, await get_redis(), spec, u.id, min(depth, body.target * 3))
        except Exception:  # noqa: BLE001 — the stock only speeds things up
            log.exception('free-name stock unavailable')
            warm = []
        if warm:
            filters['warm'] = warm
            spec = Spec.from_filters(filters, body.mode, body.pattern)
    # lengths and shapes that turned out free more often in past checks are drawn more often
    learned = await learning.bias(db, await get_redis(), filters, body.mode, body.pattern)
    if learned:
        filters['bias'] = learned
        spec = Spec.from_filters(filters, body.mode, body.pattern)
    seed = random.SystemRandom().randrange(1, 2**62)
    # Narrow filters can hold fewer names than the chosen depth: say so before charging for checks
    # that could never happen. The cheapest tier is always allowed; what is left unchecked is refunded.
    room = await asyncio.to_thread(capacity, seed, spec, depth)
    smallest = min(t['depth'] for t in tiers)
    if room < depth and depth > smallest:
        fit = [t['depth'] for t in tiers if t['depth'] <= room]
        raise AppError(
            'SEARCH_SPACE_SMALL',
            f'Only about {room} names fit these filters',
            status=422,
            details={'available': room, 'depth': max(fit) if fit else smallest},
        )
    job = SearchJob(
        id=uuid.uuid4(),
        user_id=u.id,
        mode=body.mode,
        pattern=body.pattern if body.mode == 'generator' else None,
        filters=filters,
        seed=seed,
        status=JobStatus.queued,
        target=body.target,
        max_checks=depth,
        idempotency_key=jkey,
        last_progress_at=now(),
    )
    db.add(job)
    await db.flush()
    # charge exactly once, in the same transaction as the job (docs §2.5)
    await billing.apply(db, u.id, -price, LedgerReason.search, f'search:{job.id}', 'search', str(job.id))
    await db.commit()
    try:
        await enqueue_search(job.id)
    except Exception:  # noqa: BLE001 — the checker's maintenance loop picks up queued jobs anyway
        log.exception('enqueue of search %s failed; will be picked up by maintenance', job.id)
    return job_dict(job)


async def _index_lots(db: AsyncSession, spec: Spec, filters: dict, depth: int) -> list[str]:
    s = get_settings()
    if s.fragment_index_minutes <= 0:
        return []
    query = filters.get('starts_with') or filters.get('contains') or filters.get('ends_with') or ''
    if len(query) >= 2:
        # Fragment's own search for this text, once, so narrow filters find their lots too
        client = FragmentClient()
        try:
            await asyncio.wait_for(lot_index.refresh(client, query), timeout=12)
        except Exception:  # noqa: BLE001 — the index is a hint; the search works without it
            log.warning('fragment query %r for a new search failed', query, exc_info=True)
        finally:
            await client.close()
    try:
        return await lot_index.lots_for(db, spec, min(depth, 1000))
    except Exception:  # noqa: BLE001
        log.exception('fragment lot index unavailable')
        return []


async def _eta(job: SearchJob) -> int | None:
    """Upper estimate of the seconds left until the paid depth is checked: names left × the share
    that needs an account, at this search's fair share of the accounts' current pace."""
    if job.status not in (JobStatus.queued, JobStatus.running) or (job.waiting_until and job.waiting_until > now()):
        return None
    try:
        st = json.loads(await (await get_redis()).get('checker:stats') or '{}')
    except Exception:  # noqa: BLE001
        return None
    per_hour = st.get('capacity_per_hour') or 0
    if not per_hour:
        return None
    share = st.get('mtproto_share') or 0.5
    flows = max(1, (st.get('queue') or {}).get('search_flows', 0))
    left = max(0, job.max_checks - job.checked)
    return int(left * share / (per_hour / flows) * 3600)


PREVIEW_N = 3


@router.get('/search')
async def list_searches(limit: int = 20, cursor: str | None = None, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    limit, offset = page_params(limit, cursor)
    rows = (
        await db.execute(
            select(SearchJob).where(SearchJob.user_id == u.id).order_by(SearchJob.created_at.desc()).offset(offset).limit(limit + 1)
        )
    ).scalars().all()
    shown = rows[:limit]
    # first few found names per search, for the list's preview chips
    preview: dict[uuid.UUID, list[str]] = {}
    if shown:
        found = await db.execute(
            select(SearchResult.job_id, SearchResult.username)
            .where(SearchResult.job_id.in_([j.id for j in shown]), SearchResult.position < PREVIEW_N)
            .order_by(SearchResult.job_id, SearchResult.position)
        )
        for jid, name in found.all():
            preview.setdefault(jid, []).append(name)
    return page([job_dict(j, preview=preview.get(j.id)) for j in shown], limit, offset, len(rows) > limit)


async def _own_job(db: AsyncSession, job_id: str, user_id: int) -> SearchJob:
    try:
        jid = uuid.UUID(job_id)
    except ValueError as e:
        raise AppError('NOT_FOUND', 'Search not found', status=404) from e
    job = await db.get(SearchJob, jid)
    if job is None or job.user_id != user_id:
        raise AppError('NOT_FOUND', 'Search not found', status=404)
    return job


@router.get('/search/{job_id}')
async def get_search(job_id: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    job = await _own_job(db, job_id, u.id)
    rows = (
        await db.execute(
            select(SearchResult, Check).join(Check, Check.id == SearchResult.check_id).where(SearchResult.job_id == job.id).order_by(SearchResult.position)
        )
    ).all()
    names = [r.SearchResult.username for r in rows]
    checks = {r.SearchResult.username: r.Check for r in rows}
    recent = []
    if job.status in (JobStatus.queued, JobStatus.running):
        try:
            raw = await (await get_redis()).lrange(f'job:{job.id}:recent', 0, -1)
            recent = [{'username': n, 'status': s} for n, s in (json.loads(x) for x in raw)]
        except Exception:  # noqa: BLE001 — the scanner is cosmetic
            recent = []
    return {**job_dict(job, await records.cards(db, u.id, names, checks), recent), 'eta_seconds': await _eta(job)}


@router.post('/search/{job_id}/stop')
async def stop_search(job_id: str, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    job = await _own_job(db, job_id, u.id)
    await db.refresh(job, with_for_update=True)
    if job.status in (JobStatus.queued, JobStatus.running):
        job.status = JobStatus.cancelled
        job.finished_at = now()
        job.waiting_until = None
    await db.commit()
    return await get_search(job_id, u, db)
