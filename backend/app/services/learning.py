"""Search learns from its own history (Search Engine 2.0: historical intelligence, pattern mining,
adaptive discovery, smart ranking).

Every check leaves the name's last known status in `usernames`, shared by all users. From the
recent ones we learn:

* how often names of each length are free -> new searches draw lengths that pay off more often,
  inside the user's filters (every allowed length keeps a fair share, so short names are still tried);
* a small naive Bayes model over letters, letter pairs, length and shape -> the checker ranks the
  names of each block by their chance to be free (and their rarity) and checks the best ones first;
* which generation strategy finds more (pronounceable, random letters, mutations of names that were
  free recently) -> Thompson sampling picks strategy weights for each new search, with a floor so
  every strategy keeps being explored.

The model only orders and shapes candidates; it never decides a status: every name a user sees
was really checked. The weights are stored with the job, so a paused job resumes on exactly the
same stream.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
from datetime import UTC, datetime, timedelta
from itertools import pairwise

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import UsernameState, UStatus
from app.services import validation
from app.services.rarescore import rare_score
from app.services.words import all_words

log = logging.getLogger(__name__)

CACHE_KEY = 'search:learning:v2'
CACHE_TTL = 3600  # seconds
ARM_KEY = 'search:arm:{}'  # outcomes of names made by mutation / brand-like endings: hash {n, f}
COUNTED_ARMS = ('mut', 'brand')
WINDOW = timedelta(days=90)
SAMPLE = 50_000  # most recent names looked at
MIN_BUCKET = 100  # checks a length or a shape needs before it counts
MIN_FEATURE = 20  # a model feature needs this many names behind it
MIN_MODEL = 200  # names the model needs before it ranks anything
FAIR_SHARE = 0.25  # part of the draws spread evenly over all allowed lengths
EXPLORE = 0.2  # part of the draws spread evenly over all strategies
SEEDS = 50  # recently free names a search may mutate
SEED_WINDOW = timedelta(days=7)
VOWELS = set('aeiou')
_LETTERS = re.compile(r'^[a-z]+$')
_rng = random.SystemRandom()


def is_pronounceable(u: str) -> bool:
    return len(u) > 1 and all((a in VOWELS) != (b in VOWELS) for a, b in pairwise(u))


def features(u: str) -> set[str]:
    """What the model looks at: length, first/last letter, letter pairs, shape, word, digits, underscore."""
    out = {f'L{len(u)}', f'^{u[0]}', f'${u[-1]}'}
    out.update(f'b{a}{b}' for a, b in pairwise(u))
    if _LETTERS.match(u):
        out.add('pron' if is_pronounceable(u) else 'rand')
        if u in all_words():
            out.add('word')
    if any(c.isdigit() for c in u):
        out.add('dig')
    if '_' in u:
        out.add('us')
    return out


def compute(rows: list[tuple[str, bool]]) -> dict:
    """rows: (username, is_free). Returns counts as [free, total] per bucket, plus the model."""
    out: dict = {'len_letters': {}, 'len_all': {}, 'shape': {'pron': [0, 0], 'rand': [0, 0]}}
    nb: dict[str, list[int]] = {}
    n_free = n_taken = 0
    for u, free in rows:
        f = 1 if free else 0
        n = str(len(u))
        a = out['len_all'].setdefault(n, [0, 0])
        a[0] += f
        a[1] += 1
        if _LETTERS.match(u):
            b = out['len_letters'].setdefault(n, [0, 0])
            b[0] += f
            b[1] += 1
            s = out['shape']['pron' if is_pronounceable(u) else 'rand']
            s[0] += f
            s[1] += 1
        n_free += f
        n_taken += 1 - f
        for ft in features(u):
            c = nb.setdefault(ft, [0, 0])
            c[0] += f
            c[1] += 1 - f
    out['model'] = {'n': [n_free, n_taken], 'f': {k: v for k, v in nb.items() if v[0] + v[1] >= MIN_FEATURE}}
    return out


def logit(model: dict | None, u: str) -> float | None:
    """Log-odds that `u` is free (naive Bayes over present features); None without enough data."""
    if not model:
        return None
    n_free, n_taken = model.get('n', [0, 0])
    if n_free + n_taken < MIN_MODEL or n_free == 0:
        return None
    feats = model.get('f', {})
    x = math.log((n_free + 1) / (n_taken + 1))
    for ft in features(u):
        c = feats.get(ft)
        if c:
            x += math.log((c[0] + 1) / (n_free + 2)) - math.log((c[1] + 1) / (n_taken + 2))
    return x


def rank_key(model: dict | None, u: str) -> float:
    """Higher = check first: the chance to be free, nudged towards rarer-looking names."""
    x = logit(model, u)
    p = 0.5 if x is None else 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))
    return p * (0.6 + 0.4 * rare_score(u) / 100)


async def stats(db: AsyncSession, redis=None) -> dict:
    if redis is not None:
        try:
            cached = await redis.get(CACHE_KEY)
            if cached:
                return json.loads(cached)
        except Exception:  # noqa: BLE001 — the cache is optional
            log.debug('learning cache read failed', exc_info=True)
    since = datetime.now(UTC) - WINDOW
    rows = (
        await db.execute(
            select(UsernameState.username, UsernameState.last_status)
            .where(UsernameState.checked_at >= since, UsernameState.last_status.in_([UStatus.free, UStatus.taken]))
            .order_by(UsernameState.checked_at.desc())
            .limit(SAMPLE)
        )
    ).all()
    data = await asyncio.to_thread(compute, [(u, st == UStatus.free) for u, st in rows])  # ~0.3 s per 50k names, off the event loop
    if redis is not None:
        try:
            await redis.set(CACHE_KEY, json.dumps(data), ex=CACHE_TTL)
        except Exception:  # noqa: BLE001
            log.debug('learning cache write failed', exc_info=True)
    return data


def _rate(c: list[int]) -> float:
    return (c[0] + 1) / (c[1] + 2)  # smoothed share of free names


def _arms(shape: dict, extra: dict[str, list[int]]) -> list[list]:
    """Thompson sampling: one draw from each strategy's Beta(free+1, taken+1), turned into weights."""
    counts = {'pron': shape.get('pron', [0, 0]), 'rand': shape.get('rand', [0, 0]), **extra}
    draws = {a: _rng.betavariate(c[0] + 1, max(0, c[1] - c[0]) + 1) for a, c in counts.items()}
    total = sum(draws.values()) or 1.0
    k = len(draws)
    return [[a, round(EXPLORE / k + (1 - EXPLORE) * d / total, 4)] for a, d in draws.items()]


def bias_for(data: dict, filters: dict, mode: str, pattern: str | None, seeds: list[str] | None = None, brand: bool = False) -> dict | None:
    """Weights for one search, or None when the history says nothing useful for these filters."""
    category = filters.get('category', 'regular')
    if category == 'collectible' or (mode == 'generator' and pattern in ('short', 'theme')):
        return None  # Fragment names and fixed-length or word-built names: nothing to tune
    lo = max(int(filters['length_min']), validation.REGULAR_MIN if category == 'regular' else validation.COLLECTIBLE_MIN)
    hi = int(filters['length_max'])
    chars = filters.get('chars', 'letters')
    letters_only = (mode == 'auto' and chars == 'letters') or (mode == 'generator' and pattern in ('word', 'pronounceable', 'repeat'))
    by_len = data.get('len_letters' if letters_only else 'len_all', {})
    out: dict = {}

    lengths = list(range(lo, hi + 1))
    known = {n: _rate(by_len[str(n)]) for n in lengths if by_len.get(str(n), [0, 0])[1] >= MIN_BUCKET}
    if len(lengths) > 1 and len(known) >= 2:
        avg = sum(known.values()) / len(known)
        rates = {n: known.get(n, avg) for n in lengths}
        total = sum(rates.values())
        out['len'] = [[n, round(FAIR_SHARE / len(lengths) + (1 - FAIR_SHARE) * r / total, 4)] for n, r in rates.items()]

    shape = data.get('shape', {})
    if mode == 'auto' and chars == 'letters':
        enough = shape.get('pron', [0, 0])[1] >= MIN_BUCKET and shape.get('rand', [0, 0])[1] >= MIN_BUCKET
        if enough or seeds or brand:
            extra = {}
            if seeds:
                extra['mut'] = data.get('mut', [0, 0])
            if brand:  # generator v2: brand-like names (lumio, kastro)
                extra['brand'] = data.get('brand', [0, 0])
            out['arms'] = _arms(shape, extra)
            if seeds:
                out['seeds'] = list(seeds)
    return out or None


async def _seeds(db: AsyncSession, filters: dict) -> list[str]:
    """Letters-only names found free in the last week, near the requested lengths: material for mutations."""
    lo, hi = int(filters['length_min']), int(filters['length_max'])
    rows = (
        await db.execute(
            select(UsernameState.username)
            .where(
                UsernameState.last_status == UStatus.free,
                UsernameState.checked_at >= datetime.now(UTC) - SEED_WINDOW,
                func.length(UsernameState.username).between(max(5, lo - 1), hi + 1),
            )
            .order_by(UsernameState.checked_at.desc())
            .limit(SEEDS * 6)
        )
    ).scalars().all()
    pool = [u for u in rows if _LETTERS.match(u)]
    return _rng.sample(pool, min(SEEDS, len(pool)))


async def arm_counts(redis, arm: str) -> list[int]:
    try:
        h = await redis.hgetall(ARM_KEY.format(arm))
        get = lambda k: int(h.get(k.encode(), h.get(k, 0)) or 0)  # noqa: E731
        n, f = get('n'), get('f')
        return [f, n]
    except Exception:  # noqa: BLE001
        return [0, 0]


async def record_arm(redis, arm: str | None, free: bool):
    """Mutations and brand-like names are strategies the shared base cannot tell apart, so their
    outcomes are counted here; counts are halved past 20 000 so recent results matter more."""
    if arm not in COUNTED_ARMS or redis is None:
        return
    key = ARM_KEY.format(arm)
    try:
        n = await redis.hincrby(key, 'n', 1)
        if free:
            await redis.hincrby(key, 'f', 1)
        if n > 20_000:
            f = int(await redis.hget(key, 'f') or 0)
            await redis.hset(key, mapping={'n': n // 2, 'f': f // 2})
    except Exception:  # noqa: BLE001
        log.debug('arm counter failed', exc_info=True)


async def bias(db: AsyncSession, redis, filters: dict, mode: str, pattern: str | None) -> dict | None:
    """Never fails a search: without history (or on any error) the search runs unbiased."""
    try:
        data = dict(await stats(db, redis))
        seeds: list[str] = []
        if mode == 'auto' and filters.get('chars', 'letters') == 'letters' and filters.get('category', 'regular') != 'collectible':
            seeds = await _seeds(db, filters)
            if redis is not None:
                for arm in COUNTED_ARMS:
                    data[arm] = await arm_counts(redis, arm)
        return bias_for(data, filters, mode, pattern, seeds, brand=int(filters.get('gen') or 1) >= 2)
    except Exception:  # noqa: BLE001
        log.exception('search learning failed; running unbiased')
        return None
