"""Live counters of the checker for the admin panel (Search Engine 2.0, stage 0).

The checker process counts what happens to every name (where its answer came from, what was
skipped for free, floods, finds) in memory and flushes the counts to Redis every ~30 s as one
hash per minute, kept for 26 hours. Nothing here changes how names are checked; a Redis
failure only loses a few counts.
"""

from __future__ import annotations

import logging
import time
from collections import Counter

log = logging.getLogger(__name__)

KEY = 'metrics:{}'  # minute number since the epoch
TTL = 26 * 3600

# names of the counters (documented here so the admin panel and the code agree)
FIELDS = (
    'src_mtproto',  # answered by an account (account.checkUsername)
    'src_tme',  # the public t.me page showed the name is taken: no account call
    'src_fragment',  # answered by Fragment
    'src_local',  # syntax rules
    'src_cache',  # the 60 s result cache
    'skip_known',  # search skipped a name known as taken (shared base): no call at all
    'skip_held',  # search skipped a name another user found free in the last 24 h
    'found',  # names a search delivered
    'mt_calls',  # real account RPC calls (incl. floods and errors)
    'flood',  # FloodWait answers
    'errors',  # check errors
    'grant_manual',
    'grant_monitor',
    'grant_search',
    'grant_warm',
    'warm_checks',  # names checked in idle time for the free-name stock
    'warm_free',  # ... that turned out free
    'stock_used',  # names a search took from the stock
)

_mem: Counter = Counter()


def bump(name: str, n: int = 1):
    if n:
        _mem[name] += n


async def flush(redis) -> None:
    """Moves the in-memory counts into the current minute's hash."""
    if not _mem:
        return
    snapshot = dict(_mem)
    _mem.clear()
    key = KEY.format(int(time.time() // 60))
    try:
        pipe = redis.pipeline()
        for k, v in snapshot.items():
            pipe.hincrby(key, k, v)
        pipe.expire(key, TTL)
        await pipe.execute()
    except Exception:  # noqa: BLE001 — counters must never break checking
        log.warning('metrics flush failed', exc_info=True)
        _mem.update(snapshot)


async def window(redis, minutes: int) -> dict[str, int]:
    """Sums of all counters over the last `minutes` minutes."""
    now = int(time.time() // 60)
    out: Counter = Counter()
    try:
        pipe = redis.pipeline()
        for m in range(now - minutes + 1, now + 1):
            pipe.hgetall(KEY.format(m))
        for h in await pipe.execute():
            for k, v in (h or {}).items():
                out[k.decode() if isinstance(k, bytes) else k] += int(v)
    except Exception:  # noqa: BLE001
        log.warning('metrics read failed', exc_info=True)
    return {f: out.get(f, 0) for f in FIELDS}


def summary(w: dict[str, int], minutes: int) -> dict:
    """Derived numbers for the panel: checks per minute and the share that needed an account."""
    answered = sum(w[f] for f in ('src_mtproto', 'src_tme', 'src_fragment', 'src_local', 'src_cache'))
    names = answered + w['skip_known'] + w['skip_held']
    return {
        **w,
        'minutes': minutes,
        'names': names,
        'per_minute': round(names / minutes, 2) if minutes else 0,
        'mtproto_share': round(w['src_mtproto'] / answered, 3) if answered else None,
        'free_share': round(w['found'] / w['src_mtproto'], 3) if w['src_mtproto'] else None,
    }
