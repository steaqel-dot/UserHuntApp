"""Search learns from its own history: which lengths and shapes of names turn out to be free.

Every check leaves the name's last known status in `usernames`. From the recent ones we count how
often names of each length are free, and whether pronounceable names (consonant and vowel in turn)
are free more often than random letters. A new search then draws the lengths and shapes that pay
off more often, within the user's filters: every length the user allowed keeps a fair share, so
short names are still tried.

The weights are stored with the job, so a paused job resumes on exactly the same stream.
"""

from __future__ import annotations

import json
import logging
import re
from itertools import pairwise
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import UsernameState, UStatus
from app.services import validation

log = logging.getLogger(__name__)

CACHE_KEY = 'search:learning:v1'
CACHE_TTL = 3600  # seconds
WINDOW = timedelta(days=90)
SAMPLE = 50_000  # most recent names looked at
MIN_BUCKET = 100  # checks a length or a shape needs before it counts
FAIR_SHARE = 0.25  # part of the draws spread evenly over all allowed lengths
PRON_RANGE = (0.5, 0.85)  # pronounceable share stays readable-first
VOWELS = set('aeiou')
_LETTERS = re.compile(r'^[a-z]+$')


def is_pronounceable(u: str) -> bool:
    return len(u) > 1 and all((a in VOWELS) != (b in VOWELS) for a, b in pairwise(u))


def compute(rows: list[tuple[str, bool]]) -> dict:
    """rows: (username, is_free). Returns counts as [free, total] per bucket."""
    out: dict = {'len_letters': {}, 'len_all': {}, 'shape': {'pron': [0, 0], 'rand': [0, 0]}}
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
    return out


async def stats(db: AsyncSession, redis=None) -> dict:
    if redis is not None:
        try:
            cached = await redis.get(CACHE_KEY)
            if cached:
                return json.loads(cached)
        except Exception:  # noqa: BLE001 — the cache is optional
            pass
    since = datetime.now(UTC) - WINDOW
    rows = (
        await db.execute(
            select(UsernameState.username, UsernameState.last_status)
            .where(UsernameState.checked_at >= since, UsernameState.last_status.in_([UStatus.free, UStatus.taken]))
            .order_by(UsernameState.checked_at.desc())
            .limit(SAMPLE)
        )
    ).all()
    data = compute([(u, st == UStatus.free) for u, st in rows])
    if redis is not None:
        try:
            await redis.set(CACHE_KEY, json.dumps(data), ex=CACHE_TTL)
        except Exception:  # noqa: BLE001
            pass
    return data


def _rate(c: list[int]) -> float:
    return (c[0] + 1) / (c[1] + 2)  # smoothed share of free names


def bias_for(data: dict, filters: dict, mode: str, pattern: str | None) -> dict | None:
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
    pron, rand = shape.get('pron', [0, 0]), shape.get('rand', [0, 0])
    if mode == 'auto' and chars == 'letters' and pron[1] >= MIN_BUCKET and rand[1] >= MIN_BUCKET:
        rp, rr = _rate(pron), _rate(rand)
        out['pron'] = round(min(PRON_RANGE[1], max(PRON_RANGE[0], rp / (rp + rr))), 3)
    return out or None


async def bias(db: AsyncSession, redis, filters: dict, mode: str, pattern: str | None) -> dict | None:
    """Never fails a search: without history (or on any error) the search runs unbiased."""
    try:
        return bias_for(await stats(db, redis), filters, mode, pattern)
    except Exception:  # noqa: BLE001
        log.exception('search learning failed; running unbiased')
        return None
